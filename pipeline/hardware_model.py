"""加入芯片／硬件负例后，在冻结的开发和留出企业上比较两个 Spark ML 模型。"""
import argparse
import json
from pathlib import Path

from pyspark.ml import PipelineModel
from pyspark.sql import SparkSession, functions as F

from compare_direction import metrics, score
from round3 import classifier, features


def assessment(rows, column, threshold):
    groups = {p:metrics([r for r in rows if r.panel==p],column,threshold) for p in ("常规","硬件","嵌入式")}
    normal, chip, embedded = (groups[k] for k in ("常规","硬件","嵌入式"))
    f1 = 2*normal["tp"]/(2*normal["tp"]+normal["fp"]+normal["fn"])
    rejected = chip["tn"]/(chip["tn"]+chip["fp"])
    return dict(threshold=threshold, groups=groups, precision=normal["precision"], recall=normal["recall"],
                f1=f1, hardware_specificity=rejected, embedded_recall=embedded["recall"],
                macro=(f1+rejected+embedded["recall"])/3)


def run(args):
    spark = SparkSession.builder.appName("Job Atlas - 芯片硬件负例与岗位池").getOrCreate()
    source = spark.read.parquet(args.jobs)
    assigned = spark.read.parquet(args.samples)
    fields = ["canonical_job_id","title","department","description","requirements"]
    train = source.select(*fields).join(assigned.where("fold='train'").select("canonical_job_id","label"),"canonical_job_id")
    baseline = PipelineModel.load(args.baseline+"/direction_model")
    model = classifier().fit(features(train,with_job_context=True))
    model.write().save(args.output+"/direction_model")
    # 嵌入式专项与常规组可以有共同岗位，先去重打分，再回到相应的评价分母。
    panels = assigned.where("fold!='train'")
    inputs = source.select(*fields).join(panels.select("canonical_job_id").distinct(),"canonical_job_id")
    scores = score(baseline,inputs,True,"prior").join(score(model,inputs,True,"trained"),"canonical_job_id")
    panels.join(scores,"canonical_job_id").write.parquet(args.output+"/evaluation")
    paired = spark.read.parquet(args.output+"/evaluation").collect()
    dev = [r for r in paired if r.fold=="dev"]
    prior = assessment(dev,"prior",.7)
    grid = [assessment(dev,"trained",i/1000) for i in range(300,801,25)]
    valid = [r for r in grid if r["f1"]>=prior["f1"]-.01 and r["embedded_recall"]>=prior["embedded_recall"]-.02]
    chosen = max(valid or grid,key=lambda r:(r["macro"],r["precision"],r["threshold"]))
    blind = [r for r in paired if r.fold=="blind"]
    old, new = assessment(blind,"prior",.7), assessment(blind,"trained",chosen["threshold"])
    checks = dict(chip=new["hardware_specificity"]>old["hardware_specificity"], macro=new["macro"]>old["macro"],
                  precision=new["precision"]>=old["precision"]-.03, recall=new["recall"]>=old["recall"]-.03,
                  embedded=new["embedded_recall"]>=old["embedded_recall"]-.03)
    promote = all(checks.values())
    transitions = []
    if promote:
        # 只对两版共同的可见缺分类候选打一次新分数，旧分数从上次实验直接读回。
        previous = spark.read.parquet(args.baseline+"/candidate_scores").select(
            "canonical_job_id","recruit_type",F.col("new_score").alias("prior_score"),F.col("new_in").alias("prior_in"))
        candidates = source.select(*fields).join(previous.select("canonical_job_id"),"canonical_job_id")
        result = previous.join(score(model,candidates,True,"score"),"canonical_job_id").withColumn("accepted",F.col("score")>=chosen["threshold"])
        result.write.parquet(args.output+"/candidate_scores")
        counts = spark.read.parquet(args.output+"/candidate_scores").groupBy("recruit_type","prior_in","accepted").count()
        transitions = [r.asDict() for r in counts.orderBy("recruit_type","prior_in","accepted").collect()]
    out = dict(application=spark.sparkContext.applicationId,baseline=args.baseline,samples="samples.parquet",
               development=dict(baseline=prior,selected=chosen,grid=grid),holdout=dict(baseline=old,trained=new),
               checks=checks,promote=promote,transitions=transitions)
    args.report.write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    spark.stop()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("jobs","samples","baseline","output"):
        p.add_argument("--"+key,required=True)
    p.add_argument("--report",type=Path,required=True)
    run(p.parse_args())
