"""从 History Server 取回实际执行的计数阶段及执行器任务指标。"""
import json
import sys
from pathlib import Path
from urllib.request import urlopen


def load(url):
    with urlopen(url,timeout=20) as f:return json.load(f)


for folder in (Path(sys.argv[1])/name for name in (sys.argv[2:] or ["1","2"])):
    meta=json.loads((folder/"timings.json").read_text(encoding="utf-8"))
    base="http://master:18080/api/v1/applications/"+meta["application"]
    stages={s["stageId"]:s for s in load(base+"/stages") if s["status"]=="COMPLETE"}
    fields="stageId name numCompleteTasks submissionTime completionTime shuffleWriteBytes shuffleWriteRecords shuffleReadBytes shuffleReadRecords".split()
    measured={}
    for job in load(base+"/jobs"):
        group=job.get("jobGroup","")
        if group.startswith("measure-"):
            # 缓存上游的历史阶段不计入本次 reduceByKey。
            actual=[stages[k] for k in job["stageIds"] if k in stages and stages[k].get("submissionTime","")>=job["submissionTime"]]
            measured[group]=[ {key:s[key] for key in fields} for s in actual ]
    executors=[{k:e[k] for k in ("id","hostPort","totalCores","completedTasks","failedTasks")} for e in load(base+"/allexecutors")]
    (folder/"history.json").write_text(json.dumps(dict(application=meta["application"],executors=executors,stages=measured),
        ensure_ascii=False,indent=2),encoding="utf-8")
