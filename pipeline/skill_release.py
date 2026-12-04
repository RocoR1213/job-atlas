"""从技能变更表生成完整的候选发布版，重算受影响的固定画像与校招关联统计。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .publish_round5 import TABLES, dump, read, verify
from .r4_score import SkillPool, count_partition, gate_status, restore
from .skill_revision import BASE, VERSION, COLUMNS, ROOT, OUT


def rebuild_fixed(db, source, stage, meta, changed):
    """更新受影响的校招画像，复用全部画像行重算得分与技能对。"""
    profile = meta["batch_profile"]
    updates = []
    for row in changed:
        row["gates"] = [SimpleNamespace(**g) for g in row["gates"]]
        ev = [e for e in row["evidence"] if e["kind"] in ("技能", "AI")]
        updates.append(dict(id=row["canonical_job_id"], company_id=row["company_id"],
                       state=gate_status(SimpleNamespace(**row),profile,max_availability=meta.get("max_availability",False)), hard_status=row["hard_status"],
                       groups=row["hard_groups"], preferred=row["preferred_skills"], evidence=json.dumps(ev,ensure_ascii=False)))
    db.register("updated", pa.Table.from_pylist(updates, schema=pq.read_schema(source/"profile_jobs.parquet")))
    db.sql("from old_profile anti join updated using(id) union all from updated").write_parquet(
        str(stage / "profile_jobs.parquet"), compression="zstd")
    db.read_parquet(str(stage / "profile_jobs.parquet")).create_view("fixed")
    pool = SkillPool(meta["vocab"], profile)
    masks = (pool.masks(g) for (g,) in db.sql("select groups from fixed where state='可计分'").fetchall())
    counts, _, _ = count_partition(masks,pool,"grouped")
    scores = restore(dict(enumerate(counts)),pool,"grouped")
    data = [dict(skills=list(plan),gain=score) for plan,score in zip(pool.plans,scores,strict=True)]
    pq.write_table(pa.Table.from_pylist(data,schema=pq.read_schema(source/"batch_scores.parquet")), stage/"batch_scores.parquet",
                   compression="zstd")
    # 这张表服务旧版固定校招画像，全站三类岗位的频繁项集由 Spark FP-Growth 生成。
    db.sql("""create temp table tx as select id,company_id,
        list_distinct(list_transform(list_filter(groups,g->len(g)=1),g->g[1])) items
        from fixed where hard_status='已解析硬组' and len(items)>0""")
    db.sql("""with singles as (select unnest(items) skill from tx),
        freq as (select skill,count(*) n from singles group by skill),
        pairs as (select a.first,b.second,count(*)::bigint jobs,count(distinct company_id)::bigint companies
        from tx,unnest(items) a(first),unnest(items) b(second) where a.first!=b.second
        group by 1,2 having jobs>=30 and companies>=3)
        select first,second,jobs/f1.n as confidence,jobs*(select count(*) from tx)/(f1.n*f2.n) as lift,
        jobs/(select count(*) from tx) as support,jobs,companies,(select count(*) from tx)::bigint as transactions
        from pairs join freq f1 on first=f1.skill join freq f2 on second=f2.skill order by jobs desc,first,second
        """).write_parquet(str(stage / "rules.parquet"), compression="zstd")
    for table in ("profile_jobs","rules","batch_scores"):
        meta["rows"][table] = pq.ParquetFile(stage/(table+".parquet")).metadata.num_rows


def build(published, revision):
    source, target = published / BASE, published / VERSION
    if target.is_dir():
        verify(target, VERSION)
        return target
    meta = read(source / "manifest.json")
    with TemporaryDirectory(dir=published) as tmp, duckdb.connect(config={"threads": 2}) as db:
        stage = Path(tmp) / VERSION
        stage.mkdir()
        # 不变的表与第一次答辩版共享只读文件，新发布目录只写发生变化的四张表。
        for table in set(TABLES) - {"jobs", "profile_jobs", "batch_scores", "rules"}:
            os.link(source / (table+".parquet"), stage / (table+".parquet"))
        db.read_parquet(str(revision / "changes.parquet")).create_view("changes")
        if (revision / "jobs.parquet").exists():
            os.link(revision / "jobs.parquet", stage / "jobs.parquet")
        else:
            db.read_parquet(str(source / "jobs.parquet")).create_view("old_jobs")
            columns = ", ".join(f"coalesce(d.{k}, j.{k}) as {k}" for k in COLUMNS[1:])
            db.sql(f"select j.* replace ({columns}) from old_jobs j left join changes d using(canonical_job_id)").write_parquet(
                str(stage / "jobs.parquet"), compression="zstd")
        db.read_parquet(str(stage / "jobs.parquet")).create_view("jobs")
        old_profile = source / "profile_jobs.parquet"
        db.read_parquet(str(old_profile)).create_view("old_profile")
        changed = db.sql("""select j.* from jobs j semi join changes using(canonical_job_id)
            semi join old_profile p on p.id=j.canonical_job_id""").to_arrow_table().to_pylist()
        rebuild_fixed(db,source,stage,meta,changed)
        meta.update(version=VERSION, inputs=[BASE, "skills-v2"], skill_rules="skills-v2")
        meta.pop("seconds", None)
        meta["revision_sha256"] = hashlib.sha256((revision / "changes.parquet").read_bytes()).hexdigest()
        dump(stage/"manifest.json",meta)
        verify(stage, VERSION)
        stage.rename(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", type=Path, default=ROOT / "data/published")
    parser.add_argument("--revision", type=Path, default=OUT)
    args = parser.parse_args()
    print(build(args.published, args.revision))
