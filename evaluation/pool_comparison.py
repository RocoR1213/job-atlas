"""在同一批岗位上比较历版分数、默认池和既有盲测答案。"""
import argparse
import json
from urllib.parse import quote
from urllib.request import Request, urlopen

import duckdb

from pipeline.pool_release import MODEL, REPORT, VERSION
from pipeline.skill_revision import ROOT, VERSION as BASE, save_json


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def run():
    release=ROOT/"data/published"
    audit=read(REPORT/"入池原句核对.json")
    answers=read(ROOT/"报告材料/第7轮/个人盲测结果.json")["details"]
    with duckdb.connect() as db:
        db.read_parquet(str(release/BASE/"jobs.parquet")).create_view("previous")
        db.read_parquet(str(release/VERSION/"jobs.parquet")).create_view("latest")
        db.read_parquet(str(ROOT/"data/revisions/direction-context-v1/*.parquet")).create_view("context")
        db.read_parquet(str(ROOT/"data/revisions"/MODEL/"candidate_scores/*.parquet")).create_view("scores")
        db.sql("""create temp view paired as select j.canonical_job_id,j.title,j.recruit_type,j.hard_status as previous_skills,n.hard_status as current_skills,
            j.origin as previous_origin,
            j.origin in ('原标签','规则补回') as previous_in, j.model_score as original_score,
            c.new_score as context_score,s.score as hardware_score,s.accepted as score_pass,
            n.origin as current_origin,n.origin in ('原标签','规则补回','模型识别') as current_in,
            n.pool_evidence from previous j join latest n using(canonical_job_id)
            left join context c using(canonical_job_id) left join scores s using(canonical_job_id) where j.is_visible""")
        def get(jid):
            return db.execute("from paired where canonical_job_id=?",[jid]).to_arrow_table().to_pylist()[0]
        sample=[{**get(r["canonical_job_id"]),"description":r["description"]} for r in audit["score_sample"]]
        personal=[{**get(r["id"]),"answer":r["human"]} for r in answers if r["field"]=="cs"]
        agreements={k:sum((r["answer"]=="是")==r[k] for r in personal) for k in ("previous_in","current_in")}
        churn=db.sql("""select count(*) filter(where previous_in and not current_in) as lost,
            count(*) filter(where not previous_in and current_in) as gained,count(*) filter(where previous_in) as old_total,
            count(*) filter(where current_in) as new_total from paired""").to_arrow_table().to_pylist()[0]
        assert churn["lost"]==0 and churn["gained"]==sum(r["admitted"] for r in audit["counts"])
        # 按招聘类型核对已提取出必需技能的岗位，复用技能版的统计口径。
        parsed=db.sql("""select recruit_type,count(*) filter(where previous_in and previous_skills='已解析硬组') as previous,
            count(*) filter(where current_in and current_skills='已解析硬组') as current from paired
            group by recruit_type order by recruit_type""").to_arrow_table().to_pylist()
        # 同阈值对照单列，区分加入新负例与调整运行阈值对识别结果的影响。
        db.read_parquet(str(REPORT/"evaluation_scores/*.parquet")).create_view("evaluation")
        threshold=read(REPORT/"模型对照.json")["holdout"]["trained"]["threshold"]
        fixed=db.execute("""select panel,label,count(*) as cases,
            count(*) filter(where prior>=.7) as prior_070,count(*) filter(where trained>=.7) as trained_070,
            count(*) filter(where trained>=?) as trained_selected from evaluation
            where fold='blind' group by 1,2 order by 1,2""",[threshold]).to_arrow_table().to_pylist()
    save_json(REPORT/"同岗新旧对照.json",dict(baseline=BASE,version=VERSION,scope=churn,parsed_skills=parsed,at_same_threshold=fixed,
              personal_agreement=agreements,personal=personal,actual_score_sample=sample))
    print(churn,agreements)


def live(url):
    def api(path, body=None):
        data=None if body is None else json.dumps(body).encode("utf-8")
        request=Request(url+"/api/"+path,data=data,headers={"Content-Type":"application/json"})
        with urlopen(request,timeout=30) as reply:
            return json.load(reply)
    recorded=read(REPORT/"同岗新旧对照.json")
    added,total=recorded["scope"]["gained"],recorded["scope"]["new_total"]
    options=api("options")
    assert options["version"]==VERSION and options["scopes"]==["all","cs"]
    market=api("market",{"scope":"cs"})
    ai=api("ai",{})
    fp=api("skill-associations")
    jobs=api("jobs",{"scope":"cs","directions":["方向未细分"],"size":1})
    assert all(a["version"]==VERSION for a in (market,ai,fp,jobs))
    assert market["total"]["jobs"]==ai["total"]["base"]==sum(r["visible"] for r in fp["by_type"].values())==total
    assert sum(r["base"] for r in ai["cells"] if r["direction"]=="方向未细分")==jobs["total"]==added
    examples=[]
    # 从线上岗位详情取原文，分别核对树脂配方岗及先前盲测的真正软件岗。
    resin=next(r for r in recorded["actual_score_sample"] if "树脂配方" in (r["description"] or ""))
    mes=next(r for r in recorded["personal"] if not r["previous_in"] and r["current_in"] and r["answer"]=="是")
    for row in (resin,mes):
        detail=api("jobs/"+quote(row["canonical_job_id"],safe=""))["job"]
        evidence=detail["pool_evidence"]
        assert detail["origin"]==row["current_origin"] and bool(evidence)==row["current_in"]
        if evidence:
            assert detail[evidence["field"]][evidence["start"]:evidence["end"]]==evidence["quote"]
        examples.append(dict(id=row["canonical_job_id"],title=detail["title"],origin=detail["origin"],evidence=evidence))
    old=api("options?version="+BASE)
    assert old["version"]==BASE and "cs_suspected" in old["scopes"]
    save_json(REPORT/"线上岗位池口径.json",dict(version=VERSION,scope=options["scopes"],map_jobs=total,
              ai_jobs=ai["total"]["base"],fp_visible=fp["by_type"],model_jobs=jobs["total"],detail=examples,baseline_replay=BASE))
    print("线上岗位池",total,"岗，按来源回查",added,"岗")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live-url")
    args=p.parse_args()
    if args.live_url:
        live(args.live_url)
    else:
        run()
