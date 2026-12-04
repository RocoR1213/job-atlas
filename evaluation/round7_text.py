"""复用现有正文规则测试缓存，并从已隔离的企业抽取 AI 人工复核材料。"""
import argparse
import hashlib
import json
import re
import sys
import time
from collections import Counter
import duckdb
from round7_reference import OUT,ROOT,read,write
sys.path.insert(0,str(ROOT/"pipeline"))
from r3_rules import analyze,compile_ai


def cache_benchmark():
    db=duckdb.connect()
    root=ROOT/"data/clean/e238eba66ce6187eac5c/round2-v1"
    for name in ("canonical_job","job_direction"):db.read_parquet(str(root/name/"*.parquet")).create_view(name)
    # 固定 3,000 条真实可见岗位，完整输入相同才复用抽取结果。
    rows=db.sql("""with sample as (select * from canonical_job where is_visible and has_text order by md5(canonical_job_id) limit 3000),
      dirs as (select canonical_job_id,list(distinct subcategory order by subcategory) filter(where subcategory is not null) dirs
      from job_direction group by canonical_job_id)
      select s.canonical_job_id,title,department,description,requirements,degree_min,has_text,dirs source_directions
      from sample s left join dirs using(canonical_job_id) order by s.canonical_job_id""").to_arrow_table().to_pylist()
    ai=compile_ai(ROOT/"pipeline/ai_terms.json")
    fields="title department description requirements degree_min has_text".split()
    def run(cached):
        memo={};values=[];calls=0
        start=time.perf_counter()
        for row in rows:
            key=tuple(row[k] for k in fields)+(tuple(row["source_directions"] or []),)
            if cached and key in memo: value=memo[key]
            else:
                value=analyze(row,ai,extended=True);calls+=1
                if cached:memo[key]=value
            values.append(value)
        elapsed=time.perf_counter()-start
        digest=hashlib.sha256(json.dumps(values,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        return dict(calls=calls,seconds=elapsed,output_sha256=digest)
    # 交换顺序以平衡文件已加载和解释器预热的影响。
    raw=[dict(cached=m,**run(m)) for m in (False,True,True,False)]
    assert len({r["output_sha256"] for r in raw})==1
    write("正文缓存.json",dict(rows=len(rows),body_templates=len({(r["description"],r["requirements"]) for r in rows}),
        input_ids_sha256=hashlib.sha256("\n".join(r["canonical_job_id"] for r in rows).encode()).hexdigest(),measurements=raw))


def hard_samples():
    data=ROOT/"data/published"/json.loads(read(OUT/"冻结条件.json"))[0]["version"]
    planned=[json.loads(s) for s in read(ROOT/"报告材料/第3轮/report/抽样分派清单.jsonl").splitlines()]
    excluded={r["template_id"] for r in planned}
    db=duckdb.connect()
    db.read_parquet(str(data/"jobs.parquet")).create_view("jobs")
    db.read_parquet(str(ROOT/"报告材料/第3轮/split.parquet")).create_view("folds")
    corpus=db.sql("""select j.canonical_job_id,j.company_id,template_id,title,description,requirements from jobs j
       join folds f using(canonical_job_id) where fold='blind' and eligible and is_visible and has_text
       qualify row_number() over(partition by template_id order by md5(j.canonical_job_id))=1 order by md5(j.canonical_job_id)""").fetchall()
    tool,rules=compile_ai(ROOT/"pipeline/ai_terms.json")
    brands=re.compile("|".join(r["pattern"] for r in rules if r["kind"]=="工具名"),re.I)
    generic="|".join(r["pattern"] for r in rules if r["kind"]=="无品牌表述")
    patterns=[("否定",r"无需|不要求|不需要|禁止|不必|不得"),("任选",r"任选|任一|或者|或"),
              ("产品介绍",r"产品|用户|推出|上线|我们的|平台支持"),("无品牌",generic)]
    bins={s:[] for s,_ in patterns};bins["其他命中语境"]=[]
    for jid,firm,template,title,desc,req in corpus:
        if template in excluded: continue
        sentences=[s for s in re.split(r"[。；;\n]",(desc or "")+"\n"+(req or "")) if tool.search(s)]
        if not sentences: continue
        label=next((s for s,pattern in patterns if any(re.search(pattern,x,re.I) and (s!="无品牌" or not brands.search(x)) for x in sentences)),"其他命中语境")
        bins[label].append(dict(canonical_job_id=jid,company_id=firm,template_id=template,title=title,
            description=desc,requirements=req,人工标签="",依据原句=""))
    selected=[(s,r) for s,_ in patterns for r in bins[s][:15]]
    remaining=[(s,r) for s,values in bins.items() for r in (values if s=="其他命中语境" else values[15:])]
    selected+=remaining[:60-len(selected)]
    write("AI难例抽样清单.json",dict(available={s:len(rows) for s,rows in bins.items()},
        chosen=[dict(id=r["canonical_job_id"],stratum=s) for s,r in selected]))
    with (OUT/"AI难例待标注.jsonl").open("w",encoding="utf-8") as f:
        for _,r in sorted(selected,key=lambda x:x[1]["canonical_job_id"]):f.write(json.dumps(r,ensure_ascii=False)+"\n")


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["cache","samples"]);mode=p.parse_args().mode
    if mode=="cache":cache_benchmark()
    else:hard_samples()
