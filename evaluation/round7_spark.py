"""在固定的 30 组求职条件上运行分区计分，记录计数阶段和入选岗位。"""
import argparse
import gzip
import hashlib
import json
import resource
import socket
import time
from collections import defaultdict
from functools import partial
from operator import add
from pathlib import Path
from types import SimpleNamespace

from pyspark.sql import SparkSession, functions as F
from r4_score import SkillPool, count_partition, gate_status, restore, shortlist


def pools_for(cases, vocab):
    return [SkillPool({**vocab, "candidates": q["candidates"]}, q["profile"]) for q in cases]


def prepare(rows, cases, vocab, max_availability=False):
    pools = pools_for(cases, vocab)
    for r in rows:
        terms = r.gate_terms
        gates = [SimpleNamespace(kind=g.kind, relation=g.relation, unit=g.unit, lower=g.lo,
                                 upper=g.hi, evidence_index=i) for i,g in enumerate(terms)]
        job = SimpleNamespace(has_text=r.has_text, degree_status=r.degree_status, degree_values=r.degree_values,
                              grad_year_source=r.grad_year_source, gates=gates, evidence=[{"values":[g.word]} for g in terms],
                              hard_status=r.hard_status, hard_groups=r.hard_groups)
        # 同一岗位在每组画像中使用相同的抽样桶，三个规模逐层包含。
        bucket = int.from_bytes(hashlib.sha256(r.canonical_job_id.encode()).digest()[:4], "big") % 100
        for i,q in enumerate(cases):
            if r.recruit_type not in q["types"] or (q["regions"] and set(q["regions"]).isdisjoint(r.places or [])):
                continue
            if q["directions"] and set(q["directions"]).isdisjoint(r.directions):
                continue
            if gate_status(job, q["profile"], max_availability=max_availability) == "可计分":
                yield i,r.canonical_job_id,pools[i].masks(r.hard_groups),bucket


class Metrics:
    def zero(self, value): return []
    def addInPlace(self, a, b):
        a.extend(b)
        return a


def score_partition(part, records, pools, stats, method):
    grouped = defaultdict(list)
    for i,_,groups,_ in records: grouped[i].append(groups)
    checks = updates = emitted = 0
    for i, masks in grouped.items():
        values, c, u = count_partition(masks, pools[i], method)
        checks += c
        updates += u
        for k,value in enumerate(values):
            if value:
                emitted += 1
                yield (i,k),value
    stats.add([(part,socket.gethostname(),checks,updates,emitted,resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)])


def selected_ids(records, selected):
    for i,jid,groups,_ in records:
        if groups:
            for key, mask in selected[i]:
                if all(mask & g for g in groups): yield i,key,jid


