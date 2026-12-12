"""补学一至两项技能后的精确新增岗位计数。"""

from array import array
from collections import Counter
from functools import cached_property, reduce
from itertools import combinations
from operator import and_


class SkillPool:
    def __init__(self, vocab, profile):
        self.names = {s.casefold(): s for s in vocab["candidates"] + profile.get("extra_candidates", [])}
        self.names.update({k.casefold(): v for k, v in vocab["aliases"].items()})
        self.members = {k: set(v) for k, v in vocab["capabilities"].items()}
        self.names.update({s.casefold(): s for members in self.members.values() for s in members})
        self.known = {self.normalize(s) for s in profile["known"]}
        self.skills = tuple(
            s
            for s in dict.fromkeys(vocab["candidates"] + profile.get("extra_candidates", []))
            if s not in self.known
        )
        if len(self.skills) > 60:
            raise ValueError("本次求职条件最多选择 60 项可补学技能")
        self.bits = {skill: 1 << i for i, skill in enumerate(self.skills)}

    @cached_property
    def plans(self):
        # 仅做技能名归一或岗位筛选时无需展开双项组合。
        return [(s,) for s in self.skills] + list(combinations(self.skills, 2))

    def normalize(self, skill):
        return self.names.get(skill.strip().casefold(), skill.strip())

    def choices(self, group):
        values = {self.normalize(s) for s in group}
        return values.union(*(self.members.get(s, ()) for s in values))

    def masks(self, groups):
        # 空元组表示已满足全部技能组。组掩码为 0 表示候选池无法补齐这一组。
        missing = []
        for group in groups:
            choices = self.choices(group)
            if self.known.isdisjoint(choices):
                missing.append(sum(self.bits.get(s, 0) for s in choices))
        return tuple(missing)


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit
        mask ^= bit


def pair_index(i, j, n):
    # 前 n 项是单项，双项按 combinations 的上三角顺序连续存放。
    if i > j:
        i, j = j, i
    return n + i * (2 * n - i - 1) // 2 + j - i - 1


def count_partition(rows, pool):
    """按缺口归并岗位，返回单项收益和双项校正量。"""
    n = len(pool.skills)
    counts = array("q", [0]) * len(pool.plans)
    # 跳过已满足的岗位和当前候选池无法补齐的岗位。组的顺序和重复次数不影响收益。
    frequencies = Counter(tuple(sorted(set(groups))) for groups in rows if groups and 0 not in groups)
    for groups, weight in frequencies.items():
        single = reduce(and_, groups)
        for a in bits(single):
            i = a.bit_length() - 1
            counts[i] += weight
            # 两项各自都能补齐时，合计会多算一次。只访问编号较大的另一项。
            for b in bits(single & ~((a << 1) - 1)):
                counts[pair_index(i, b.bit_length() - 1, n)] -= weight

        # 互补方案必须命中最小组，第二项须覆盖第一项遗漏的所有组。
        pivot = min(groups, key=int.bit_count)
        for a in bits(pivot & ~single):
            second = reduce(and_, (g for g in groups if not (g & a)))
            # 若两项都在最小组中，只从低位枚举到高位。
            for b in bits(second & ~single & ~(pivot & (a - 1))):
                counts[pair_index(a.bit_length() - 1, b.bit_length() - 1, n)] += weight
    return counts


def restore(counts, pool):
    """双项收益等于两项独立收益之和，减去重复覆盖，再加上互补覆盖。"""
    scores = list(counts)
    n = len(pool.skills)
    for i, j in combinations(range(n), 2):
        scores[pair_index(i, j, n)] += scores[i] + scores[j]
    return scores


def eligible_plans(values, budget, required=None):
    return {p: v for p, v in values.items() if len(p) <= budget and (not required or required in p)}


def rank_plans(values):
    """同等收益优先单项，指定技能时只用包含该技能的单项作比较。"""
    ranked = []
    for plan, gain in values.items():
        if not gain:
            continue
        if len(plan) == 2 and any(values.get((s,)) == gain for s in plan):
            continue
        ranked.append((plan, gain))
    ranked.sort(key=lambda item: (-item[1], len(item[0]), item[0]))
    return ranked


def top_with_ties(ranked, limit):
    # 页末同收益、同长度的方案需一起参与企业数排序，之后才能截取当前页。
    if len(ranked) <= limit:
        return ranked
    plan, gain = ranked[limit - 1]
    while limit < len(ranked):
        other, score = ranked[limit]
        if score != gain or len(other) != len(plan):
            break
        limit += 1
    return ranked[:limit]


def gain_ids(jobs, plan, pool):
    # 名单回查重新检验每组条件，岗位标识来自规范岗位表。
    mask = sum(pool.bits[s] for s in plan)
    return {jid for jid, groups in jobs if groups and all(g & mask for g in groups)}


def gate_status(row, profile, *, max_availability=False):
    """按发布表的 gate_terms 判断硬门槛，供 Spark 和在线服务共用。"""
    degree = {"大专": 1, "本科": 2, "研究生": 3, "硕士": 3, "博士": 4}
    unknown = not row["has_text"] or row["degree_status"] == "冲突"
    minimum = degree.get(next(iter(row["degree_values"]), ""))
    if row["degree_status"] == "最低要求" and minimum:
        if profile.get("degree") is None:
            unknown = True
        elif degree[profile["degree"]] < minimum:
            return "门槛不符"
    if profile.get("degree") and row["degree_status"] in ("未注明", "优先"):
        unknown = True
    years = {row["grad_year_source"]} if row["grad_year_source"] else set()
    for gate in row["gate_terms"]:
        if gate["relation"] == "优先":
            continue
        value = gate["lo"]
        quote = gate["word"]
        if gate["kind"] == "届别":
            if value:
                years.add(value)
        elif gate["kind"] == "在读状态":
            key = "fresh" if "应届" in quote else "student"
            if profile.get(key) is False:
                return "门槛不符"
            if profile.get(key) is None:
                unknown = True
        elif quote != "经验不限":
            key = {"年": "experience", "月": "months", "天/周": "days"}.get(gate["unit"])
            actual = profile.get(key)
            if value is None or actual is None:
                unknown = True
            elif actual < value:
                return "门槛不符"
            # 可提供的天数或月数覆盖最低排班即可，工作年限仍按岗位区间匹配。
            elif (
                not (max_availability and gate["kind"] == "实习时长")
                and gate["hi"] is not None
                and actual > gate["hi"]
            ):
                return "门槛不符"
    if years and profile.get("year") is None:
        unknown = True
    elif years and profile["year"] not in years:
        return "门槛不符"
    if unknown or row["hard_status"] == "待核实":
        return "待核实"
    return "可计分" if row["hard_groups"] else "未列硬技能"
