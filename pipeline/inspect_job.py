"""按规范岗位 ID 查询本地第 3 轮产物及原句。"""
import argparse
from pathlib import Path
import duckdb

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ids",nargs="+")
    p.add_argument("--kind",choices=["AI","方向","学历","技能","经验","实习时长","届别"])
    p.add_argument("--relation",default="")
    p.add_argument("--limit",type=int,default=3)
    a=p.parse_args()
    base=Path(__file__).resolve().parents[1]/"data/conditions/e238eba66ce6187eac5c/round3-v1/job_conditions"
    db=duckdb.connect()
    db.read_parquet(str(base/"*.parquet")).create_view("conditions")
    clean=Path(__file__).resolve().parents[1]/"data/clean/e238eba66ce6187eac5c/round2-v1/canonical_job"
    db.read_parquet(str(clean/"*.parquet")).create_view("jobs")
    for key in a.ids:
        row=db.execute("""select j.title,c.degree_source,origin,directions,degree_status,hard_status,ai_level,model_score,evidence
                          from conditions c join jobs j using(canonical_job_id) where canonical_job_id=?""",[key]).fetchone()
        if row is None: print(key,"未找到");continue
        title,source_degree,origin,dirs,degree,hard,ai,score,events=row
        print(key,title,origin,"/".join(dirs),f"{score:.3f}" if score is not None else "",degree,hard,ai)
        if a.kind=="学历": print("  结构化 degree_min =",source_degree)
        matches=[e for e in events if (not a.kind or e["kind"]==a.kind) and a.relation in e["relation"]]
        for e in matches[:a.limit]:
            print(f"  {e['field']}[{e['start']}:{e['end']}] {e['kind']}·{e['relation']}  {e['quote']}")

