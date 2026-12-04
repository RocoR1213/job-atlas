"""重放冻结条件，逐项核对单机穷举、单双执行器与线上接口的岗位 ID。"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
from urllib.request import Request,urlopen
from round7_reference import OUT,read,write


def zipped(path):
    with gzip.open(path,"rt",encoding="utf-8") as f:return json.load(f)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--url",default="http://127.0.0.1:28055")
    args=p.parse_args()
    def call(endpoint,query):
        req=Request(args.url+"/api/"+endpoint,data=json.dumps(query).encode(),headers={"Content-Type":"application/json"})
        with urlopen(req,timeout=90) as r:return json.load(r)
    def listing(query):
        ids=[];page=1
        while True:
            r=call("jobs",{**query,"size":200,"page":page})
            ids.extend(item["id"] for item in r["items"])
            if len(ids)>=r["total"]:break
            page+=1
        assert len(ids)==len(set(ids))==r["total"]
        return sorted(ids)
    cases=json.loads(read(OUT/"冻结条件.json"))
    reference=zipped(OUT/"单机穷举.json.gz")
    one,two=[zipped(OUT/f"YARN/{n}/scores-ids.json.gz") for n in (1,2)]
    assert one==two
    result=[]
    for q0,ref,distributed in zip(cases,reference,one,strict=True):
        q=q0.copy();cid=q.pop("id")
        assert cid==ref["id"]==distributed["id"]
        assert ref["scores"]==distributed["scores"] and ref["lists"]==distributed["lists"],cid
        rec=call("recommendations",{**q,"include_scores":True,"size":200})
        assert [s["gain"] for s in rec["scores"]]==ref["scores"],cid
        assert (rec["scored"],rec["base"],rec["best"],rec["tied"])==(ref["states"].get("scored",0),ref["base"],ref["best"],ref["tied"]),cid
        assert {tuple(sorted(s["skills"])) for s in rec["suggestions"] if s["gain"]==rec["best"]}=={tuple(p) for p in ref["winners"]},cid
        lists={}
        for key,expected in ref["lists"].items():
            lists[key]=listing({**q,"required":None,"mode":"gain","plans":[key.split("|")]})
            assert lists[key]==expected,(cid,key)
        def ids(plan):return set(lists["|".join(sorted(plan))])
        lhs,rhs=map(ids,q["plans"])
        for k,expected in (("left",lhs-rhs),("right",rhs-lhs),("shared",lhs&rhs)):
            item=rec["comparison"][k];seen=listing(item["query"])
            assert set(seen)==expected and item["count"]==len(expected),(cid,k)
            mapped=call("market",item["query"])
            assert mapped["total"]["jobs"]==len(expected),(cid,k,"map")
        for choice in rec["selected"]:
            skills=choice["skills"]; full=ids(skills)
            assert choice["gap"]==(ref["best"]-len(full) if ref["best"] is not None else None)
            if len(skills)==2:
                for s in choice["singles"]:
                    expected=full-ids([s["skill"]])
                    assert s["extra"]==len(expected) and set(listing(s["extra_query"]))==expected
                joint=full-ids(skills[:1])-ids(skills[1:])
                assert choice["joint"]==len(joint) and set(listing(choice["joint_query"]))==joint
        result.append(dict(id=cid,base=rec["base"],scored=rec["scored"],states=ref["states"],best=rec["best"],tied=rec["tied"],
            winners=ref["winners"],plans_scored=len(ref["scores"]),lists_checked=len(lists),comparison={k:v["count"] for k,v in rec["comparison"].items()},
            http_list_sha256={k:hashlib.sha256("\n".join(v).encode()).hexdigest() for k,v in lists.items()}))
        print(cid,"通过",flush=True)
    write("三方对账.json",result)


if __name__=="__main__":main()
