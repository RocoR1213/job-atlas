"""在相同企业划分上比较正文模型和加入岗位标题、部门的 Spark ML 分类器。"""
import argparse
import json
from pathlib import Path

from pyspark.ml import PipelineModel
from pyspark.ml.functions import vector_to_array
from pyspark.sql import SparkSession, Window, functions as F

from r3_rules import DIRECTIONS
from round3 import classifier, features

NEGATIVE = "财务审计 人力 教师 法务 市场 采购供应链 销售 门店运营 工艺/设备 机械/电气 生产 质量 行政 酒店运营 医药研发 临床医学".split()


def score(model, frame, context, name):
    return model.transform(features(frame, with_job_context=context)).select(
        "canonical_job_id", vector_to_array("probability")[1].alias(name))


def metrics(rows, column, cutoff):
    tp = sum(r[column] >= cutoff and r.label == 1 for r in rows)
    fp = sum(r[column] >= cutoff and r.label == 0 for r in rows)
    fn = sum(r[column] < cutoff and r.label == 1 for r in rows)
    return dict(threshold=cutoff, tp=tp, fp=fp, fn=fn, tn=len(rows)-tp-fp-fn,
                precision=tp/(tp+fp) if tp+fp else 0, recall=tp/(tp+fn) if tp+fn else 0)


def holdout(frame):
    # 每个正文模板取一岗，每家企业每类最多 30 岗；纯硬件另列为十方向之外的对照。
    sub = F.col("subcategory")
    frame = frame.where("fold='blind' and eligible and has_text and is_visible").withColumn("stratum",
        F.when(sub.isin(list(DIRECTIONS)), "计算机").when(sub.isin(NEGATIVE), "其他").when(sub=="芯片/硬件","芯片硬件"))
    frame = frame.where("stratum is not null").withColumn("label", (F.col("stratum")=="计算机").cast("int"))
    order = F.sha2("canonical_job_id", 256)
    for keys, cap in ((["template_id"], 1), (["stratum", "company_id"], 30), (["stratum"], 400)):
        frame = frame.withColumn("seq", F.row_number().over(Window.partitionBy(*keys).orderBy(order))).where(F.col("seq")<=cap)
    return frame.drop("seq")


def run(args):
    spark = SparkSession.builder.appName("Job Atlas - 岗位标题与部门分类对照").getOrCreate()
    src = spark.read.parquet(args.jobs)
    assigned = spark.read.parquet(args.split).drop("company_id")
    base = src.select("canonical_job_id","company_id","subcategory","title","department","description","requirements",
                      "has_text","is_visible").join(assigned,"canonical_job_id")
    train = base.where("fold='train' and label is not null")
    old = PipelineModel.load(args.model)
    new = classifier().fit(features(train, with_job_context=True))
    new.write().save(args.output+"/direction_model")
    dev = base.where("fold='dev' and label is not null").withColumn("stratum", F.lit("开发"))
    check = dev.unionByName(holdout(base)).cache()
    paired = (check.select("canonical_job_id","fold","stratum","label")
              .join(score(old,check,False,"old"),"canonical_job_id")
              .join(score(new,check,True,"new"),"canonical_job_id").collect())
    check.unpersist()
    dev_rows = [r for r in paired if r.fold=="dev"]
    dev_metrics = {k:[metrics(dev_rows,k,t) for t in (.7,.8,.9)] for k in ("old","new")}
    viable = [r for r in dev_metrics["new"] if r["precision"] >= .9]
    best = (max(viable,key=lambda r:(r["recall"],r["precision"])) if viable else
            max(dev_metrics["new"],key=lambda r:(r["precision"],r["recall"])))
    cutoff = best["threshold"]
    blind = [r for r in paired if r.fold=="blind" and r.stratum!="芯片硬件"]
    hardware = [r for r in paired if r.stratum=="芯片硬件"]
    # 新分数单独存放，岗位池的发布数据继续由已选定的版本提供。
    candidates = src.where("is_visible and has_text and origin in ('模型疑似','未补入') and model_score is not null")
    scored = (candidates.select("canonical_job_id","title","recruit_type","model_score")
              .join(score(new,candidates,True,"new_score"),"canonical_job_id")
              .withColumn("old_in",F.col("model_score")>=.7).withColumn("new_in",F.col("new_score")>=cutoff))
    scored.write.parquet(args.output+"/candidate_scores")
    by_type = spark.read.parquet(args.output+"/candidate_scores").groupBy("recruit_type","old_in","new_in").count()
    result = dict(application=spark.sparkContext.applicationId, training=[r.asDict() for r in train.groupBy("label").count().orderBy("label").collect()],
                  dev=dev_metrics, selected=cutoff, holdout={k:metrics(blind,k,t) for k,t in (("old",.7),("new",cutoff))},
                  holdout_at_070={k:metrics(blind,k,.7) for k in ("old","new")},
                  hardware={k:metrics(hardware,k,t) for k,t in (("old",.7),("new",cutoff))},
                  transitions=[r.asDict() for r in by_type.orderBy("recruit_type","old_in","new_in").collect()])
    args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
    spark.stop()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("jobs","split","model","output"):
        p.add_argument("--"+name, required=True)
    p.add_argument("--report", required=True, type=Path)
    run(p.parse_args())
