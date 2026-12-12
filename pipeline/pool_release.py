"""将模型得分达标且有技术职能原句的岗位加入计算机岗位池，并重算固定校招画像。"""
import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from .pool_evidence import collect
from .publish_data import TABLES, dump, read, verify
from .skill_release import rebuild_fixed
from .skill_revision import ROOT, SNAP, VERSION as SKILL_BASE

MODEL = "direction-hardware-v1"
VERSION = SNAP+"-pool-v3-e1"
THRESHOLD = 0.45


def build(published, scores):
    source, target = published/SKILL_BASE, published/VERSION
    if target.is_dir():
        verify(target,VERSION)
        return target
    meta = read(source/"manifest.json")
    with TemporaryDirectory(dir=published) as tmp, duckdb.connect(config={"threads":2}) as db:
        stage = Path(tmp)/VERSION
        stage.mkdir()
        for name in set(TABLES)-{"jobs","profile_jobs","batch_scores","rules"}:
            os.link(source/(name+".parquet"),stage/(name+".parquet"))
        db.read_parquet(str(source/"jobs.parquet")).create_view("previous")
        db.read_parquet(str(scores/"*.parquet")).create_view("predictions")
        db.sql(f"""create temp view scores as
            select canonical_job_id, score, score >= {THRESHOLD} as accepted from predictions""")
        # 模型输出应恰好覆盖需要补识别的候选集合，避免漏掉或重复发布岗位。
        db.sql("""create temp view candidates as select canonical_job_id from previous
            where is_visible and has_text and origin in ('模型疑似','未补入') and model_score is not null""")
        n_candidates, n_selected, unique_ids, matches = db.sql("""
            select count(*), count(*) filter(where accepted), count(distinct s.canonical_job_id),
                   count(c.canonical_job_id) from scores s left join candidates c using(canonical_job_id)
        """).fetchone()
        if not n_candidates == unique_ids == matches == db.table("candidates").count("*").fetchone()[0]:
            raise ValueError("模型输出与候选岗位集合不一致")
        db.register("proofs", collect(db))
        proved,unique_ids,valid=db.sql("""select count(*),count(distinct p.canonical_job_id),count(*) filter(where
            s.accepted and p.quote=substring(case p.field when 'title' then j.title when 'description' then j.description
            when 'requirements' then j.requirements end,p.start+1,p.end-p.start)) from proofs p
            left join scores s using(canonical_job_id) left join previous j using(canonical_job_id)""").fetchone()
        if proved!=unique_ids or valid!=proved:
            raise ValueError("入池岗位主键或原句位置与快照不符")
        # 二分类只确认计算机岗位，单列未细分方向；原岗位的上游细分类仍保存在 subcategory。
        db.sql(f"""select j.* replace (case when p.canonical_job_id is not null then '模型识别'
            when s.score is not null then '未补入' else j.origin end as origin,
            case when p.canonical_job_id is not null then ['方向未细分'] else j.directions end as directions,
            coalesce(s.score,j.model_score) as model_score),
            case when p.canonical_job_id is not null then struct_pack(field:=p.field,start:=p.start,"end":=p.end,quote:=p.quote) end as pool_evidence,
            case when s.score is not null then '{MODEL}' when j.model_score is not null then 'round3-v1' end as model_version
            from previous j left join scores s using(canonical_job_id) left join proofs p using(canonical_job_id)
            """).write_parquet(str(stage/"jobs.parquet"),compression="zstd")
        db.read_parquet(str(stage/"jobs.parquet")).create_view("jobs")
        db.read_parquet(str(source/"profile_jobs.parquet")).create_view("old_profile")
        recruit = meta["batch_profile"]["recruit_type"]
        changed = db.execute("select * from jobs where origin='模型识别' and is_visible and recruit_type=?", [recruit]).to_arrow_table().to_pylist()
        rebuild_fixed(db,source,stage,meta,changed)
        stats = db.sql("""select recruit_type,origin,count(*) jobs from jobs where is_visible
            and origin in ('原标签','规则补回','模型识别') group by 1,2 order by 1,2""").to_arrow_table().to_pylist()
        if sum(r["jobs"] for r in stats if r["recruit_type"]==recruit)!=meta["rows"]["profile_jobs"]:
            raise ValueError("校招画像与默认岗位池不一致")
        meta.update(version=VERSION,inputs=[SKILL_BASE,MODEL],model=MODEL,
                    pool_model=dict(name=MODEL,threshold=THRESHOLD,
                                    candidates=n_candidates,above_threshold=n_selected,
                                    evidence="role-evidence-v1",added=proved,counts=stats))
        meta["directions"] = [*meta["directions"],"方向未细分"]
        dump(stage/"manifest.json",meta)
        verify(stage,VERSION)
        stage.rename(target)
    return target


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--published",type=Path,default=ROOT/"data/published")
    p.add_argument("--scores",type=Path,default=ROOT/"data/revisions"/MODEL/"candidate_scores")
    args=p.parse_args()
    print(build(args.published, args.scores))
