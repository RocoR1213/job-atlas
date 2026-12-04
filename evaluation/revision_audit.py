"""用三类全国画像核对实际推荐接口、Spark 计数与独立集合穷举。"""
import argparse
import gzip
import json
from math import isclose
from pathlib import Path
from statistics import median
from time import perf_counter
from urllib.request import Request, urlopen

import pyarrow as pa

from api.models import RecommendationQuery
from api.personal import Personal
from api.store import base, session, skill_associations
from evaluation.round7_reference import evaluate
from pipeline.r4_score import count_partition, restore
from pipeline.skill_revision import REPORT, ROOT, VERSION, save_json


def check_fp(version):
    published = skill_associations(version)
    with session(version) as (_, db):
        # 按岗位主键直接读已解析单项，再逐组对照 Spark 给出的岗位数和企业数。
        db.sql("""create temp table tx as select company_id,recruit_type,
            list_distinct(list_transform(list_filter(hard_groups,g->len(g)=1),g->g[1])) items
            from jobs where is_visible and origin in ('原标签','规则补回','模型识别') and hard_status='已解析硬组'
            and recruit_type in ('campus','social','intern') and len(items)>0""")
        by_type = dict(db.sql("select recruit_type,count(*) from tx group by recruit_type").fetchall())
        assert by_type == {k:v["included"] for k,v in published["by_type"].items()}
        n = sum(by_type.values())
        assert n == published["transactions"]
        db.register("combinations",pa.Table.from_pylist(published["groups"]))
        rows = db.sql("""select skills,count(*),count(distinct company_id) from combinations,tx
            where list_has_all(items,skills) group by skills""").fetchall()
        actual = {tuple(skills):(jobs,companies) for skills,jobs,companies in rows}
        assert actual == {tuple(g["skills"]):(g["jobs"],g["companies"]) for g in published["groups"]}
        singles = dict(db.sql("select skill,count(*) from tx,unnest(items) t(skill) group by skill").fetchall())
        for r in published["rules"]:
            a,b = r["first"],r["second"]
            jobs,_ = actual[tuple(sorted((a,b)))]
            assert r["base_jobs"] == singles[a] and isclose(r["confidence"],jobs/singles[a])
            assert isclose(r["support"],jobs/n) and isclose(r["lift"],jobs*n/(singles[a]*singles[b]))
    return dict(application=published["application"],transactions=n,groups=len(actual),rules=len(published["rules"]),by_type=by_type)


