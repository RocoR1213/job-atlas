"""在 Spark 上计算固定求职条件的补足方案与技能关联。"""
import argparse
import json
import resource
import socket
import time
from collections import Counter
from functools import partial
from operator import add
from pathlib import Path

from pyspark import SparkFiles
from pyspark.ml.fpm import FPGrowth
from pyspark.sql import SparkSession, functions as F, Row
from r3_rules import analyze, compile_ai
from round3 import gates
from r4_score import SkillPool, count_partition, gate_status, shortlist, restore


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def prepare(rows, profile):
    ai = compile_ai(SparkFiles.get("ai_terms.json"))
    for row in rows:
        data = row.asDict(recursive=True)
        # 只对出现新增基础能力词的正文重解析，沿用第 3 轮字段和坐标。
        if row.requirements:
            result = analyze(data, ai, extended=True)
            data.update(degree_status=result[2], degree_values=result[3], hard_groups=result[5],
                        preferred_skills=result[6], hard_status=result[7], evidence=result[9])
            keys = ("kind", "relation", "unit", "lower", "upper", "evidence_index")
            data["gates"] = [dict(zip(keys, g)) for g in gates(result[9])]
        data["gates"] = [Row(**g) for g in data["gates"]]
        state = gate_status(Row(**data), profile)
        ev = [dict(e) for e in data["evidence"] if e["kind"] in ("技能", "AI")]
        yield (row.canonical_job_id, row.company_id, state, data["hard_status"], data["hard_groups"],
               data["preferred_skills"], json.dumps(ev, ensure_ascii=False))


def partition_score(idx, rows, pool, method, stats):
    counts, checks, updates = count_partition((m for _, _, m in rows), pool, method)
    emitted = sum(v != 0 for v in counts)
    stats.add([(idx, socket.gethostname(), checks, updates, emitted,
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)])
    return ((i, v) for i, v in enumerate(counts) if v)


class TaskStats:
    @staticmethod
    def zero(value): return []
    @staticmethod
    def addInPlace(first, second):
        first.extend(second)
        return first


def count_methods(sc, data, pool, methods, partitions, out):
    result = {}
    for method in methods:
        sc.setJobGroup("count-"+method, "count-"+method)
        stats = sc.accumulator([], TaskStats())
        start = time.perf_counter()
        counts = data.mapPartitionsWithIndex(partial(partition_score, pool=pool, method=method, stats=stats))
        totals = counts.reduceByKey(add, numPartitions=partitions).collectAsMap()
        scores = restore(totals, pool, method)
        elapsed = time.perf_counter()-start
        if result and scores != result["scores"]:
            raise ValueError("不同实现的方案得分不一致")
        result["scores"] = scores
        result[method] = dict(seconds=elapsed, tasks=sorted(stats.value),
                              checks=sum(r[2] for r in stats.value), updates=sum(r[3] for r in stats.value),
                              emitted=sum(r[4] for r in stats.value), peak_kib=max(r[5] for r in stats.value))
    dump(out/"count.json", result)
    return result["scores"]


def company_counts(rows, masks):
    # 一个企业可有多个岗位，每个方案用一位记录该企业是否已命中。
    counts = Counter()
    current = None
    seen = 0
    for company, groups in rows:
        if company != current:
            seen = 0
            current = company
        for i, mask in enumerate(masks):
            bit = 1 << i
            if not seen & bit and all(mask & g for g in groups):
                counts[i] += 1
                seen |= bit
    return counts.items()


def detail(sc, data, pool, scores, profile, out):
    by_budget = {name: shortlist(pool, scores, b, req) for name, b, req in
                 (("single", 1, None), ("double", 2, None), ("required", 2, profile["required"]))}
    boundary = sorted({p for candidates in by_budget.values() for p, _ in candidates})
    bitmask = lambda p: sum(pool.bits[s] for s in p)
    sc.setJobGroup("employers", "Boundary employer counts")
    missing = data.filter(lambda r: bool(r[2]) and 0 not in r[2])
    by_company = missing.filter(lambda r: r[1] is not None).map(lambda r: (r[1], r[2]))
    employers = by_company.repartitionAndSortWithinPartitions(profile["partitions"]).mapPartitions(
        partial(company_counts, masks=[bitmask(p) for p in boundary])).reduceByKey(add).collectAsMap()
    counts = {p: employers.get(i, 0) for i,p in enumerate(boundary)}
    panels = {}
    selected = {tuple(profile["compare"])}
    for name, candidates in by_budget.items():
        ranking = sorted(candidates, key=lambda x: (-x[1], len(x[0]), -counts[x[0]], sorted(x[0])))
        best = ranking[0][1] if ranking else 0
        top = [(p, v, counts[p]) for i,(p,v) in enumerate(ranking) if i < 5 or v == best]
        panels[name] = dict(best=best, tied=sum(v == best for _,v in candidates), top=top)
        selected.update(p for p,_,_ in top)
    selected.update((s,) for p in list(selected) for s in p)
    plans = sorted(selected, key=lambda p: (len(p),p))
    masks = [(p, bitmask(p)) for p in plans]
    sc.setJobGroup("lists", "Selected job lists")
    hits = missing.flatMap(lambda r: [(p, r[0]) for p, m in masks if all(g & m for g in r[2])]).collect()
    lists = {p: [] for p in plans}
    for p,jid in hits: lists[p].append(jid)
    dump(out/"recommendations.json", dict(panels=panels, lists=[dict(skills=p, ids=sorted(v)) for p,v in lists.items()]))


