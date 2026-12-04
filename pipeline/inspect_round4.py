"""在终端查看第 4 轮真实计数、源岗位原句和 Spark 阶段指标。"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]/"报告材料"/"第4轮"


def read(rel):
    return json.loads((ROOT/rel).read_text(encoding="utf-8"))


def results():
    audit = read("audit.json")
    r = read("2/recommendations.json")
    print("2026-11-20 快照 | 全国校招 | 本科 · 2027 届 · 已会 Python、算法与数据结构")
    for key,title in (("single","补一项"),("double","最多补两项"),("required","指定先学 SQL")):
        plan, gain, firms = r["panels"][key]["top"][0]
        print(f"{title:　<12}{' + '.join(plan):20}{gain:3} 个新增岗位  {firms:3} 家企业")
        hits = next(x["ids"] for x in r["lists"] if set(x["skills"])==set(plan))
        print("    岗位 ID 样例  "+"，".join(hits[:2]))
    print(f"独立单机穷举通过  {audit['all_plans']} 个方案得分，{audit['matched_lists']} 份完整新增名单")
    print()
    row = audit["meituan"]
    print("成都美团 · AI 数据开发工程师", row["id"])
    for e in row["evidence"]:
        if e["relation"] == "必需" or "Hadoop" in e["values"]:
            print(f"  {e['relation']}  {e['field']}[{e['start']}:{e['end']}]  {e['quote']}")
    print("SQL 和数据库基本原理均需补学：", "是" if row["in_joint"] else "否")
    print("两项缺一不可的岗位 ID  "+"，".join(audit["comparison"]["requires_both"]))


def cluster():
    print("Spark on YARN | 12 个计数分区 | 校正法 count-signed")
    for n in (1,2):
        run = read(f"{n}/history.json")
        count = read(f"{n}/count.json")["signed"]
        print(f"\n{n} executor   {run['app']}   {count['seconds']:.3f} 秒")
        for ex in run["executors"]:
            if ex["id"]!="driver":
                print(f"  {ex['hostPort']:24} 已完成 {ex['completedTasks']} 个应用任务")
        for stage in run["groups"]["count-signed"]["stages"]:
            print(f"  Stage {stage['stageId']:2}  Shuffle 读 {stage['shuffleReadRecords']:3} 条 / {stage['shuffleReadBytes']:5} B"
                  f"    写 {stage['shuffleWriteRecords']:3} 条 / {stage['shuffleWriteBytes']:5} B")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("view",choices=["results","cluster"],default="results",nargs="?")
    (results if p.parse_args().view=="results" else cluster)()

