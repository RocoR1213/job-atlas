"""通过真实 HTTP 核对图表、名单、Spark 批量结果与 SQLite 地区查询。"""
import argparse
import gzip
import json
import sqlite3
from pathlib import Path
from time import perf_counter
from urllib.request import Request,urlopen
from urllib.parse import quote
import duckdb

ROOT=Path(__file__).resolve().parents[1]


def dump(file,data):
    file.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")


def read(file):
    return json.loads(file.read_text(encoding="utf-8"))


def main(url,out):
    out.mkdir(parents=True,exist_ok=True)
    trace=[]
    def call(endpoint,q=None):
        payload=json.dumps(q,ensure_ascii=False).encode() if q is not None else None
        start=perf_counter()
        with urlopen(Request(url+"/api/"+endpoint,data=payload,headers={"Content-Type":"application/json"}),timeout=60) as f:
            result=json.load(f)
        trace.append(dict(endpoint=endpoint,request=q,ms=round((perf_counter()-start)*1000,2),response=result))
        return result
    opts=call("options")
    v=opts["version"]
    assert opts["date"]=="2026-11-20"
    def listing(q):
        q={**q,"size":200,"page":1}
        r=call("jobs",q); ids=[i["id"] for i in r["items"]]
        for page in range(2,(r["total"]+199)//200+1):
            ids.extend(i["id"] for i in call("jobs",{**q,"page":page})["items"])
        assert len(set(ids))==len(ids)==r["total"] and ids==sorted(ids)
        return set(ids)
    r4=ROOT/"报告材料/第4轮/2"
    fixed=read(r4/"run.json")["profile"]
    profile={k:fixed[k] for k in ("degree","year","fresh","student","experience","days","months","known")}
    q=dict(version=v,date=opts["date"],scope="cs",types=["campus"],profile=profile)
    trial=[["SQL","数据库基本原理"],["SQL","Hadoop"]]
    rec=call("recommendations",{**q,"plans":trial,"include_scores":True,"size":5})
    scores=read(r4/"count.json")["scores"]
    assert [s["gain"] for s in rec["scores"]]==scores
    expected=read(r4/"recommendations.json")
    assert rec["best"]==expected["panels"]["double"]["best"] and rec["scored"]==read(r4/"run.json")["jobs"]
    scores_by_skill={tuple(p["skills"]):p["gain"] for p in rec["scores"]}
    for item in expected["lists"]:
        ids=listing({**q,"mode":"gain","plans":[item["skills"]]})
        assert ids==set(item["ids"]),item["skills"]
    req=call("recommendations",{**q,"required":"SQL","size":1})
    assert req["best"]==expected["panels"]["required"]["best"]
    one=call("recommendations",{**q,"budget":1,"size":1})
    assert one["best"]==expected["panels"]["single"]["best"]
    groups={}
    for name,item in rec["comparison"].items():
        ids=listing(item["query"]); groups[name]=sorted(ids)
        assert len(ids)==item["count"]==call("market",item["query"])["total"]["jobs"]
    for i,key in enumerate(("left","right")):
        chosen=rec["selected"][i]
        assert set(groups["shared"])|set(groups[key])==listing(chosen["query"])
        assert chosen["gain"]==len(groups["shared"])+len(groups[key])
    assert set(groups["left"]).isdisjoint(groups["right"])
    trial0=rec["selected"][0]
    joint=listing(trial0["joint_query"])
    assert joint==set(read(r4.parent/"audit.json")["comparison"]["requires_both"])
    extra=listing(trial0["singles"][0]["extra_query"])
    assert extra==set(read(r4.parent/"audit.json")["comparison"]["more_than_first"])
    detail=call("jobs/"+quote("meituan:4697311648")+"?version="+v)
    for e in detail["job"]["evidence"]:
        assert e["quote"]==detail["job"][e["field"]][e["start"]:e["end"]]
    assert detail["sources"]
    # 同一范围下验证三种地图，区域榜、跨城总数和分页名单共用 ID。
    cities=["500000","510100"]
    area={**q,"regions":cities,"level":"city"}
    maps={}
    for name,more in (("需求",dict(mode="demand")),("匹配",dict(mode="match")),("新增",dict(mode="gain",plans=[["C++","Linux"]]))):
        m=call("market",{**area,**more}); unique=listing(m["query"])
        assert m["total"]["jobs"]==len(unique)
        by_city={}
        for region in m["regions"]:
            city_ids=listing(region["query"])
            assert len(city_ids)==region["jobs"]
            by_city[region["code"]]=city_ids
        assert set.union(set(),*by_city.values())==unique
        overlap=set.intersection(*by_city.values())
        maps[name]=dict(total=len(unique),cities={k:len(x) for k,x in by_city.items()},shared=len(overlap),shared_example=next(iter(sorted(overlap)),None))
    assert maps["需求"]["shared"]>0
    ai=call("ai",dict(version=v,scope="all",directions=["数据"],tool="Copilot",ai_level="明确要求"))
    for cell in ai["cells"]:
        assert len(listing(cell["query"]))==cell["jobs"]
    assert ai["evidence"] and all(e["tool"]=="Copilot" for e in ai["evidence"])
    ai_city=call("ai",dict(version=v,regions=["510100"],scope="all",ai_level="明确要求"))
    assert len(ai_city["cells"])==3 and sum(x["jobs"] for x in ai_city["cells"])==ai_city["total"]["jobs"]
    for cell in ai_city["cells"]: assert len(listing(cell["query"]))==cell["jobs"]
    # SQLite 与 DuckDB 读取相同的规范岗位和地区映射，索引准备在计时之外。
    local=ROOT/"data/published"/v
    db=duckdb.connect()
    db.read_parquet(str(local/"jobs.parquet")).create_view("jobs")
    db.read_parquet(str(local/"geo.parquet")).create_view("geo")
    sq=sqlite3.connect(":memory:")
    sq.executescript("create table jobs(canonical_job_id text primary key,is_visible int,origin text,recruit_type text);"
                     "create table geo(canonical_job_id text,city_code text);create index city_id on geo(city_code,canonical_job_id);")
    for name,cols in (("jobs","canonical_job_id,is_visible,origin,recruit_type"),("geo","canonical_job_id,city_code")):
        cur=db.execute("select "+cols+" from "+name)
        while block:=cur.fetchmany(10000):
            sq.executemany("insert into "+name+" values ("+",".join("?" for _ in cols.split(","))+")",block)
    sql="""select count(*) from jobs where is_visible and recruit_type=? and origin in ('原标签','规则补回')
           and canonical_job_id in (select canonical_job_id from geo where city_code in (?,?))"""
    times={}
    for label,conn in (("DuckDB",db),("SQLite",sq)):
        start=perf_counter(); n=conn.execute(sql,["campus",*cities]).fetchone()[0]
        times[label]=dict(jobs=n,sql_ms=round((perf_counter()-start)*1000,2))
        assert n==maps["需求"]["total"]
    sq.close();db.close()
    with gzip.open(out/"HTTP请求与响应.jsonl.gz","wt",encoding="utf-8") as file:
        for record in trace:file.write(json.dumps(record,ensure_ascii=False)+"\n")
    result=dict(version=v,requests=len(trace),scored=rec["scored"],compared_scores=len(scores_by_skill),compared_lists=len(expected["lists"]),
          best=rec["best"],required_sql=req["best"],single=one["best"],maps=maps,comparison=dict(plans=trial,
          gains=[s["gain"] for s in rec["selected"]],gap=trial0["gap"],groups=groups,joint=sorted(joint)),
          ai=ai["total"],ai_city=ai_city["total"],sql=times,sql_text=sql,first_rec_http_ms=trace[1]["ms"])
    dump(out/"验收结果.json",result)
    print(json.dumps({k:result[k] for k in ("version","scored","best","maps","compared_scores","compared_lists")},ensure_ascii=False))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url",default="http://127.0.0.1:8055")
    p.add_argument("--out",type=Path,default=ROOT/"报告材料/第5轮")
    a=p.parse_args()
    main(a.url,a.out)

