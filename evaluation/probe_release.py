"""构造缺表的临时版本，观察管理节点 API 在切换失败后的响应。"""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request,urlopen

from pipeline.publish_round5 import activate, read, dump


def probe(root,url):
    def query():
        body=json.dumps(dict(regions=["500000","510100"],types=["campus"],scope="cs",size=1)).encode()
        with urlopen(Request(url+"/api/jobs",body,{"Content-Type":"application/json"})) as r:
            data=json.load(r)
        return dict(version=data["version"],total=data["total"],first=data["items"][0]["id"])
    before=query()
    current=(root/"CURRENT").read_text(encoding="utf-8").strip()
    with TemporaryDirectory(prefix=".probe-",dir=root) as tmp:
        path=Path(tmp)
        meta=read(root/current/"manifest.json")
        meta["version"]=path.name
        dump(path/"manifest.json",meta)
        os.link(root/current/"jobs.parquet",path/"jobs.parquet")
        try: activate(root,path.name)
        except Exception as e: failure=str(e)
        else: raise AssertionError("不完整版本被激活")
        after=query()
        assert before==after and (root/"CURRENT").read_text(encoding="utf-8").strip()==current
    return dict(attempted=meta["version"],omitted="sources.parquet",error=failure,before=before,after=after)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--published",type=Path,default=Path("data/published"))
    p.add_argument("--url",default="http://127.0.0.1:8055")
    a=p.parse_args()
    print(json.dumps(probe(a.published,a.url),ensure_ascii=False,indent=2))

