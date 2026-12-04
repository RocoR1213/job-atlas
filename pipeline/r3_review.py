"""读取正式产物，为报告汇总可见岗位并生成互相独立的人工标注包。"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import duckdb

EXAMPLES=["jd:5897","shixiseng-xiaohongshu:inn_psxpjvb13lcf","bytedance:7527656191280761106",
          "yunjiuye-diruiyiliao:868177","hotjob-crrc:6a9a8eddded00b8cb6903cb4",
          "beisen-transsion:b9224f2f-a189-4d10-942a-1f6b9b5295c4",
          "beisen-transsion:8cb55326-45ff-4377-b52d-33bce1e9e9a3",
          "beisen-tayho:67303878-cb87-4635-800a-185867c8c2e1"]
QUOTA={"原标签":30,"规则补回":30,"模型高分":25,"模型中间":25,"低分或无正文":30,"其他":20}
def dump(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
def lines(path,data):
    with path.open("w",encoding="utf-8") as f:
        for item in data:f.write(json.dumps(item,ensure_ascii=False)+"\n")
def prepare(clean,conditions,split,out):
    out.mkdir(parents=True,exist_ok=True)
    db=duckdb.connect(config={"threads":2,"memory_limit":"800MB"})
    db.read_parquet(str(clean/"canonical_job/*.parquet")).create_view("job")
    db.read_parquet(str(conditions/"*.parquet")).create_view("result")
    db.read_parquet(str(split)).create_view("splits")
    def rows(sql,args=None):
        q=db.execute(sql,args or []);cols=[c[0] for c in q.description]
        return [dict(zip(cols,r)) for r in q.fetchall()]
    counts=rows("""select count(*) n,count(distinct canonical_job_id) ids,count(*) filter(where is_visible) visible
        from result""")[0]
    assert counts["n"]==counts["ids"]==db.sql("select count(*) from job").fetchone()[0]
    assert db.sql("select count(*) from result anti join job using(canonical_job_id)").fetchone()[0]==0
    db.execute("""create view visible as select r.*,s.fold,s.template_id,s.eligible,(s.label is null) AS label_free,
        case when origin='原标签' then '原标签' when origin='规则补回' then '规则补回'
        when origin='模型疑似' then '模型高分' when origin='未补入' and model_score>=.2 then '模型中间'
        when origin='未补入' then '低分或无正文' else '其他' end stratum
        from result r join splits s using(canonical_job_id) where r.is_visible""")
    # 公开口径按规范岗位计数；原标签和明确补回构成默认计算机范围。
    tables={
        "方向构成":"select recruit_type,origin,count(*) jobs from visible group by all order by 1,2",
        "AI专题":"select recruit_type,ai_level,count(*) jobs,count(distinct company_id) companies from visible group by all order by 1,2",
        "硬组覆盖":"""select recruit_type,count(*) jobs,count(*) filter(where hard_status='已解析硬组') parsed,
            round(100.0*parsed/jobs,2) pct,count(*) filter(where hard_status='待核实') pending,
            count(*) filter(where hard_status='未识别硬组') no_identified_group from visible
            where origin in ('原标签','规则补回') group by 1 order by 1""",
        "全行业硬组覆盖":"""select recruit_type,hard_status,count(*) jobs from visible group by all order by 1,2""",
        "学历":"select recruit_type,degree_status,count(*) jobs from visible group by all order by 1,2",
    }
    for name,sql in tables.items():
        values=rows(sql)
        with (out/(name+".csv")).open("w",encoding="utf-8",newline="") as f:
            w=csv.DictWriter(f,fieldnames=values[0]);w.writeheader();w.writerows(values)
    examples=rows("""select j.title,j.description,j.requirements,j.department,r.* from result r join job j
        using(canonical_job_id) where canonical_job_id in(select unnest(?)) order by canonical_job_id""",[EXAMPLES])
    for r in examples:
        for e in r["evidence"]:
            assert r[e["field"]][e["start"]:e["end"]]==e["quote"]
        for k in ("requirements","description","department"):r.pop(k,None)
    lines(out/"开发例证.jsonl",examples)
    counts["example_spans_checked"]=sum(len(r["evidence"]) for r in examples)
    # 只有分组内独占的模板可以抽样。抽样概率以各层完整合格岗位池为分母。
    audit=rows("""select count(*) filter(where eligible) eligible,count(*) filter(where not eligible) excluded
        from splits""")[0]
    for key in ("company_id","template_id"):
        assert not rows(f"select {key} from splits where eligible group by 1 having count(distinct fold)>1 limit 1")
    audit.update(counts)
    samples=[]; frames=[]
    def choose(fold,group,stratum,sql,quota):
        frame=rows(f"""select canonical_job_id,company_id,template_id from visible where fold=? and eligible
            and ({sql}) order by md5('round3-v1/'||canonical_job_id),canonical_job_id""",[fold])
        picked=frame[:quota];n=len(frame)
        frames.append(dict(fold=fold,group=group,stratum=stratum,population=n,sampled=len(picked),
                           probability=len(picked)/n if n else None))
        for item in picked:samples.append(dict(item,fold=fold,group=group,stratum=stratum))
    for st,n in QUOTA.items():
        choose("blind","通用",st,f"stratum='{st}'",n)
        choose("dev","开发",st,f"stratum='{st}' and label_free",n//2)
    generic=[r['canonical_job_id'] for r in samples if r['fold']=='blind']
    db.execute("create temp table taken as select unnest(?) id",[generic])
    # 单独留出 AI 难例，排除已经入选的通用盲测记录。
    for k,n in [("明确要求",10),("优先或加分",10),("职责中使用",10),("其他提及",8),("待核实",12),("有正文未提及",10)]:
        choose("blind","AI专题",k,f"ai_level='{k}' and canonical_job_id not in (select id from taken)",n)
    # 产品介绍所在企业已进入开发侧时，从留出企业的否定措辞和无品牌例句补足。
    for name,condition in [("否定措辞","regexp_matches(e.quote,'不要求|无需|不主张')"),
                           ("无品牌措辞","ends_with(e.relation,'通用能力')")]:
        extra=[r["canonical_job_id"] for r in samples if r["group"]=="AI专题"]
        remaining=60-len(extra)
        if remaining<=0: break
        db.execute("create or replace temp table ai_taken as select unnest(?) id",[extra])
        choose("blind","AI专题",name,"canonical_job_id not in(select id from taken union all select id from ai_taken)"
               +" and exists(select 1 from unnest(evidence) q(e) where e.kind='AI' and "+condition+")",remaining)
    # 奇数配额取整后，以剩余合格开发岗补足 80 条。
    dev=[r['canonical_job_id'] for r in samples if r['fold']=='dev']
    if len(dev)<80:
        db.execute("create temp table dev_taken as select unnest(?) id",[dev])
        choose("dev","开发","补足","label_free and canonical_job_id not in(select id from dev_taken)",80-len(dev))
    selected=[r["canonical_job_id"] for r in samples]
    originals=rows("""select canonical_job_id,representative_id,company_name,title,department,description,requirements,
              degree_min,grad_year,recruit_type,url from job where canonical_job_id in(select unnest(?))""",[selected])
    by_id={r["canonical_job_id"]:r for r in originals}
    # 通用样本交叉标注 40 条，其余交替分派；盲测包仅含原文、源字段和空标签。
    def order(r):return hashlib.sha256(("overlap/"+r["canonical_job_id"]).encode()).digest()
    blind=sorted((r for r in samples if r["fold"]=="blind"),key=order)
    overlap={r["canonical_job_id"] for r in sorted((r for r in blind if r["group"]=="通用"),key=order)[:40]}
    packets={"A":[],"B":[]}
    for i,r in enumerate(blind):
        r["assessors"]="AB" if r["canonical_job_id"] in overlap else "AB"[i%2]
        for who in r["assessors"]:
            packets[who].append(dict(by_id[r["canonical_job_id"]],人工标签=None,依据原句=None))
    lines(out/"开发样本.jsonl",[by_id[r["canonical_job_id"]] for r in samples if r["fold"]=="dev"])
    for who,packet in packets.items():lines(out/f"待独立标注-{who}.jsonl",packet)
    lines(out/"抽样分派清单.jsonl",samples);dump(out/"抽样概率.json",frames)
    audit.update(development=len(dev) if len(dev)>=80 else sum(r["fold"]=="dev" for r in samples),
        general_blind=len(generic),ai_extra=len(blind)-len(generic),overlap=len(overlap))
    dump(out/"核验.json",audit)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("clean","conditions","split","out"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args();prepare(a.clean,a.conditions,a.split,a.out)

