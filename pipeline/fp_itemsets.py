"""从发布快照的计算机社招、校招、实习岗位挖掘频繁技能组合。"""
import argparse
import json
from pathlib import Path

from pyspark.ml.fpm import FPGrowth
from pyspark.sql import SparkSession, functions as F


def mine(spark, source):
    types = ["social", "campus", "intern"]
    min_jobs, min_companies = 30, 3
    # 发布表每行对应一个规范岗位，独立必需技能在同一岗位只计一次。
    jobs = (spark.read.parquet(source)
            .where("is_visible and origin in ('原标签','规则补回','模型识别')")
            .where(F.col("recruit_type").isin(types))
            .select("company_id", "recruit_type", "hard_status", F.expr(
                "array_distinct(transform(filter(hard_groups, g -> size(g)=1), g -> g[0]))"
            ).alias("items")))
    included = "hard_status='已解析硬组' and size(items)>0"
    by_type = {r.recruit_type: dict(visible=r.visible, included=r.included)
               for r in jobs.groupBy("recruit_type").agg(F.count("*").alias("visible"),
                   F.count_if(F.expr(included)).alias("included")).collect()}
    n = sum(r["included"] for r in by_type.values())
    groups, rules = [], []
    if n >= min_jobs:
        tx = jobs.where(included).select("company_id", "items").cache()
        model = FPGrowth(minSupport=(min_jobs - 0.001) / n, minConfidence=0, numPartitions=8).fit(tx)
        freq = model.freqItemsets.select(F.sort_array("items").alias("skills"), F.col("freq").alias("jobs"))
        candidates = freq.where((F.size("skills") >= 2) & (F.col("jobs") >= min_jobs))
        # 企业数按完整组合统计，两项与多项组合都回到同一批事务。
        groups = [r.asDict() for r in tx.crossJoin(F.broadcast(candidates))
                  .where("size(array_except(skills,items))=0").groupBy("skills", "jobs")
                  .agg(F.countDistinct("company_id").alias("companies"))
                  .where(F.col("companies") >= min_companies).orderBy(F.desc("jobs"), "skills").collect()]
        # 两个方向的置信度分别以各自前件的岗位数为分母。
        singles = {r.skills[0]: r.jobs for r in freq.where(F.size("skills") == 1).collect()}
        for group in groups:
            if len(group["skills"]) == 2:
                a, b = group["skills"]
                for first, second in ((a, b), (b, a)):
                    count = group["jobs"]
                    rules.append(dict(first=first, second=second, jobs=count, companies=group["companies"],
                                      base_jobs=singles[first], confidence=count / singles[first],
                                      lift=count * n / (singles[first] * singles[second]),
                                      support=count / n, transactions=n))
        tx.unpersist()
    return dict(scope="全国计算机相关岗位", types=types, by_type=by_type, transactions=n,
                min_jobs=min_jobs, min_companies=min_companies, groups=groups, rules=rules)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", required=True)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--version", required=True)
    args = p.parse_args()
    spark = SparkSession.builder.appName("Job Atlas - FP-Growth skill groups").getOrCreate()
    result = dict(version=args.version, source=args.input, application=spark.sparkContext.applicationId,
                  **mine(spark, args.input))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    spark.stop()
