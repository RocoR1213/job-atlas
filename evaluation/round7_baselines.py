"""复用冻结条件的独立穷举得分，量化同一岗位范围内的选课收益差距。"""
import gzip
import json
from collections import Counter
from itertools import combinations
import duckdb
from round7_reference import ROOT,OUT,read,write,admission


def main():
    qs=json.loads(read(OUT/"冻结条件.json"))
    with gzip.open(OUT/"单机穷举.json.gz","rt",encoding="utf-8") as f:reference=json.load(f)
    data=ROOT/"data/published"/qs[0]["version"]
    meta=json.loads(read(data/"manifest.json"))
    vocab=meta["vocab"]
    aliases={s.casefold():s for s in vocab["candidates"]}
    aliases.update({k.casefold():v for k,v in vocab["aliases"].items()})
    db=duckdb.connect()
    for name in ("jobs","geo"):db.read_parquet(str(data/(name+".parquet"))).create_view(name)
    jobs=db.sql("""with places as (select canonical_job_id,list_distinct(list_concat(list(city_code),list(province_code))) places
        from geo group by canonical_job_id) select recruit_type,directions,places,has_text,degree_status,degree_values,
        grad_year_source,gate_terms,hard_groups,hard_status from jobs left join places using(canonical_job_id)
        where is_visible and origin in ('原标签','规则补回','模型识别')""").to_arrow_table().to_pylist()
    results=[]
    for q,ref in zip(qs,reference):
        profile=q["profile"];known=set(profile["known"]);eligible=0;freq=Counter()
        for j in jobs:
            if j["recruit_type"] not in q["types"] or (q["regions"] and set(q["regions"]).isdisjoint(j["places"] or [])):continue
            if q["directions"] and set(q["directions"]).isdisjoint(j["directions"]):continue
            if admission(j,profile,meta.get("max_availability",False))!="scored":continue
            eligible+=1
            terms={aliases.get(s.strip().casefold(),s.strip()) for g in j["hard_groups"] for s in g}
            choices=terms.union(*(vocab["capabilities"].get(s,[]) for s in terms))
            freq.update(choices-known)
        assert eligible==ref["states"].get("scored",0)
        skills=[s for s in q["candidates"] if s not in known]
        gain=dict(zip([(s,) for s in skills]+list(combinations(skills,2)),ref["scores"],strict=True))
        allowed=[p for p in gain if len(p)<=q["budget"] and (not q["required"] or q["required"] in p)]
        rank=lambda p:(-gain[p],len(p),sorted(p))
        exact=min(allowed,key=rank)
        first=q["required"] or min(skills,key=lambda s:rank((s,)))
        greedy=min((p for p in allowed if first in p),key=rank)
        pop=sorted(skills,key=lambda s:(s!=q["required"] if q["required"] else False,-freq[s],s))[:q["budget"]]
        popular=next(p for p in gain if set(p)==set(pop))
        assert gain[exact]==(ref["best"] or 0)
        results.append(dict(id=q["id"],base=ref["base"],scored=eligible,budget=q["budget"],required=q["required"],
            methods={name:dict(skills=p,gain=gain[p],gap=gain[exact]-gain[p])
                     for name,p in (("exact",exact),("popular",popular),("greedy",greedy))}))
    write("同范围方案比较.json",results)


if __name__=="__main__":main()
