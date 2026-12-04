"""补学一至两项技能后的精确新增岗位计数。"""
from array import array
from collections import Counter
from functools import reduce
from itertools import combinations
from operator import and_


class SkillPool:
    def __init__(self, vocab, profile):
        self.names = {s.casefold(): s for s in vocab["candidates"] + profile.get("extra_candidates", [])}
        self.names.update({k.casefold(): v for k, v in vocab["aliases"].items()})
        self.members = {k: set(v) for k, v in vocab["capabilities"].items()}
        self.names.update({s.casefold(): s for members in self.members.values() for s in members})
        self.known = {self.normalize(s) for s in profile["known"]}
        self.skills = tuple(s for s in dict.fromkeys(vocab["candidates"] + profile.get("extra_candidates", []))
                            if s not in self.known)
        if len(self.skills) > 60:
            raise ValueError("本次求职条件最多选择 60 项可补学技能")
        self.bits = {skill: 1 << i for i, skill in enumerate(self.skills)}
        self.plans = [(s,) for s in self.skills] + list(combinations(self.skills, 2))

    def normalize(self, skill):
        return self.names.get(skill.strip().casefold(), skill.strip())

    def choices(self, group):
        values = {self.normalize(s) for s in group}
        return values.union(*(self.members.get(s, ()) for s in values))

    def masks(self, groups):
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
    if i > j:
        i, j = j, i
    return n + i * (2*n-i-1)//2 + j-i-1


def count_partition(rows, pool, method):
    n = len(pool.skills)
    counts = array("q", [0]) * len(pool.plans)
    checks = updates = 0
    all_bits = (1 << n) - 1
    # 穷举与直接计数均返回实际收益，校正法只登记重复与互补。
    enumeration = [sum(pool.bits[s] for s in p) for p in pool.plans] if method == "enumerate" else ()
    eligible = (gs for gs in rows if gs and 0 not in gs)
    signed = method in ("signed", "grouped")
    # 同一缺口只算一次；组的顺序及重复组均不影响岗位是否满足。
    if method == "grouped":
        frequencies = Counter(tuple(sorted(set(gs))) if len(gs) > 1 else tuple(gs) for gs in eligible)
        weighted = frequencies.items()
    else:
        weighted = ((gs, 1) for gs in eligible)
    for groups, weight in weighted:
        if method == "enumerate":
            for k, mask in enumerate(enumeration):
                checks += 1
                if all(g & mask for g in groups):
                    counts[k] += 1
                    updates += 1
            continue
        single = reduce(and_, groups)
        for a in bits(single):
            i = a.bit_length()-1
            counts[i] += weight
            updates += 1
            partners = single & ~((a << 1)-1) if signed else all_bits & ~(a | (single & (a-1)))
            for b in bits(partners):
                counts[pair_index(i, b.bit_length()-1, n)] += -weight if signed else weight
                updates += 1
        pivot = min(groups, key=int.bit_count)
        for a in bits(pivot & ~single):
            checks += 1
            second = reduce(and_, (g for g in groups if not (g & a)))
            for b in bits(second & ~single & ~(pivot & (a-1))):
                counts[pair_index(a.bit_length()-1, b.bit_length()-1, n)] += weight
                updates += 1
    return counts, checks, updates


def restore(values, pool, method):
    scores = [values.get(i, 0) for i in range(len(pool.plans))]
    if method in ("signed", "grouped"):
        n = len(pool.skills)
        for i, j in combinations(range(n), 2):
            scores[pair_index(i, j, n)] += scores[i] + scores[j]
    return scores


def shortlist(pool, scores, budget, required=None, limit=5):
    values = dict(zip(pool.plans, scores))
    # 可用单项取得相同增量时优先保留单项，含指定技能的限制同步生效。
    valid = [(p, v) for p, v in values.items() if v and len(p) <= budget and
             (not required or required in p) and not (len(p) == 2 and any(
                 values[(s,)] == v for s in p if not required or s == required))]
    valid.sort(key=lambda pv: (-pv[1], len(pv[0]), pv[0]))
    if len(valid) <= limit:
        return valid
    p, v = valid[limit-1]
    return [(q, w) for q, w in valid if (-w, len(q)) <= (-v, len(p))]


def gain_ids(jobs, plan, pool):
    # 名单回查重新检验每组条件，岗位标识来自规范岗位表。
    mask = sum(pool.bits[s] for s in plan)
    return {jid for jid, groups in jobs if groups and all(g & mask for g in groups)}


def gate_status(row, profile, *, max_availability=False):
    degree = {"大专": 1, "本科": 2, "研究生": 3, "硕士": 3, "博士": 4}
    unknown = not row.has_text or row.degree_status == "冲突"
    minimum = degree.get(next(iter(row.degree_values), ""))
    if row.degree_status == "最低要求" and minimum:
        if profile.get("degree") is None:
            unknown = True
        elif degree[profile["degree"]] < minimum:
            return "门槛不符"
    if profile.get("degree") and row.degree_status in ("未注明", "优先"):
        unknown = True
    years = {row.grad_year_source} if row.grad_year_source else set()
    for gate in row.gates:
        if gate.relation == "优先":
            continue
        value = gate.lower
        quote = row.evidence[gate.evidence_index]["values"][0]
        if gate.kind == "届别":
            if value: years.add(value)
        elif gate.kind == "在读状态":
            key = "fresh" if "应届" in quote else "student"
            if profile.get(key) is False: return "门槛不符"
            if profile.get(key) is None: unknown = True
        elif quote != "经验不限":
            key = {"年": "experience", "月": "months", "天/周": "days"}.get(gate.unit)
            actual = profile.get(key)
            if value is None or actual is None: unknown = True
            elif actual < value: return "门槛不符"
            # 可提供的天数或月数覆盖最低排班即可，工作年限仍按岗位区间匹配。
            elif not (max_availability and gate.kind == "实习时长") and gate.upper is not None and actual > gate.upper:
                return "门槛不符"
    if years and profile.get("year") is None: unknown = True
    elif years and profile["year"] not in years: return "门槛不符"
    if unknown or row.hard_status == "待核实": return "待核实"
    return "可计分" if row.hard_groups else "未列硬技能"

