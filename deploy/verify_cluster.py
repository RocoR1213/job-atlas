"""在 YARN 上用 Spark 复核同一快照的六张源表与正文左连接。"""
import json
import socket
import sys

from pyspark.sql import SparkSession, functions as F

spark = SparkSession.builder.appName("Job Atlas - HDFS parquet audit").getOrCreate()
sc = spark.sparkContext
raw, output = sys.argv[1:3]
keys = {"job": "id", "company": "id", "job_event": "id", "source_run": "id", "job_text": "job_id", "entry": "id"}
audit = {"application_id": sc.applicationId, "tables": {}, "joins": {}}
for table, key in keys.items():
    df = spark.read.parquet(f"{raw}/{table}")
    counts = df.agg(F.count("*").alias("rows"), F.countDistinct(key).alias("distinct_pk")).first()
    audit["tables"][table] = counts.asDict()

# 保留缺正文岗位，在历史全集与快照日可见集合上分别统计。
job = spark.read.parquet(f"{raw}/job")
text = spark.read.parquet(f"{raw}/job_text")
joined = job.join(text, job.id == text.job_id, "left")
body = F.concat(F.coalesce("description", F.lit("")), F.coalesce("requirements", F.lit("")))
has_text = body.rlike(r"(?U)[^\s\u001c-\u001f]")
visible = F.col("closed_at").isNull() & (F.col("apply_end").isNull() | (F.col("apply_end") >= "2026-11-20"))
for scope, selection in [("全历史", F.lit(True)), ("快照日可见", visible)]:
    before = job.where(selection).agg(F.count("*").alias("before_rows"), F.countDistinct("id").alias("before_ids")).first()
    after = joined.where(selection).agg(F.count("*").alias("joined_rows"), F.countDistinct("id").alias("joined_ids"),
        F.count_if(has_text).alias("with_text"), F.count_if(~has_text).alias("missing_text"),
        F.count_if(F.col("job_id").isNull()).alias("no_text_row"),
        F.count_if(F.col("job_id").isNotNull() & ~has_text).alias("blank_fields")).first()
    audit["joins"][scope] = before.asDict() | after.asDict()

def worker_environment(_):
    import duckdb
    import numpy
    import pandas
    import pyarrow
    yield (socket.gethostname(), sys.version.split()[0], pyarrow.__version__, duckdb.__version__, numpy.__version__, pandas.__version__)

audit["python_workers"] = sorted(set(sc.parallelize(range(32), 32).mapPartitions(worker_environment).collect()))
sc.parallelize([json.dumps(audit, ensure_ascii=False)], 1).saveAsTextFile(output)
spark.stop()

