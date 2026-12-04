"""用集合穷举补学前后的岗位差集，并在隔离的企业上评价三种选课方法。"""
import gzip
import json
import os
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
import duckdb

ROOT=Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get("JOB_ATLAS_R7_OUT", ROOT / "报告材料/第7轮"))


def read(name):
    return Path(name).read_text(encoding="utf-8")


def write(name, obj):
    (OUT/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def admission(row, user, max_availability=False):
    ranks={"大专":1,"本科":2,"硕士":3,"研究生":3,"博士":4}
    degree=row["degree_values"]
    if row["degree_status"]=="最低要求" and degree and ranks.get(degree[0],0)>ranks[user["degree"]]:
        return "excluded"
    unknown=not row["has_text"] or row["degree_status"] in ("冲突","未注明","优先")
    years={row["grad_year_source"]} if row["grad_year_source"] else set()
    for g in row["gate_terms"]:
        if g["relation"]=="优先": continue
        if g["kind"]=="届别":
            if g["lo"]:years.add(g["lo"])
        elif g["kind"]=="在读状态":
            if not user["fresh" if "应届" in g["word"] else "student"]:return "excluded"
        elif g["word"]!="经验不限":
            value=user.get({"年":"experience","月":"months","天/周":"days"}.get(g["unit"]))
            if value is None or g["lo"] is None:unknown=True
            elif value<g["lo"]:return "excluded"
            elif g["hi"] is not None and value>g["hi"] and (g["kind"]!="实习时长" or not max_availability):return "excluded"
    if years and user["year"] not in years:return "excluded"
    if unknown or row["hard_status"]=="待核实":return "pending"
    return "scored" if row["hard_groups"] else "unlisted"


def evaluate(q, jobs, vocab, max_availability=False):
    user=q["profile"]; known=set(user["known"]); required=q["required"]
    aliases={s.casefold():target for s,target in vocab["aliases"].items()}
    aliases.update({s.casefold():s for s in q["candidates"]})
    skills=[s for s in q["candidates"] if s not in known]
    plans=[(s,) for s in skills]+list(combinations(skills,2))
    allowed=[p for p in plans if len(p)<=q["budget"] and (not required or required in p)]
    patterns=defaultdict(list); states=Counter(); popularity=Counter(); scored=[]
    for r in jobs:
        if r["recruit_type"] not in q["types"] or (q["regions"] and set(q["regions"]).isdisjoint(r["places"] or [])): continue
        if q["directions"] and set(q["directions"]).isdisjoint(r["directions"]):continue
        state=admission(r,user,max_availability); states[state]+=1
        if state!="scored":continue
        normalized=[{aliases.get(s.strip().casefold(),s.strip()) for s in g} for g in r["hard_groups"]]
        groups=[frozenset(g).union(*(vocab["capabilities"].get(s,[]) for s in g)) for g in normalized]
        fold=r["fold"] if r["eligible"] and r["company_id"] is not None else None
        entry=(r["canonical_job_id"],r["company_id"],fold);scored.append(entry)
        if fold=="train":popularity.update(set.union(set(),*groups)-known)
        # 同一种缺口只做一次集合相交，计数按实际岗位条数加回。
        missing=tuple(sorted({tuple(sorted(g)) for g in groups if known.isdisjoint(g)}))
        if missing:patterns[missing].append(entry)
    tests={p:set(p) for p in plans}; truth=Counter(); train=Counter(); hits=defaultdict(list)
    for gs,entries in patterns.items():
        ntrain=sum(f=="train" for _,_,f in entries)
        for p,after in tests.items():
            if all(not after.isdisjoint(g) for g in gs):
                truth[p]+=len(entries);train[p]+=ntrain;hits[p].append(entries)
    lookup={frozenset(p):p for p in plans}
    best=max((truth[p] for p in allowed),default=0) if scored else None
    winners=[p for p in allowed if truth[p] and truth[p]==best and
             (len(p)==1 or all(truth[(s,)]!=best for s in p if not required or s==required))]
    selected={lookup[frozenset(p)] for p in q["plans"]}; selected.update(winners)
    selected.update((s,) for p in q["plans"] for s in p)
    lists={"|".join(sorted(p)):sorted(jid for group in hits[p] for jid,_,_ in group) for p in selected}
    rank=lambda p:(-train[p],len(p),sorted(p))
    exact=min(allowed,key=rank)
    ranked=sorted(skills,key=lambda s:(-popularity[s],s))
    hot=([required] if required else [])+[s for s in ranked if s!=required]
    popular=lookup[frozenset(hot[:q["budget"]])]
    first=required or min(skills,key=lambda s:rank((s,)))
    greedy=min((p for p in allowed if first in p),key=rank)
    exposure={f:sum(t==f for _,_,t in scored) for f in ("train","blind")}
    result={}
    for method,p in (("exact",exact),("popular",popular),("greedy",greedy)):
        firms=[firm for group in hits[p] for _,firm,f in group if f=="blind"]
        result[method]=dict(skills=p,train_gain=train[p],train_gap=train[exact]-train[p],test_gain=len(firms),
                            test_companies=len(set(firms)),per100=100*len(firms)/exposure["blind"] if exposure["blind"] else None)
    return (dict(id=q["id"],states=dict(states),base=sum(states.values()),best=best,tied=len(winners),
                 winners=[sorted(p) for p in winners],scores=[truth[p] for p in plans],lists=lists),
            dict(id=q["id"],scored=exposure,methods=result))


def main():
    cases=json.loads(read(OUT/"冻结条件.json"))
    data=ROOT/"data/published"/cases[0]["version"]
    meta=json.loads(read(data/"manifest.json"))
    db=duckdb.connect()
    for name in ("jobs","geo"):db.read_parquet(str(data/(name+".parquet"))).create_view(name)
    db.read_parquet(str(ROOT/"报告材料/第3轮/split.parquet")).create_view("folds")
    jobs=db.sql("""with places as (select canonical_job_id,
        list_distinct(list_concat(list(city_code),list(province_code))) places from geo group by canonical_job_id)
        select j.canonical_job_id,j.company_id,recruit_type,directions,places,has_text,degree_status,degree_values,
        grad_year_source,gate_terms,hard_groups,hard_status,fold,eligible from jobs j left join places using(canonical_job_id)
        left join folds f on f.canonical_job_id=j.canonical_job_id where is_visible and origin in ('原标签','规则补回','模型识别')""").to_arrow_table().to_pylist()
    truth=[]; holdout=[]
    for q in cases:
        a,b=evaluate(q,jobs,meta["vocab"],meta.get("max_availability",False));truth.append(a);holdout.append(b)
    with gzip.open(OUT/"单机穷举.json.gz","wt",encoding="utf-8") as f:json.dump(truth,f,ensure_ascii=False)
    write("留出企业推荐.json",holdout)
    print("独立穷举与留出企业",len(truth),"组")


if __name__=="__main__":main()