def measure(sc, sample, pools, method, key):
    sc.setJobGroup(key,key)
    stats=sc.accumulator([],Metrics())
    start=time.perf_counter()
    mapped=sample.mapPartitionsWithIndex(partial(score_partition,pools=pools,stats=stats,method=method))
    totals=mapped.reduceByKey(add,12).collect()
    by_case=defaultdict(dict)
    for (i,k),v in totals: by_case[i][k]=v
    scores=[restore(by_case[i],pool,method) for i,pool in enumerate(pools)]
    seconds=time.perf_counter()-start
    digest=hashlib.sha256(json.dumps(scores,separators=(",",":")).encode()).hexdigest()
    return scores,dict(group=key,method=method,seconds=seconds,scores_sha256=digest,tasks=stats.value)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--data",required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--executors",type=int,required=True)
    parser.add_argument("--ablation",action="store_true")
    parser.add_argument("--compare-grouped",action="store_true",help="在三类全国画像上比较逐岗与相同缺口合并计数")
    parser.add_argument("--final",action="store_true",help="用缺口合并法测扩展性，并在消融实验中纳入该方法")
    args=parser.parse_args()
    out=args.output
    out.mkdir(parents=True,exist_ok=True)
    cases=json.loads(Path("cases.json").read_text(encoding="utf-8"))
    if args.compare_grouped:
        cases=[q for q in cases if q["id"] in ("Q01","Q11","Q21")]
    vocab=json.loads(Path("skills-v1.json").read_text(encoding="utf-8"))
    pools=pools_for(cases,vocab)
    spark=SparkSession.builder.appName(f"Job Atlas R7 - {args.executors} executor").getOrCreate()
    sc=spark.sparkContext
    src=spark.read.parquet(args.data+"/jobs.parquet").where("is_visible and origin in ('原标签','规则补回','模型识别')")
    places=spark.read.parquet(args.data+"/geo.parquet").groupBy("canonical_job_id").agg(
        F.array_union(F.collect_set("city_code"),F.collect_set("province_code")).alias("places"))
    fields="canonical_job_id recruit_type directions has_text degree_status degree_values grad_year_source gate_terms hard_status hard_groups".split()
    data=src.select(*fields).join(places,"canonical_job_id","left").repartition(12,"canonical_job_id").sortWithinPartitions("canonical_job_id")
    meta=json.loads("\n".join(sc.textFile(args.data+"/manifest.json").collect()))
    records=data.rdd.mapPartitions(partial(prepare,cases=cases,vocab=vocab,max_availability=meta.get("max_availability",False))).cache()
    total=records.count()
    metrics=[]
    if args.ablation:
        # 轮换顺序，各方法在每个次序位置各执行一次。
        methods=["enumerate","direct","signed"]
        if args.final: methods.append("grouped")
        for r in range(len(methods)):
            for method in methods[r:]+methods[:r]:
                _, row=measure(sc,records,pools,method,f"measure-{method}-{r+1}")
                metrics.append(dict(**row,repeat=r+1,profile_job_rows=total))
        assert len({r["scores_sha256"] for r in metrics})==1
        (out/"timings.json").write_text(json.dumps(dict(application=sc.applicationId,input=args.data,spark=spark.version,executors=args.executors,partitions=12,
            cases_sha256=hashlib.sha256(Path("cases.json").read_bytes()).hexdigest(),runs=metrics),
            ensure_ascii=False,indent=2),encoding="utf-8")
        spark.stop()
        return
    if args.compare_grouped:
        # 交换顺序，两个计数器共用缓存、分区与岗位；下方同样回查入选岗位 ID。
        for i,method in enumerate(("signed","grouped","grouped","signed")):
            scores,row=measure(sc,records,pools,method,f"pair-{i+1}-{method}")
            metrics.append(dict(**row,profile_job_rows=total))
        assert len({r["scores_sha256"] for r in metrics})==1
    else:
        for pct in (25,50,100):
            sample=records.filter(lambda x:x[3]<pct).cache()
            n=sample.count()
            for repeat in range(1,4):
                key=f"measure-{pct}-{repeat}"
                scores, row = measure(sc,sample,pools,"grouped" if args.final else "signed",key)
                metrics.append(dict(**row,percent=pct,repeat=repeat,profile_job_rows=n))
            sample.unpersist()
    sc.setJobGroup("lists","岗位 ID 对账")
    selected=[]
    for q,pool,values in zip(cases,pools,scores):
        ranked=shortlist(pool,values,q["budget"],q["required"],limit=len(values))
        plans={tuple(sorted(p)) for p,v in ranked if v==ranked[0][1]}
        plans.update(tuple(sorted(p)) for p in q["plans"])
        plans.update((s,) for p in q["plans"] for s in p)
        selected.append([("|".join(p),sum(pool.bits[s] for s in p)) for p in sorted(plans)])
    all_ids=defaultdict(list)
    for i,key,jid in records.mapPartitions(partial(selected_ids,selected=selected)).collect():
        all_ids[i,key].append(jid)
    summary=[dict(id=q["id"],scores=values,lists={key:sorted(all_ids[i,key]) for key,_ in selected[i]})
             for i,(q,values) in enumerate(zip(cases,scores))]
    with gzip.open(out/"scores-ids.json.gz","wt",encoding="utf-8") as f: json.dump(summary,f,ensure_ascii=False)
    (out/"timings.json").write_text(json.dumps(dict(application=sc.applicationId,executors=args.executors,
        spark=spark.version,input=args.data,cases_sha256=hashlib.sha256(Path("cases.json").read_bytes()).hexdigest(),
        partitions=12,runs=metrics),ensure_ascii=False,indent=2),encoding="utf-8")
    spark.stop()


if __name__=="__main__":
    main()