def run(spark_dir, version, report):
    history = ROOT / "报告材料/第7轮"
    cases = json.loads((history / "冻结条件.json").read_text(encoding="utf-8"))
    if version==VERSION:
        with gzip.open(history / "单机穷举.json.gz", "rt", encoding="utf-8") as src:
            old = {r["id"]:(r["states"].get("scored",0),r["best"]) for r in json.load(src)}
    else:
        baseline = json.loads((REPORT/"推荐与共现对账.json").read_text(encoding="utf-8"))
        old = {r["id"]:(r["scored"],r["best"]) for r in baseline["cases"]}
    with gzip.open(spark_dir / "scores-ids.json.gz", "rt", encoding="utf-8") as src:
        distributed = {r["id"]:r for r in json.load(src)}
    result = []
    for q in (q for q in cases if q["id"] in ("Q01","Q11","Q21")):
        cid = q["id"]
        query = RecommendationQuery(**{**{k:v for k,v in q.items() if k!="id"}, "version":version,
                                       "include_scores":True, "size":200})
        with session(version) as (meta,db):
            base(db,query,"cs")
            personal = Personal(db,query,meta)
            response = personal.response(db)
            db.read_parquet(str(ROOT/"报告材料/第3轮/split.parquet")).create_view("folds")
            jobs = db.sql("""select j.canonical_job_id,j.company_id,recruit_type,directions,has_text,degree_status,
                degree_values,grad_year_source,gate_terms,hard_groups,hard_status,fold,eligible,null as places
                from jobs j semi join base_ids b on j.canonical_job_id=b.id left join folds f using(canonical_job_id)"""
                ).to_arrow_table().to_pylist()
            truth, _ = evaluate(q,jobs,meta["vocab"],meta.get("max_availability",False))
            assert [r["gain"] for r in response["scores"]] == truth["scores"] == distributed[cid]["scores"]
            assert (response["base"],response["scored"],response["best"],response["tied"]) == (
                truth["base"],truth["states"]["scored"],truth["best"],truth["tied"])
            assert truth["lists"] == distributed[cid]["lists"]
            for key,ids in truth["lists"].items():
                assert sorted(personal.ids(tuple(key.split("|")))) == ids
            times = {"signed":[],"grouped":[]}
            updates = {}
            for method in ("signed","grouped","grouped","signed"):
                start = perf_counter()
                counts,_,updates[method] = count_partition(personal.entries.values(),personal.pool,method)
                scores = restore(dict(enumerate(counts)),personal.pool,method)
                times[method].append(1000*(perf_counter()-start))
                assert scores == truth["scores"]
            masks = [m for m in personal.entries.values() if m and 0 not in m]
            result.append(dict(id=cid, type=q["types"][0], base=response["base"], previous_scored=old[cid][0],
                               scored=response["scored"], previous_best=old[cid][1], best=response["best"],
                               winners=truth["winners"], scores=len(scores), id_lists=len(truth["lists"]),
                               gains_checked=sum(len(v) for v in truth["lists"].values()), eligible_masks=len(masks),
                               different_masks=len({tuple(sorted(set(m))) for m in masks}), updates=updates,
                               count_median_ms={k:round(median(v),3) for k,v in times.items()}))
    log = json.loads((spark_dir/"timings.json").read_text(encoding="utf-8"))
    cluster = {}
    for method in ("signed","grouped"):
        runs = [r for r in log["runs"] if r["method"]==method]
        cluster[method] = dict(seconds=[r["seconds"] for r in runs], median_seconds=median(r["seconds"] for r in runs),
                               updates=sum(t[3] for t in runs[0]["tasks"]), workers=sorted({t[1] for t in runs[0]["tasks"]}))
    save_json(report/"推荐与共现对账.json",dict(version=version,cases=result,spark=log["application"],cluster=cluster,fp=check_fp(version)))
    print("三方一致",sum(r["scores"] for r in result),"个方案得分，",sum(r["id_lists"] for r in result),"份岗位名单")


def live(url, spark_dir, version, report):
    def call(path, body=None):
        payload = None if body is None else json.dumps(body).encode("utf-8")
        request = Request(url+"/api/"+path,data=payload,headers={"Content-Type":"application/json"})
        with urlopen(request,timeout=30) as reply:
            return json.load(reply)
    assert call("options")["version"] == version
    fp = call("skill-associations")
    assert fp == skill_associations(version)
    with gzip.open(spark_dir/"scores-ids.json.gz","rt",encoding="utf-8") as src:
        expected = {r["id"]:r for r in json.load(src)}
    cases = json.loads((ROOT/"报告材料/第7轮/冻结条件.json").read_text(encoding="utf-8"))
    checked = []
    for q in (q for q in cases if q["id"] in expected):
        query = {k:v for k,v in q.items() if k not in ("id","version")}
        rec = call("recommendations",dict(**query,include_scores=True))
        gold = expected[q["id"]]
        assert rec["version"]==version and [s["gain"] for s in rec["scores"]]==gold["scores"]
        # 从响应给出的链接回查最优方案，逐页对照服务器上真正返回的岗位。
        best = rec["suggestions"][0]
        follow = best["query"]
        ids = []
        while len(ids) < best["gain"]:
            page = call("jobs",{**follow,"page":1+len(ids)//200,"size":200})
            assert page["version"]==version and page["items"]
            ids.extend(r["id"] for r in page["items"])
        assert sorted(ids)==gold["lists"]["|".join(sorted(best["skills"]))]
        checked.append(dict(id=q["id"],base=rec["base"],scored=rec["scored"],best=rec["best"],
                            skills=best["skills"],matched_ids=len(ids),matched_scores=len(rec["scores"])))
    save_json(report/"线上发布核验.json",dict(version=version,url=url,cases=checked,fp_application=fp["application"]))
    print("已核对线上默认版本",version)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--spark-dir",type=Path)
    p.add_argument("--pool",action="store_true",help="与技能基线核对硬件模型发布版")
    p.add_argument("--live-url",help="从实际运行的服务回查当前版本及名单")
    args = p.parse_args()
    from pipeline import pool_release
    version,report = (pool_release.VERSION,pool_release.REPORT) if args.pool else (VERSION,REPORT)
    spark_dir = args.spark_dir or report/"YARN"
    if args.live_url:
        live(args.live_url,spark_dir,version,report)
    else:
        run(spark_dir,version,report)
