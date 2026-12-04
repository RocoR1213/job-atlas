"""在训练企业挖掘技能对，在隔离企业的岗位中遮去一项技能。"""
import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from pyspark.ml.fpm import FPGrowth
from pyspark.sql import SparkSession, functions as F


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data",required=True);p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    spark=SparkSession.builder.appName("Job Atlas R7 - held-out skills").getOrCreate()
    jobs=spark.read.parquet(args.data+"/jobs.parquet").where(
        "is_visible and origin in ('原标签','规则补回','模型识别') and recruit_type in ('campus','social','intern') and hard_status='已解析硬组' and company_id is not null")
    folds=spark.read.parquet("/job-atlas/rules/round3-v1/split.parquet").where("eligible and fold in ('train','blind')").select("canonical_job_id","fold")
    tx=jobs.join(folds,"canonical_job_id").select("canonical_job_id","company_id","fold",
        F.coalesce(F.get(F.sort_array("directions"),0),F.lit("其他或未定")).alias("direction"),
        F.expr("array_sort(array_distinct(transform(filter(hard_groups,g->size(g)=1),g->g[0])))").alias("items")).where("size(items)>0").cache()
    train=tx.where("fold='train'")
    n=train.count()
    model=FPGrowth(minSupport=(30-.001)/n,minConfidence=0,numPartitions=8).fit(train)
    pairs=model.freqItemsets.where("size(items)=2 and freq>=30").select(F.sort_array("items").alias("pair"))
    supported=(train.crossJoin(F.broadcast(pairs)).where("size(array_except(pair,items))=0").groupBy("pair")
               .agg(F.count("*").alias("jobs"),F.countDistinct("company_id").alias("firms")).where("firms>=3").collect())
    singles={r.items[0]:r.freq for r in model.freqItemsets.where("size(items)=1").collect()}
    rules=defaultdict(list)
    for r in supported:
        a,b=r.pair
        for x,y in ((a,b),(b,a)):
            rules[x].append((y,r.jobs/singles[x],r.jobs*n/(singles[x]*singles[y]),r.jobs))
    counts=defaultdict(Counter)
    for r in train.select("direction",F.explode("items").alias("skill")).groupBy("direction","skill").count().collect():
        counts[r.direction][r.skill]=r["count"]
    trials=[]; stats={name:Counter() for name in ("fp","popular")}
    for r in tx.where("fold='blind' and size(items)>=2").orderBy("canonical_job_id").toLocalIterator():
        mask=int.from_bytes(hashlib.sha256(r.canonical_job_id.encode()).digest()[:8],"big")%len(r.items)
        hidden=r.items[mask]; visible=set(r.items)-{hidden}
        scores={}
        for skill in visible:
            for target,confidence,lift,jobs in rules[skill]:
                if target not in visible:scores[target]=max(scores.get(target,(0,0,0)),(confidence,lift,jobs))
        fp=sorted(scores,key=lambda s:(-scores[s][0],-scores[s][1],-scores[s][2],s))[:3]
        popular=sorted((s for s in counts[r.direction] if s not in visible),key=lambda s:(-counts[r.direction][s],s))[:3]
        for name,pred in (("fp",fp),("popular",popular)):
            stats[name]["hit"]+=hidden in pred;stats[name]["returned"]+=bool(pred)
        trials.append(dict(id=r.canonical_job_id,firm=r.company_id,direction=r.direction,visible=sorted(visible),hidden=hidden,fp=fp,popular=popular))
    support={r.fold:dict(jobs=r.jobs,companies=r.companies) for r in tx.groupBy("fold").agg(
        F.count("*").alias("jobs"),F.countDistinct("company_id").alias("companies")).collect()}
    result=dict(application=spark.sparkContext.applicationId,transactions=support,min_jobs=30,min_companies=3,
                pairs=len(supported),tested=len(trials),test_companies=len({r["firm"] for r in trials}),
                methods={k:dict(**v,hit_at_3=v["hit"]/len(trials),coverage=v["returned"]/len(trials)) for k,v in stats.items()})
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/"summary.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    with gzip.open(args.out/"predictions.json.gz","wt",encoding="utf-8") as f:json.dump(trials,f,ensure_ascii=False)
    spark.stop()


if __name__=="__main__":main()
