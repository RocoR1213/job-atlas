"""发布前检查清洗表的来源映射、主键和地区统计。"""
import argparse
from pathlib import Path

import duckdb

TABLES = ("job_source", "canonical_job", "job_direction", "job_location", "region_counts",
          "event_daily", "collection_daily")


def audit(raw, clean):
    db = duckdb.connect(config={"threads": 2, "memory_limit": "750MB"})
    for name in TABLES:
        db.read_parquet(str(clean/name/"*.parquet")).create_view(name)
    for name in ["job","job_text","job_event","source_run"]:
        db.read_parquet(str(raw/name/"*.parquet")).create_view("raw_"+name)

    checks = {
        "raw_source_id_difference": """SELECT count(*) FROM raw_job r FULL JOIN job_source j USING(id)
            WHERE j.id IS NULL OR r.id IS NULL""",
        "duplicate_source_rows": "SELECT count(*)-count(DISTINCT id) FROM job_source",
        "duplicate_canonical_ids":"SELECT count(*)-count(DISTINCT canonical_job_id) FROM canonical_job",
        "source_count_difference":"""SELECT count(*) FROM (SELECT canonical_job_id,count(*) n FROM job_source GROUP BY 1) s
            FULL JOIN canonical_job j USING(canonical_job_id) WHERE s.n IS DISTINCT FROM j.source_count""",
        "source_without_location":"SELECT count(*) FROM job_source s ANTI JOIN job_location l ON s.id=l.source_record_id",
        "event_count_difference":"SELECT abs((SELECT count(*) FROM raw_job_event)-sum(source_events)) FROM event_daily",
        "run_count_difference":"SELECT abs((SELECT count(*) FROM raw_source_run)-sum(runs)) FROM collection_daily",
    }
    errors={k:db.execute(sql).fetchone()[0] for k,sql in checks.items()}
    if any(errors.values()):
        raise ValueError(errors)
    db.execute("""CREATE VIEW vis AS SELECT l.* FROM job_location l JOIN job_source s ON l.source_record_id=s.id
                               WHERE s.is_visible""")
    # 独立从去重后的“岗位、地区”对还原地图计数。
    for level in ("province","city"):
        diff = db.execute(f"""WITH pairs AS (SELECT DISTINCT canonical_job_id,{level}_code AS code FROM vis
            WHERE {level}_code IS NOT NULL), expected AS (SELECT code,count(*) n FROM pairs GROUP BY code)
            SELECT count(*) FROM expected FULL JOIN (SELECT * FROM region_counts WHERE level=?) r USING(code)
            WHERE n IS DISTINCT FROM jobs""",[level]).fetchone()[0]
        if diff: raise ValueError(f"{level} 行政区计数不一致")

    db.close()


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ["raw","clean"]:
        p.add_argument("--"+arg,type=Path,required=True)
    args=p.parse_args()
    audit(args.raw, args.clean)
