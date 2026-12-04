"""将通过留出评价的模型岗位发布到默认计算机池，并重算固定校招画像。"""
import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from .publish_round5 import TABLES, dump, read, verify
from .skill_release import rebuild_fixed
from .skill_revision import ROOT, SNAP, VERSION as SKILL_BASE

MODEL = "direction-hardware-v1"
VERSION = SNAP+"-pool-v3-e1"
REPORT = ROOT/"报告材料/岗位池升级"


def build(published, scores, evidence, comparison):
    result = read(comparison)
    if not result["promote"]:
        raise ValueError("模型未通过留出评价")
    source, target = published/SKILL_BASE, published/VERSION
    if target.is_dir():
        verify(target,VERSION)
        return target
    meta = read(source/"manifest.json")
    n_candidates = sum(r["count"] for r in result["transitions"])
    n_selected = sum(r["count"] for r in result["transitions"] if r["accepted"])
    with TemporaryDirectory(dir=published) as tmp, duckdb.connect(config={"threads":2}) as db:
        stage = Path(tmp)/VERSION
        stage.mkdir()
        for name in set(TABLES)-{"jobs","profile_jobs","batch_scores","rules"}:
            os.link(source/(name+".parquet"),stage/(name+".parquet"))
        db.read_parquet(str(source/"jobs.parquet")).create_view("previous")
        db.read_parquet(str(scores/"*.parquet")).create_view("scores")
        db.read_parquet(str(evidence)).create_view("proofs")
        observed = db.sql("""select count(*),count(distinct s.canonical_job_id),count(*) filter(where accepted),
            count(*) filter(where j.is_visible and j.has_text and j.origin in ('模型疑似','未补入'))
            from scores s left join previous j using(canonical_job_id)""").fetchone()
        if observed!=(n_candidates,n_candidates,n_selected,n_candidates):
            raise ValueError(f"候选岗位与模型产物行数不符 {observed}")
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
                    pool_model=dict(name=MODEL,threshold=result["holdout"]["trained"]["threshold"],
                                    application=result["application"],candidates=n_candidates,above_threshold=n_selected,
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
    p.add_argument("--evidence",type=Path,default=ROOT/"data/revisions"/MODEL/"admission.parquet")
    p.add_argument("--comparison",type=Path,default=REPORT/"模型对照.json")
    args=p.parse_args()
    print(build(args.published,args.scores,args.evidence,args.comparison))
