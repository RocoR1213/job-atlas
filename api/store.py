"""固定一次请求的发布版本，建立共用的岗位基表。"""
import json
import os
import re
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
import duckdb
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
# 显式配置和本机发布版优先，刚克隆的项目直接使用随源码提供的查询快照。
LOCAL = ROOT / "data/published"
DEFAULT = LOCAL if (LOCAL / "CURRENT").is_file() else ROOT / "snapshot"
PUBLISHED = Path(os.environ.get("JOB_ATLAS_PUBLISHED", DEFAULT))


def rows(db, sql, params=()):
    cur = db.execute(sql,params)
    cols = [k[0] for k in cur.description]
    return [dict(zip(cols,r)) for r in cur.fetchall()]


@lru_cache(maxsize=4)
def catalog(path):
    meta = json.loads((path/"manifest.json").read_text(encoding="utf-8"))
    db = duckdb.connect(config={"threads":2})
    for name in meta["rows"]:
        db.read_parquet(str(path/(name+".parquet"))).create_view(name)
    return meta,db


@contextmanager
def session(version=None, date=None):
    version = version or (PUBLISHED/"CURRENT").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+",version) or not (PUBLISHED/version/"manifest.json").is_file():
        raise HTTPException(404,"未找到发布版本")
    meta,root = catalog(PUBLISHED/version)
    if date and date != meta["date"]: raise HTTPException(422,"所选日期与快照日不一致")
    db = root.cursor()
    try: yield meta,db
    finally: db.close()


@lru_cache(maxsize=4)
def skill_associations(version):
    # 组合和有向规则来自同一次 Spark 挖掘。
    # 实习门槛升级复用同一批岗位与技能事务的 FP-Growth 结果。
    meta = json.loads((PUBLISHED/version/"manifest.json").read_text(encoding="utf-8"))
    source = meta.get("association_version", version)
    path = PUBLISHED / version / "associations.json"
    if not path.is_file():
        path = Path(__file__).with_name("association_data") / (source + ".json")
    if not path.is_file():
        raise HTTPException(404, "该快照尚未发布频繁技能组合")
    return {**json.loads(path.read_text(encoding="utf-8")), "version": version}


def base(db,q,default_scope):
    clauses = ["is_visible"]
    args = []
    scope = q.scope or default_scope
    if scope != "all":
        origins = ["原标签","规则补回","模型识别"] + (["模型疑似"] if scope=="cs_suspected" else [])
        clauses.append("origin in (select unnest(?))"); args.append(origins)
    if q.types:
        clauses.append("recruit_type in (select unnest(?))"); args.append(q.types)
    if q.directions:
        clauses.append("list_has_any(case when len(directions)=0 then ['其他或未定'] else directions end, ?)")
        args.append(q.directions)
    places=[]
    for codes in (q.regions,[q.area] if q.area else []):
        if codes:
            places.append("(province_code in (select unnest(?)) or city_code in (select unnest(?)))")
            args.extend((codes,codes))
    if places:
        clauses.append("canonical_job_id in (select canonical_job_id from geo where "+" and ".join(places)+")")
    # 地区同维度取并集，子查询只返回岗位标识，避免联选多个城市造成重复。
    db.execute("""create temp view visible as select canonical_job_id id,company_id,company_name,title,
        recruit_type,directions,origin,degree_status,degree_values,has_text,ai_level,hard_groups,hard_status
        from jobs where is_visible""")
    sql = "select canonical_job_id id from jobs where "+" and ".join(clauses)
    db.execute("create temp table base_ids as "+sql,args)
    db.execute("create temp view base as select v.* from visible v semi join base_ids using(id)")


def ai_levels(level):
    # “其他”是展示分组，保留原始互斥分类用于对账和回查。
    return ["其他提及", "待核实", "有正文未提及", "缺正文"] if level == "其他" else [level]


def conditions(q):
    where,params = [],[]
    if q.skills:
        # 共现名单沿用 FP-Growth 的已解析岗位范围。
        if q.skill_match == "resolved_all":
            where.append("hard_status='已解析硬组'")
        expr = ("list_has_all(list_transform(list_filter(hard_groups,g->len(g)=1),g->g[1]),?)"
                if q.skill_match in ("all", "resolved_all") else "list_has_any(flatten(hard_groups),?)")
        where.append(expr); params.append(q.skills)
    if q.ai_level:
        where.append("ai_level in (select unnest(?))");params.append(ai_levels(q.ai_level))
    if q.tool:
        where.append("id in (select id from ai_terms where tool=? and strength=base.ai_level)")
        params.append(q.tool)
    return " and ".join(where) or "true",params


def replay(q,meta,**updates):
    v=q.model_dump(exclude_none=True)
    v.pop("include_scores",None)
    v.pop("compare_cities",None)
    v.update(version=meta["version"],date=meta["date"],page=1,**updates)
    return v

