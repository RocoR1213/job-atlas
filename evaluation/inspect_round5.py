"""在终端用实际 HTTP 请求查看地图、同分方案及发布切换结果。"""
import argparse
import json
from pathlib import Path
from urllib.request import Request,urlopen

ROOT=Path(__file__).resolve().parents[1]


def show(url,view):
    def query(route,payload=None):
        req=Request(url+"/api/"+route,json.dumps(payload).encode() if payload is not None else None,
                    {"Content-Type":"application/json"})
        with urlopen(req) as r:return json.load(r)
    opts=query("options")
    profile=dict(degree="本科",year=2027,fresh=True,student=True,experience=0,known=["Python","算法与数据结构"])
    base=dict(version=opts["version"],scope="cs",types=["campus"],profile=profile)
    print("FastAPI",url,"  快照",opts["date"],"  版本",opts["version"])
    if view=="maps":
        print("成都、重庆 | 计算机校招 | 2027 届本科 | 已会 Python、算法与数据结构")
        for label,kw in (("招聘需求",{}),("个人匹配",{"mode":"match"}),("补 C++ 和 Linux",dict(mode="gain",plans=[["C++","Linux"]]))):
            result=query("market",dict(**base,regions=["510100","500000"],level="city",**kw))
            jobs=query("jobs",dict(result["query"],size=1))
            by_city="，".join(r["name"]+" "+str(r["jobs"]) for r in result["regions"])
            print(f"\n{label}  {by_city}")
            print(f"  POST /api/market  跨城去重 {result['total']['jobs']}    POST /api/jobs  明细总数 {jobs['total']}")
    elif view=="plans":
        trial=[["SQL","数据库基本原理"],["SQL","Hadoop"]]
        result=query("recommendations",dict(**base,plans=trial,size=5))
        print("POST /api/recommendations   全国计算机校招   两项预算   最高新增",result["best"])
        for item in result["selected"]:
            print("  "+" + ".join(item["skills"]),f"  新增 {item['gain']} 岗，距最高值差 {item['gap']} 岗")
        for key,label in (("shared","共有"),("left","仅左侧"),("right","仅右侧")):
            r=query("jobs",dict(result["comparison"][key]["query"],size=2))
            print(f"\n{label}    POST /api/jobs    总数 {r['total']}")
            for row in r["items"]:print("  "+row["id"])
    else:
        probe=json.loads((ROOT/"报告材料/第5轮/发布切换验证.json").read_text(encoding="utf-8"))
        print("管理节点的激活记录")
        print("  尝试发布",probe["attempted"])
        print("  缺少的表",probe["omitted"])
        print("  DuckDB",probe["error"])
        for key,tag in (("before","切换前"),("after","失败后")):
            r=probe[key]
            print(tag,r["version"]," 岗位",r["total"]," 首条",r["first"])
        live=query("jobs",dict(scope="cs",types=["campus"],regions=["510100","500000"],size=1))
        print("当前 HTTP 实查",live["version"]," 岗位",live["total"]," 首条",live["items"][0]["id"])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("view",choices=("maps","plans","release"))
    p.add_argument("--url",default="http://127.0.0.1:8055")
    a=p.parse_args()
    show(a.url,a.view)

