"""单机用集合逐岗穷举，与 Spark 计数和岗位清单对账。"""
import argparse
import json
from collections import Counter
from itertools import combinations
from pathlib import Path

import duckdb
from r4_score import SkillPool, count_partition, gain_ids, restore


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def examples():
    vocab = dict(candidates=["Python","SQL","Bash","R","Linux"], capabilities={}, aliases={})
    pool = SkillPool(vocab, dict(known=[]))
    cases = [
        ([["Python","Bash"],["Python","R"],["SQL"]], ("Python","SQL"), 1),
        ([["Python","SQL"]], ("Python","SQL"), 1),
        ([["Python"],["SQL"]], ("Python","SQL"), 1),
        ([["Python"],["SQL"],["Linux"]], ("Python","SQL"), 0)]
    for groups, plan, expected in cases:
        counts, _, _ = count_partition([pool.masks(groups)],pool,"signed")
        scores = restore(dict(enumerate(counts)),pool,"signed")
        assert scores[pool.plans.index(plan)] == expected
    # 各取一个分区，互补的 +1 和重复的 -1 合并后正好抵消。
    parts = [count_partition([pool.masks(g)],pool,"signed")[0] for g,_,_ in cases[1:3]]
    k = pool.plans.index(("Python","SQL"))
    summed = {i:a+b for i,(a,b) in enumerate(zip(*parts))}
    assert (parts[0][k],parts[1][k],summed[k],restore(summed,pool,"signed")[k]) == (-1,1,0,2)
    toy = SkillPool(dict(candidates=["SQL","Linux","Git"],aliases={},capabilities={}),dict(known=[]))
    groups = [[["SQL"]],[["Linux"]],[["SQL"],["Linux"]],[["Git"]],[["SQL"],["Git"]]]
    jobs = [(jid,toy.masks(g)) for jid,g in zip("甲乙丙丁戊",groups)]
    left = gain_ids(jobs,("SQL","Linux"),toy)
    right = gain_ids(jobs,("SQL","Git"),toy)
    assert left & right == {"甲"} and left-right == {"乙","丙"} and right-left == {"丁","戊"}
    greedy_jobs = [[["Linux"]]]*2 + [[["Python"],["SQL"]]]*3
    rows = list(enumerate(pool.masks(g) for g in greedy_jobs))
    assert len(gain_ids(rows,("Linux","SQL"),pool))==2 and len(gain_ids(rows,("Python","SQL"),pool))==3
    return dict(tied_plans=dict(shared=sorted(left & right), left=sorted(left-right),right=sorted(right-left)),
                greedy_demo=2,exact_demo=3,three_groups_two_skills=True,alternative=True,complement=True,zero_gain=True,
                signed_partitions=[-1,1],merged_correction=0,restored_gain=2)


def main(root):
    run = read(root/"2/run.json")
    single = read(root/"1/run.json")
    profile = run["profile"]
    vocab = read(Path(__file__).with_name("skills-v1.json"))
    known = set(profile["known"])
    aliases = {k.casefold():v for k,v in vocab["aliases"].items()}
    members = vocab["capabilities"]
    rows = duckdb.connect().read_parquet(str(root/"profile_jobs/*.parquet")).fetchall()
    by_id = {r[0]:r for r in rows}
    assert len(rows) == len(by_id)
    plans = [(s,) for s in run["skills"]] + list(combinations(run["skills"],2))
    scored = {}
    popularity = Counter()
    for jid, _, state, _, groups, _, _ in rows:
        if state != "可计分": continue
        conditions = []
        for g in groups:
            normalized = {aliases.get(s.casefold(),s) for s in g}
            choices = normalized.union(*(members.get(s,[]) for s in normalized))
            conditions.append(choices)
        popularity.update(set().union(*conditions)-known)
        if any(known.isdisjoint(g) for g in conditions):
            scored[jid] = conditions
    rec = read(root/"2/recommendations.json")
    saved = {frozenset(x["skills"]):set(x["ids"]) for x in rec["lists"]}
    scores = read(root/"2/count.json")["scores"]
    assert single["skills"] == run["skills"] and single["jobs"] == run["jobs"]
    assert scores == read(root/"1/count.json")["scores"]
    # 直接检查补学前后的条件集合，不读位掩码或校正值。
    truth = {}
    for p, actual in zip(plans,scores,strict=True):
        after = known.union(p)
        ids = {jid for jid,gs in scored.items() if all(after.intersection(g) for g in gs)}
        assert len(ids) == actual, (p,len(ids),actual)
        key = frozenset(p)
        if key in saved: assert ids == saved[key], p
        truth[key] = len(ids)
    for name,budget,req in (("single",1,None),("double",2,None),("required",2,profile["required"])):
        allowed = {p:v for p,v in truth.items() if len(p)<=budget and (not req or req in p)}
        best = max(allowed.values(),default=0)
        ties = {p for p,v in allowed.items() if v==best and v and not any(
            q<p and allowed[q]==best for q in (frozenset([s]) for s in p) if q in allowed)}
        panel = rec["panels"][name]
        assert panel["best"] == best and panel["tied"] == len(ties)
        assert {frozenset(p) for p,v,_ in panel["top"] if v==best} == ties
    skills = run["skills"]
    ranked = sorted(skills,key=lambda s:(-popularity[s],s))
    first = min(skills,key=lambda s:(-truth[frozenset([s])],s))
    greedy = min((s for s in skills if s!=first), key=lambda s:(-truth[frozenset([first,s])],s))
    baselines = []
    for label, p in (("热门单项",ranked[:1]),("热门双项",ranked[:2]),("贪心单项",[first]),("贪心双项",[first,greedy])):
        value = truth[frozenset(p)]
        best = rec["panels"]["single" if len(p)==1 else "double"]["best"]
        baselines.append(dict(method=label,skills=p,gain=value,gap=best-value))
    a,b = profile["compare"]
    both, left, right = [saved[frozenset(p)] for p in ((a,b),(a,),(b,))]
    joint = both-left-right
    example_id = "meituan:4697311648"
    example = by_id.get(example_id)
    if example and profile["known"] == ["Python","算法与数据结构"] and profile["compare"] == ["SQL","数据库基本原理"] and example[2] != "门槛不符":
        assert example_id in joint, "美团验收岗位应当仅在两项都学时新增"
        assert {"Spark","Hadoop","Flink"} <= set(example[5])
    checked = dict(scored_jobs=run["jobs"],already_covered=run["jobs"]-len(scored),all_plans=len(plans),
                   matched_lists=len(saved), examples=examples(), baselines=baselines,
                   comparison=dict(skills=[a,b],pair=len(both),left=len(left),right=len(right),
                                   more_than_first=sorted(both-left),requires_both=sorted(joint)),
                   meituan=dict(id=example_id,in_joint=example_id in joint,
                                groups=example[4],preferred=example[5],evidence=json.loads(example[6])) if example else None)
    (root/"audit.json").write_text(json.dumps(checked,indent=2,ensure_ascii=False),encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    main(parser.parse_args().run)

