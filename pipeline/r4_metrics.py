"""读取 Spark History Server 的实际阶段指标。"""
import argparse
import json
from pathlib import Path
from urllib.request import urlopen


def load(url):
    with urlopen(url, timeout=20) as result:
        return json.load(result)


def metrics(root):
    fields = ("stageId","numCompleteTasks","shuffleReadRecords","shuffleReadBytes","shuffleWriteRecords","shuffleWriteBytes")
    for n in (1,2):
        dest = root/str(n)
        app = json.loads((dest/"run.json").read_text(encoding="utf-8"))["app"]
        api = "http://master:18080/api/v1/applications/"+app
        jobs = load(api+"/jobs")
        stages = {s["stageId"]:s for s in load(api+"/stages") if s["status"]=="COMPLETE"}
        executors = load(api+"/allexecutors")
        groups = {}
        for job in jobs:
            name = job.get("jobGroup","")
            if name.startswith("count-") or name in ("lists","employers"):
                groups[name] = dict(job=job["jobId"], stages=[
                    {k:stages[i][k] for k in fields} for i in job["stageIds"] if i in stages])
        value = dict(app=app,groups=groups,executors=[{k:r[k] for k in
            ("id","hostPort","totalCores","completedTasks","failedTasks")} for r in executors])
        (dest/"history.json").write_text(json.dumps(value,indent=2),encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    metrics(parser.parse_args().run)

