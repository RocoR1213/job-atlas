"""本机 DuckDB 与集群 Spark 共用的岗位清洗 SQL。"""
import argparse
from pathlib import Path
import tempfile

KEY = "canonical_job_id"
TABLES = ["job", "company", "job_text", "job_event", "source_run"]


def clean(view, save, spark):
    # 仅合并企业、上游编号、招聘类型、标题、地点集合均一致的来源记录。
    array = "from_json(cities,'array<string>')" if spark else "cast(cities as varchar[])"
    places = (f"to_json(array_sort(array_distinct({array})))" if spark
              else f"to_json(list_sort(list_distinct({array})))")
    view("identity_keys", f"""SELECT j.*, {places} AS place_key,
        CASE WHEN company_id IS NULL OR trim(coalesce(source_job_id,''))=''
          OR trim(coalesce(title,''))='' OR coalesce({places},'[]') IN ('[]','["全国"]')
          THEN id ELSE '' END AS separate_id
        FROM job j""")
    view("identified", """SELECT id, min(id) OVER (PARTITION BY company_id, source_job_id,
         recruit_type,trim(title),place_key,separate_id) AS canonical_job_id FROM identity_keys""")
    body = ("concat(coalesce(t.description,''),coalesce(t.requirements,''))")
    pattern = (f"{body} RLIKE r'(?U)[^\\s\\u001c-\\u001f]'" if spark else
               f"regexp_matches({body}, '[^[:space:]\\p{{Z}}\\x1c-\\x1f\\x85]')")
    save("job_source", f"""SELECT j.*, i.canonical_job_id, c.name AS company_name,
        (closed_at IS NULL AND (apply_end IS NULL OR apply_end >= '2026-11-20')) AS is_visible,
        {pattern} AS has_text FROM job j JOIN identified i ON j.id=i.id
        LEFT JOIN company c ON j.company_id=c.id LEFT JOIN job_text t ON j.id=t.job_id""")
    view("ranked", """SELECT s.*, count(*) OVER (PARTITION BY canonical_job_id) AS source_count,
        row_number() OVER (PARTITION BY canonical_job_id
        ORDER BY is_visible DESC,has_text DESC,last_seen DESC NULLS LAST,id) AS choice
        FROM job_source s""")
    save("canonical_job", """SELECT r.canonical_job_id,r.id AS representative_id,r.snapshot_id,r.source_count,
        r.company_id,r.company_name,r.title,r.category,r.subcategory,r.recruit_type,r.is_visible,r.has_text,
        r.degree_min,r.department,r.grad_year,r.batch,r.apply_end,r.publish_at,r.url,
        t.description,t.requirements FROM ranked r LEFT JOIN job_text t ON r.id=t.job_id WHERE choice=1""")
    save("job_direction", """SELECT DISTINCT canonical_job_id,category,subcategory FROM job_source
        WHERE trim(coalesce(subcategory,''))<>''""")
    if spark:
        view("expanded", f"SELECT id,canonical_job_id,explode_outer({array}) AS raw_place FROM job_source")
    else:
        view("expanded", f"""SELECT id,canonical_job_id,raw_place FROM job_source
            LEFT JOIN LATERAL unnest({array}) locations(raw_place) ON true""")
    save("job_location", """SELECT DISTINCT e.id AS source_record_id,e.canonical_job_id,e.raw_place,
        p.province_code,p.province_name,p.city_code,p.city_name,coalesce(p.level,'unknown') AS level,
        'places-v1' AS dictionary_version FROM expanded e LEFT JOIN places p ON trim(e.raw_place)=p.alias""")
    view("visible_locations", """SELECT l.* FROM job_location l JOIN job_source j ON j.id=l.source_record_id
        WHERE j.is_visible""")
    save("region_counts", """SELECT 'province' AS level,province_code AS code,province_name AS name,
        count(DISTINCT canonical_job_id) AS jobs FROM visible_locations WHERE province_code IS NOT NULL
        GROUP BY province_code,province_name UNION ALL
        SELECT 'city',city_code,city_name,count(DISTINCT canonical_job_id) FROM visible_locations
        WHERE city_code IS NOT NULL GROUP BY city_code,city_name""")
    stamp = "TIMESTAMP" if spark else "TIMESTAMPTZ"
    save("event_daily", f"""SELECT cast(cast(e.ts AS {stamp}) AS DATE) AS day,j.source_id,j.recruit_type,
        e.type,count(*) AS source_events,count(DISTINCT j.canonical_job_id) AS canonical_jobs
        FROM job_event e LEFT JOIN job_source j ON e.job_id=j.id
        GROUP BY cast(cast(e.ts AS {stamp}) AS DATE),j.source_id,j.recruit_type,e.type""")
    save("collection_daily", f"""SELECT cast(cast(ts as {stamp}) as date) AS day,source_id,status,
        count(*) AS runs FROM source_run GROUP BY cast(cast(ts as {stamp}) as date),source_id,status""")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=["spark","duckdb"], required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--places", required=True)
    args = parser.parse_args()
    raw = args.input.rstrip("/")
    output = args.output.rstrip("/")
    if args.engine == "spark":
        from pyspark.sql import SparkSession
        db = SparkSession.builder.appName("Job Atlas - Round 2 cleaning").getOrCreate()
        db.conf.set("spark.sql.session.timeZone","Asia/Shanghai")
        for name in TABLES:
            db.read.parquet(f"{raw}/{name}").createOrReplaceTempView(name)
        db.read.option("header",True).csv(args.places).createOrReplaceTempView("places")
        def view(name,sql):
            db.sql(sql).createOrReplaceTempView(name)
        def save(name,sql):
            path=f"{output}/{name}"
            db.sql(sql).write.option("compression","zstd").parquet(path)
            db.read.parquet(path).createOrReplaceTempView(name)
        clean(view,save,True)
        db.stop()
    else:
        import duckdb
        db=duckdb.connect()
        db.execute("SET TimeZone='Asia/Shanghai'")
        for name in TABLES:
            db.read_parquet(f"{raw}/{name}/*.parquet").create_view(name)
        db.read_csv(args.places,header=True,all_varchar=True).create_view("places")
        dest=Path(output)
        dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.exists():
            raise FileExistsError(dest)
        with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
            stage=Path(temp)/"clean"
            stage.mkdir()
            def view(name,sql):
                db.sql(sql).create_view(name)
            def save(name,sql):
                folder=stage/name
                folder.mkdir()
                file=folder/"part-00000.parquet"
                db.sql(sql).to_parquet(str(file),compression="zstd")
                db.read_parquet(str(file)).create_view(name)
            clean(view,save,False)
            db.close()
            stage.rename(dest)


if __name__=="__main__":
    main()