def association(spark, frame, out, target):
    sc = spark.sparkContext
    sc.setJobGroup("fp-growth", "FP-Growth independent required skills")
    tx = frame.where("hard_status='已解析硬组'").select("company_id",
        F.expr("array_distinct(transform(filter(groups, g -> size(g)=1), g -> g[0]))").alias("items")
    ).where("size(items)>0").cache()
    n = tx.count()
    if n < 30:
        dump(out/"rules.json", dict(transactions=n, rules=[]))
        return
    model = FPGrowth(minSupport=(30-0.001)/n, minConfidence=0, numPartitions=8).fit(tx)
    pairs = model.associationRules.where("size(antecedent)=1 and size(consequent)=1").selectExpr(
        "antecedent[0] as first", "consequent[0] as second", "confidence", "lift", "support")
    freq = tx.select("company_id","items",F.explode("items").alias("first")).select(
        "*",F.explode("items").alias("second")).where("first != second").groupBy("first","second").agg(
        F.count("*").alias("jobs"), F.countDistinct("company_id").alias("companies"))
    table = pairs.join(freq, ["first","second"]).where("jobs>=30 and companies>=3").withColumn("transactions",F.lit(n))
    table.write.mode("overwrite").parquet(target+"/rules")
    rows = spark.read.parquet(target+"/rules").orderBy(F.desc("jobs"),"first","second").collect()
    dump(out/"rules.json", dict(transactions=n,rules=[r.asDict() for r in rows]))
    tx.unpersist()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--profile", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--single", action="store_true")
    p.add_argument("--target", required=True)
    args = p.parse_args()
    profile = json.loads(Path(args.profile).read_text(encoding="utf-8"))
    vocab = json.loads(Path("skills-v1.json").read_text(encoding="utf-8"))
    pool = SkillPool(vocab, profile)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    spark = SparkSession.builder.appName("Job Atlas Round 4 - "+("one" if args.single else "two")).getOrCreate()
    sc = spark.sparkContext
    sc.setLogLevel("WARN")
    part = profile["partitions"]
    snap = profile["snapshot"]
    prepared = args.target+"/profile_jobs"
    if not args.single:
        sc.setJobGroup("prepare", "Profile and evidence")
        base = spark.read.parquet(f"/job-atlas/conditions/{snap}/round3-v1/job_conditions").where(
            "is_visible and origin in ('原标签','规则补回')").where(F.col("recruit_type")==profile["recruit_type"])
        clean = f"/job-atlas/clean/{snap}/round2-v1/"
        if profile.get("direction"):
            base = base.where(F.array_contains("directions", profile["direction"]))
        if profile.get("city_code"):
            location = spark.read.parquet(clean+"job_location").where(F.col("city_code")==profile["city_code"])
            source = spark.read.parquet(clean+"job_source").where("is_visible")
            source = source.select("canonical_job_id", F.col("id").alias("source_record_id"))
            loc = location.join(source, ["canonical_job_id","source_record_id"], "left_semi")
            base = base.join(loc, "canonical_job_id", "left_semi")
        revised = spark.read.parquet(clean+"canonical_job").where(
            F.col("requirements").rlike("数据库基本原理|算法[与和]?数据结构")).select(
            "canonical_job_id","title","description","requirements","department","degree_min")
        combined = base.join(revised,"canonical_job_id","left")
        schema = "id string, company_id long, state string, hard_status string, groups array<array<string>>, preferred array<string>, evidence string"
        spark.createDataFrame(combined.rdd.mapPartitions(partial(prepare, profile=profile)), schema).write.parquet(prepared)
    frame = spark.read.parquet(prepared)
    sc.setJobGroup("warm", "Materialize common input")
    # 固定分区及分区内顺序，使单双 executor 使用相同的输入。
    jobs = frame.where("state='可计分'").select("id","company_id","groups").repartition(part,"id").sortWithinPartitions("id")
    data = jobs.rdd.map(lambda r: (r.id,r.company_id,pool.masks(r.groups))).cache()
    n = data.count()
    dump(out/"run.json", dict(app=sc.applicationId, profile=profile, skills=pool.skills, jobs=n,
         scope={r.state:r["count"] for r in frame.groupBy("state").count().collect()}, spark=spark.version,
         input=prepared, config=dict(sc.getConf().getAll())))
    scores = count_methods(sc,data,pool,["signed"] if args.single else ["enumerate","direct","signed"],part,out)
    if not args.single:
        detail(sc,data,pool,scores,profile,out)
        association(spark,frame,out,args.target)
    spark.stop()


if __name__ == "__main__":
    main()

