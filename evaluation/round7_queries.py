"""在独立的本地 API 进程内回放 HTTP，并比较同口径 SQLite 与 DuckDB 查询。"""
import argparse
import hashlib
import json
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import Request,urlopen
import duckdb
import uvicorn
from round7_reference import ROOT,OUT,read,write

sys.path.insert(0,str(ROOT))
from api.main import app
from api.personal import _profile_cache
from api.store import catalog,skill_associations


def millis(fn):
    start=time.perf_counter(); value=fn()
    return value,(time.perf_counter()-start)*1000


def sql_trials(data, folder):
    conn=duckdb.connect(str(folder/"views.db"),config={"threads":2})
    sq=sqlite3.connect(folder/"indexed.db")
    sq.executescript("""create table jobs(canonical_job_id text primary key,is_visible integer,origin text,recruit_type text,
                title text,company_id integer);create table geo(canonical_job_id text,province_code text,city_code text);""")
    for name,cols in (("jobs","canonical_job_id,is_visible,origin,recruit_type,title,company_id"),("geo","canonical_job_id,province_code,city_code")):
        source=str(data/(name+".parquet")).replace("'","''")
        conn.execute(f"create view {name} as select {cols} from read_parquet('{source}')")
        cur=conn.execute("from "+name); slots=",".join("?" for _ in cols.split(","))
        while batch:=cur.fetchmany(8192):sq.executemany(f"insert into {name} values ({slots})",batch)
    sq.executescript("""create index city_ids on geo(city_code,canonical_job_id);
               create index province_ids on geo(province_code,canonical_job_id);
               create index job_geo on geo(canonical_job_id,province_code);
               create index job_scope on jobs(is_visible,origin,recruit_type,canonical_job_id); analyze;""")
    sq.commit();sq.close();conn.close()
    queries={
        "全国省级分布":"select province_code,count(distinct j.canonical_job_id) from geo g join jobs j on j.canonical_job_id=g.canonical_job_id where is_visible=1 and province_code is not null group by province_code order by province_code",
        "成渝计算机校招":"select count(*) from jobs where is_visible=1 and origin in ('原标签','规则补回','模型识别') and recruit_type='campus' and canonical_job_id in (select canonical_job_id from geo where city_code in ('510100','500000'))",
        "岗位基本信息":"select canonical_job_id,title,company_id,recruit_type from jobs where canonical_job_id='meituan:4697311648'",
        "招聘类型汇总":"select recruit_type,count(*) from jobs where is_visible=1 group by recruit_type order by recruit_type"}
    trials=[]; expected={}
    for repeat in range(10):
        engines=["DuckDB","SQLite"] if repeat%2==0 else ["SQLite","DuckDB"]
        for name,sql in queries.items():
            for engine in engines:
                c=duckdb.connect(str(folder/"views.db"),config={"threads":2}) if engine=="DuckDB" else sqlite3.connect(folder/"indexed.db")
                for turn in range(5):
                    val,ms=millis(lambda:c.execute(sql).fetchall())
                    assert val==expected.setdefault(name,val)
                    trials.append(dict(engine=engine,query=name,repeat=repeat+1,cache="warm" if turn else "cold",ms=ms))
                c.close()
    return dict(queries=queries,results=expected,trials=trials)


def http_trials():
    # 独立端口只用于本次回放；每组首个请求重新打开发布目录的 DuckDB 连接。
    sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level="warning",access_log=False))
    thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
    while not server.started:time.sleep(.02)
    case=json.loads(read(OUT/"冻结条件.json"))[0];case.pop("id")
    targets={"全国需求地图":("market",{"scope":"all","version":case["version"]}),
             "成渝计算机校招":("market",{"scope":"cs","regions":["510100","500000"],"types":["campus"],"version":case["version"]}),
             "岗位详情":("jobs/meituan:4697311648?version="+case["version"],None),"双技能推荐":("recommendations",case)}
    rows=[];hashes={}
    try:
        for repeat in range(10):
            for name,(route,body) in targets.items():
                # 独立测试进程中同时清空画像缓存，使首笔包含建表和岗位筛选。
                catalog.cache_clear();skill_associations.cache_clear();_profile_cache.clear()
                req=Request(f"http://127.0.0.1:{port}/api/"+route,data=json.dumps(body).encode() if body else None,headers={"Content-Type":"application/json"})
                for turn in range(5):
                    def fetch():
                        with urlopen(req,timeout=60) as f:return f.read()
                    payload,ms=millis(fetch)
                    parsed=json.loads(payload)
                    if route=="market": value=parsed["total"]["jobs"]
                    elif route=="recommendations":value=parsed["best"]
                    else:value=parsed["job"]["canonical_job_id"]
                    assert value==hashes.setdefault(name,value)
                    rows.append(dict(query=name,repeat=repeat+1,cache="warm" if turn else "cold",ms=ms,bytes=len(payload)))
    finally:
        server.should_exit=True;thread.join()
    return dict(requests=targets,results=hashes,trials=rows)


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("mode",choices=["sql","http"]);args=parser.parse_args()
    if args.mode=="sql":
        data=ROOT/"data/published"/json.loads(read(OUT/"冻结条件.json"))[0]["version"]
        with tempfile.TemporaryDirectory() as tmp:write("SQL时延.json",sql_trials(data,Path(tmp)))
    else:write("HTTP时延.json",http_trials())
