"""按求职条件回查规范岗位，并复用 Spark 计数器计算补足收益。"""

from collections import OrderedDict
from functools import cached_property, lru_cache
from threading import Lock
import pyarrow as pa
from fastapi import HTTPException
from pipeline.skill_scoring import (
    SkillPool,
    count_partition,
    eligible_plans,
    gain_ids,
    gate_status,
    rank_plans,
    restore,
    top_with_ties,
)
from .store import base, conditions, replay, skill_associations


class ProfileJobs:
    def __init__(self, db, q, meta, profile, pool):
        self.pool = pool

        # 同组硬条件只编码一次，企业和岗位 ID 保留用于回查。
        @lru_cache(maxsize=None)
        def masks(groups):
            return pool.masks(groups)

        self.entries = {}
        self.firms = {}
        self.groups = {k: set() for k in ("basic", "covered", "missing", "pending", "excluded", "unlisted")}
        sql = """select j.canonical_job_id,j.company_id,j.has_text,j.degree_status,j.degree_values,
               j.grad_year_source,j.gate_terms,j.hard_status,j.hard_groups from jobs j
               semi join base_ids b on j.canonical_job_id=b.id"""
        rows = db.execute(sql).fetchall()
        self.base_count = len(rows)
        availability = meta.get("max_availability", False)
        for jid, firm, text, degree, values, year, gates, status, groups in rows:
            # 先判断学历、届别和经验。硬技能待核实的岗位也可能满足这些基本条件。
            row = dict(
                has_text=text,
                degree_status=degree,
                degree_values=values,
                grad_year_source=year,
                gate_terms=gates,
                hard_status="",
                hard_groups=groups,
            )
            state = gate_status(row, profile, max_availability=availability)
            if state in ("可计分", "未列硬技能"):
                self.groups["basic"].add(jid)
                if status == "待核实":
                    state = "待核实"
            if state == "可计分":
                m = masks(tuple(tuple(g) for g in groups))
                self.entries[jid] = m
                self.firms[jid] = firm
                group = "missing" if m else "covered"
            else:
                group = {"待核实": "pending", "门槛不符": "excluded", "未列硬技能": "unlisted"}[state]
            self.groups[group].add(jid)
        if q.profile.known is None:
            self.groups["pending"].difference_update(self.groups["basic"])
        else:
            # 已填写技能时，合并展示待核实和未列硬技能的岗位。
            self.groups["other"] = self.groups["pending"] | self.groups["unlisted"]

    @cached_property
    def scores(self):
        # 同一批岗位的单项和双项收益可供不同预算、页码复用。
        counts = count_partition(self.entries.values(), self.pool)
        scores = restore(counts, self.pool)
        return dict(zip(self.pool.plans, scores, strict=True))


# 缓存只保存岗位计算结果。名单链接和自选方案属于单次请求。
_profile_cache = OrderedDict()
_cache_lock = Lock()
_profile_fields = {
    "scope",
    "types",
    "directions",
    "regions",
    "area",
    "skills",
    "skill_match",
    "ai_level",
    "tool",
    "profile",
    "candidates",
}


def filter_personal(db, q):
    where, args = conditions(q)
    if where != "true":
        db.execute("create temp table filtered as select id from base where " + where, args)
        db.execute("delete from base_ids where id not in (from filtered)")


def recommendation_jobs(db, q, meta, profile, pool):
    key = (meta["version"], q.model_dump_json(include=_profile_fields))
    with _cache_lock:
        if key in _profile_cache:
            _profile_cache.move_to_end(key)
            return _profile_cache[key]

    base(db, q, "cs")
    filter_personal(db, q)
    jobs = ProfileJobs(db, q, meta, profile, pool)
    with _cache_lock:
        _profile_cache[key] = jobs
        _profile_cache.move_to_end(key)
        # 管理节点同时保留最近四组条件，总岗位记录控制在 35 万条以内。
        while len(_profile_cache) > 4 or sum(j.base_count for j in _profile_cache.values()) > 350_000:
            _profile_cache.popitem(last=False)
    return jobs


