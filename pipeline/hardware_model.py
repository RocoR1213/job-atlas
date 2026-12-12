"""使用招聘正文、岗位标题和部门信息训练分类器，给缺少分类的岗位打分。"""
import argparse

from pyspark.ml.functions import vector_to_array
from pyspark.sql import SparkSession

from extract_conditions import classifier, features


def run(args):
    spark = SparkSession.builder.appName("Job Atlas - 计算机岗位补识别").getOrCreate()
    jobs = spark.read.parquet(args.jobs)
    fields = ["canonical_job_id", "title", "department", "description", "requirements"]
    samples = spark.read.parquet(args.samples).select("canonical_job_id", "label")
    train = jobs.select(*fields).join(samples, "canonical_job_id")
    model = classifier().fit(features(train, with_job_context=True))
    model.write().save(args.output + "/direction_model")

    # 已由来源标签或规则确定的岗位保持原分类，只对剩余的有正文岗位补识别。
    candidates = jobs.where(
        "is_visible and has_text and origin in ('模型疑似', '未补入') and model_score is not null"
    ).select(*fields)
    predictions = model.transform(features(candidates, with_job_context=True))
    predictions.select(
        "canonical_job_id", vector_to_array("probability")[1].alias("score")
    ).write.parquet(args.output + "/candidate_scores")
    spark.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("jobs", "samples", "output"):
        parser.add_argument("--" + name, required=True)
    run(parser.parse_args())
