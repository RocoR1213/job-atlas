"""在 YARN 上训练方向分类器并发布逐岗条件、原句和 AI 证据。"""
import argparse
import json
import re
from pyspark import SparkFiles
from pyspark.ml import Pipeline
from pyspark.ml.feature import HashingTF, IDF
from pyspark.ml.classification import LogisticRegression
from pyspark.ml.functions import vector_to_array
from pyspark.sql import SparkSession, functions as F
from r3_rules import analyze, compile_ai, gates

EVIDENCE="array<struct<kind:string,relation:string,values:array<string>,field:string,start:int,end:int,quote:string>>"
GATES="array<struct<kind:string,relation:string,unit:string,lower:int,upper:int,evidence_index:int>>"
def features(frame, with_job_context=False):
    text=F.lower(F.regexp_replace(F.concat_ws(" ",F.substring("description",1,180),
                                  F.substring("requirements",1,180)),r"\s+",""))
    frame=frame.withColumn("feature_text",text)
    expr="""flatten(transform(array(2,3), n -> transform(sequence(1,greatest(1,length(feature_text)-n+1)),
                      i -> substring(feature_text,i,n))))"""
    frame = frame.withColumn("grams", F.expr(expr))
    if with_job_context:
        # 各字段单独切词并加字段前缀，使“软件开发”出现在标题和部门时可学到不同权重。
        for field in ("title", "department"):
            value = F.lower(F.regexp_replace(F.coalesce(F.col(field), F.lit("")), r"\s+", ""))
            frame = frame.withColumn("field_text", value)
            tokens = F.expr(f"""flatten(transform(array(2,3), n -> transform(
                filter(sequence(1,greatest(1,length(field_text)-n+1)), i -> i+n-1<=length(field_text)),
                i -> concat('{field}:',substring(field_text,i,n)))))""")
            frame = frame.withColumn("grams", F.concat("grams", tokens))
        frame = frame.drop("field_text")
    return frame


def classifier():
    return Pipeline(stages=[HashingTF(inputCol="grams",outputCol="tf",numFeatures=8192),
                            IDF(inputCol="tf",outputCol="features",minDocFreq=2),
                            LogisticRegression(maxIter=25,regParam=.08)])

def partition(rows):
    ai=compile_ai(SparkFiles.get("ai_terms.json"))
    for row in rows:
        r=row.asDict();res=list(analyze(r,ai))
        if res[0]=="未补入" and r["score"] is not None and r["score"]>=r["threshold"]: res[0]="模型疑似"
        yield (r["canonical_job_id"],r["representative_id"],r["company_id"],r["recruit_type"],r["is_visible"],
               r["has_text"],r["degree_min"],r["grad_year"],r["score"],*res,gates(res[-1]))

def main():
    p=argparse.ArgumentParser()
    for k in ("input","split","output"):p.add_argument("--"+k,required=True)
    a=p.parse_args()
    spark=SparkSession.builder.appName("Job Atlas - Round 3 conditions").getOrCreate()
    jobs=spark.read.parquet(a.input+"/canonical_job")
    dirs=spark.read.parquet(a.input+"/job_direction").groupBy("canonical_job_id").agg(
        F.collect_set("subcategory").alias("source_directions"))
    base=jobs.join(dirs,"canonical_job_id","left").join(spark.read.parquet(a.split).drop("company_id"),"canonical_job_id")
    weak=features(base.where("label is not null")).cache()
    train=weak.where("fold='train'")
    model=classifier().fit(train);model.write().save(a.output+"/direction_model")
    pred=lambda f:model.transform(f).withColumn("score",vector_to_array("probability")[1])
    dev=pred(weak.where("fold='dev'")).select("score","label").collect()
    metrics=[]
    for t in (.7,.8,.9):
        tp=sum(r.score>=t and r.label==1 for r in dev); fp=sum(r.score>=t and r.label==0 for r in dev)
        metrics.append(dict(threshold=t,precision=tp/max(1,tp+fp),recall=tp/max(1,sum(r.label==1 for r in dev))))
    good=[m for m in metrics if m["precision"]>=.90]
    threshold=max(good or metrics,key=lambda m:(m["recall"],m["precision"]) if good else (m["precision"],m["recall"]))["threshold"]
    counts={r.fold+str(r.label):r["count"] for r in weak.groupBy("fold","label").count().collect()}
    spark.sparkContext.parallelize([json.dumps(dict(weak_label_metrics=metrics,threshold=threshold,counts=counts))],1).saveAsTextFile(a.output+"/model_fit")
    weak.unpersist()
    missing=base.where("source_directions is null and has_text")
    pred(features(missing)).select("canonical_job_id","score").write.parquet(a.output+"/direction_scores")
    data=base.join(spark.read.parquet(a.output+"/direction_scores"),"canonical_job_id","left").withColumn("threshold",F.lit(threshold))
    schema="""canonical_job_id string,representative_id string,company_id long,recruit_type string,is_visible boolean,
        has_text boolean,degree_source string,grad_year_source long,model_score double,origin string,directions array<string>,
        degree_status string,degree_values array<string>,degree_preferred array<string>,hard_groups array<array<string>>,
        preferred_skills array<string>,hard_status string,ai_level string,evidence """+EVIDENCE+", gates "+GATES
    spark.createDataFrame(data.repartition(32).rdd.mapPartitions(partition),schema).write.option("compression","zstd").parquet(a.output+"/job_conditions")
    spark.stop()

if __name__=="__main__":
    main()

