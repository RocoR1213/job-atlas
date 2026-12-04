"""独立读回清洗层，比较整表内容并导出真实岗位例证。"""
import argparse
import hashlib
import json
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

    def query(sql):
        result = db.execute(sql)
        keys = [v[0] for v in result.description]
        return [dict(zip(keys,row)) for row in result.fetchall()]

    # 对每行全部字段编码，按行摘要排序后汇总，消除分片、行序差异。
    summary = {}
    for name in TABLES:
        digest = hashlib.sha256()
        total = 0
        rows = db.execute(f"SELECT sha256(to_json(t)) h FROM {name} t ORDER BY h")
        while batch := rows.fetchmany(8192):
            for (value,) in batch:
                digest.update(bytes.fromhex(value))
            total += len(batch)
        summary[name] = {"rows":total, "content_sha256":digest.hexdigest()}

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

    dup = query("""SELECT s.id,s.company_name,s.source_job_id,s.title,s.cities,s.url,s.canonical_job_id
        FROM job_source s WHERE title LIKE '%J28422%' ORDER BY id""")
    changan=[r for r in dup if "大数据分析" in r["title"] and "长安" in r["company_name"]]
    if len(changan)!=2 or len({r["canonical_job_id"] for r in changan})!=1:
        raise ValueError("长安双来源样例核对失败")
    missing=query("""SELECT representative_id,title,canonical_job_id,description,requirements FROM canonical_job
        WHERE is_visible AND NOT has_text ORDER BY canonical_job_id LIMIT 1""")[0]
    multi=query("""SELECT canonical_job_id,province_code FROM vis WHERE city_code IS NOT NULL GROUP BY 1,2
        HAVING count(DISTINCT city_code)=2 ORDER BY 1,2 LIMIT 1""")[0]
    wh=" WHERE canonical_job_id=? AND province_code=?"
    multi["city_counts"]=db.execute("SELECT city_name,count(DISTINCT canonical_job_id) FROM vis"+wh+
                " AND city_code IS NOT NULL GROUP BY 1 ORDER BY 1",list(multi.values())).fetchall()
    multi["province_count"]=db.execute("SELECT count(DISTINCT canonical_job_id) FROM vis"+wh,
                [multi["canonical_job_id"],multi["province_code"]]).fetchone()[0]
    scopes={}
    for name in ["job_source","canonical_job"]:
        scopes[name]=query(f"""SELECT count(*) total,count(*) FILTER(WHERE is_visible) visible,
            count(*) FILTER(WHERE NOT has_text) missing,count(*) FILTER(WHERE is_visible AND NOT has_text)
            visible_missing FROM {name}""")[0]
    return dict(tables=summary,checks=errors,scopes=scopes,duplicate_example=dup,missing_example=missing,
        multi_city_example=multi,locations=query("""SELECT level,count(*) source_locations,
            count(DISTINCT canonical_job_id) visible_jobs FROM vis GROUP BY level ORDER BY level"""),
        unknown_examples=query("""SELECT raw_place,count(*) n FROM vis WHERE level='unknown' GROUP BY 1
            ORDER BY n DESC,raw_place LIMIT 20"""))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ["raw","clean","output"]:
        p.add_argument("--"+arg,type=Path,required=True)
    args=p.parse_args()
    result=audit(args.raw,args.clean)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result["scopes"],ensure_ascii=False))