class Personal:
    def __init__(self, db, q, meta, *, reuse_jobs=False):
        self.q, self.meta = q, meta
        vocab = meta["vocab"]
        profile = q.profile.model_dump()
        profile["known"] = profile["known"] or []
        vocabulary = SkillPool(vocab, profile)
        normal, known = vocabulary.normalize, vocabulary.known
        allowed = [*vocab["candidates"], "数据库基本原理"]
        choices = (
            list(dict.fromkeys(normal(s) for s in q.candidates))
            if q.candidates is not None
            else allowed.copy()
        )
        # 默认池为“数据库基本原理”预留一位，显式指定的候选技能始终按原选择处理。
        if q.candidates is None and len(set(choices) - known) > 60:
            choices.remove("Airflow")
        if set(choices) - set(allowed):
            raise HTTPException(422, "候选池包含词表外技能")
        try:
            self.pool = SkillPool({**vocab, "candidates": choices}, profile)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        self.required = normal(q.required) if q.required else None
        pool = self.pool
        if self.required and self.required not in pool.bits:
            raise HTTPException(422, "指定技能须在当前可补学技能中")
        self.plans = []
        for supplied in q.plans:
            p = [s for s in dict.fromkeys(map(normal, supplied)) if s not in known]
            if not 1 <= len(p) <= q.budget or any(s not in pool.bits for s in p):
                raise HTTPException(422, "自选方案须包含预算内的可补学技能")
            if self.required and self.required not in p:
                raise HTTPException(422, "每个自选方案均须包含指定技能")
            self.plans.append(tuple(sorted(p, key=pool.skills.index)))
        if (q.plans or q.mode == "gain") and q.profile.known is None:
            raise HTTPException(422, "请填写已会技能，或传入空数组从零开始")

        if reuse_jobs:
            jobs = recommendation_jobs(db, q, meta, profile, pool)
        else:
            jobs = ProfileJobs(db, q, meta, profile, pool)
        self.jobs = jobs
        self.entries, self.firms, self.groups = jobs.entries, jobs.firms, jobs.groups
        self.hits = {}

    def ids(self, p):
        if p not in self.hits:
            self.hits[p] = gain_ids(self.entries.items(), p, self.pool)
        return self.hits[p]

    def employers(self, p):
        return len({self.firms[j] for j in self.ids(p)} - {None})

    def select(self):
        q = self.q
        if q.mode == "match":
            g = q.group or ("basic" if q.profile.known is None else "covered")
            if g not in self.groups:
                raise HTTPException(422, "请选择个人条件分组")
            if q.profile.known is None and g in ("covered", "missing"):
                raise HTTPException(422, "请填写已会技能")
            return self.groups[g]
        if not self.plans:
            raise HTTPException(422, "请指定一个待试算方案")
        p = self.plans[0]
        g = q.group or "gain"
        a = self.ids(p)
        if g == "gain":
            return a
        if g in ("extra", "joint") and len(p) == 2:
            if g == "joint":
                return a - self.ids(p[:1]) - self.ids(p[1:])
            ref = self.pool.normalize(q.reference or "")
            if ref in p:
                return a - self.ids((ref,))
        if g in ("shared", "left", "right") and len(self.plans) == 2:
            b = self.ids(self.plans[1])
            return a & b if g == "shared" else a - b if g == "left" else b - a
        raise HTTPException(422, "名单分组与所选方案或参照技能不匹配")

    def response(self):
        q, pool = self.q, self.pool
        results = dict(
            base=self.jobs.base_count,
            scored=len(self.entries),
            groups={k: len(v) for k, v in self.groups.items()},
            candidate_skills=pool.skills,
            candidate_count=len(pool.skills),
        )

        def link(group, mode, **kw):
            return replay(q, self.meta, scope=q.scope or "cs", group=group, mode=mode, **kw)

        results["group_queries"] = {g: link(g, "match") for g in self.groups}
        if q.profile.known is None:
            results.update(best=None, suggestions=[], status="仅核对基本条件")
            for k in ("covered", "missing"):
                results["groups"][k] = None
                results["group_queries"].pop(k)
            return results
        values = self.jobs.scores
        if q.include_scores:
            results["scores"] = [dict(skills=p, gain=v) for p, v in values.items()]
        valid = eligible_plans(values, q.budget, self.required)
        best = max(valid.values()) if self.entries and valid else None
        ordered = rank_plans(valid)
        boundary = top_with_ties(ordered, q.page * q.size)
        boundary.sort(key=lambda x: (-x[1], len(x[0]), -self.employers(x[0]), sorted(x[0])))

        def summary(p):
            return dict(
                skills=p,
                gain=values[p],
                companies=self.employers(p),
                gap=best - values[p] if best is not None else None,
                query=link("gain", "gain", plans=[p]),
            )

        chosen = []
        for p in self.plans:
            item = summary(p)
            if len(p) == 2:
                item["singles"] = [
                    dict(
                        skill=s,
                        gain=values[(s,)],
                        extra=values[p] - values[(s,)],
                        extra_query=link("extra", "gain", plans=[p], reference=s),
                    )
                    for s in p
                ]
                item["joint"] = len(self.ids(p) - self.ids(p[:1]) - self.ids(p[1:]))
                item["joint_query"] = link("joint", "gain", plans=[p])
            chosen.append(item)
        results.update(
            best=best,
            best_skills=boundary[0][0] if boundary else [],
            plan_count=len(valid),
            tied=sum(v == best for _, v in ordered),
            total_suggestions=len(ordered),
            suggestions=[summary(p) for p, _ in boundary[(q.page - 1) * q.size : q.page * q.size]],
            selected=chosen,
            status="已计分" if best is not None else "无可计分岗位或候选方案",
        )
        # 首选方案的两个单项可能覆盖同一岗位，也可能必须一起补学。
        if boundary and len(boundary[0][0]) == 2:
            best_pair = boundary[0][0]
            first, second = (self.ids((s,)) for s in best_pair)
            results["best_breakdown"] = dict(
                singles=[len(first), len(second)],
                overlap=len(first & second),
                joint=len(self.ids(best_pair) - (first | second)),
                query=link("joint", "gain", plans=[best_pair]),
            )
        if len(self.plans) == 2:
            a, b = map(self.ids, self.plans)
            results["comparison"] = {
                g: dict(count=len(ids), query=link(g, "gain"))
                for g, ids in (("shared", a & b), ("left", a - b), ("right", b - a))
            }
        reference = skill_associations(self.meta["version"])
        results["rules_scope"] = reference["scope"]
        results["rules"] = reference["rules"][:10]
        return results


def id_table(db, name, ids):
    db.register(name, pa.table({"id": pa.array(ids, type=pa.string())}))
