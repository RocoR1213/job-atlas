"""生成个人盲测题目，或把交回的答案与冻结发布表逐题比较。"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

import duckdb

ROOT = Path(__file__).resolve().parents[1]
R3 = ROOT / "报告材料/第3轮/report"
R7 = ROOT / "报告材料/第7轮"
PAGE = R7 / "个人盲测.html"
VERSION = "e238eba66ce6187eac5c-r5-v1"
BLOCK = r'(<script type="application/json" id="cases">)(.*?)(</script>)'


def lines(file):
    return [json.loads(s) for s in file.read_text(encoding="utf-8").splitlines()]


def order(jid):
    return sha256(("job-atlas/solo-v1/" + jid).encode()).digest()


def prepare():
    assigned = lines(R3 / "抽样分派清单.jsonl")
    sources = {}
    for name in ("待独立标注-A.jsonl", "待独立标注-B.jsonl"):
        sources.update({r["canonical_job_id"]: r for r in lines(R3 / name)})
    extra = lines(R7 / "AI难例待标注.jsonl")
    sources.update({r["canonical_job_id"]: r for r in extra})
    extra_strata = {r["id"]: r["stratum"] for r in json.loads((R7 / "AI难例抽样清单.json").read_bytes())["chosen"]}
    rows, used = [], set()

    def pick(candidates, size, task, group):
        # 在原有留出层内固定抽样，每个正文模板只入选一次。
        count = 0
        for r in sorted(candidates, key=lambda v: order(v["canonical_job_id"])):
            if r["template_id"] in used:
                continue
            used.add(r["template_id"])
            jid = r["canonical_job_id"]
            item = {k: sources[jid].get(k) for k in ("title","department","degree_min","description","requirements")}
            rows.append(dict(id=jid, task=task, **item))
            manifest.append(dict(id=jid, group=group, stratum=r.get("stratum",extra_strata.get(jid)), template=r["template_id"]))
            count += 1
            if count == size:
                break
        assert count == size, group

    manifest = []
    groups = [("通用", ["规则补回", "模型高分", "模型中间", "低分或无正文"], 3, "岗位与学历"),
              ("AI专题", ["明确要求", "优先或加分", "职责中使用", "有正文未提及"], 2, "AI 编程")]
    for group, strata, size, task in groups:
        for layer in strata:
            pick([r for r in assigned if r["fold"] == "blind" and r["group"] == group and r["stratum"] == layer],
                 size, task, group)
    for layer, size in [("无品牌", 2), ("任选", 1), ("产品介绍", 1)]:
        pick([r for r in extra if extra_strata[r["canonical_job_id"]] == layer], size, "AI 编程", "AI加抽")
    rows.sort(key=lambda r: (r["task"] != "岗位与学历", order(r["id"])))
    payload = json.dumps(rows, ensure_ascii=False).replace("<", r"\u003c")
    page = re.sub(BLOCK, lambda m: m[1] + payload + m[3], PAGE.read_text(encoding="utf-8"), flags=re.S)
    PAGE.write_bytes(page.encode())
    (R7 / "个人盲测抽样清单.json").write_bytes((json.dumps(manifest, ensure_ascii=False, indent=2)+"\n").encode())
    print(f"已生成 {len(rows)} 题")


def metrics(pairs, positive):
    matrix = Counter(pairs)
    yes = matrix[positive, positive]
    actual = sum(v for (a, _), v in matrix.items() if a == positive)
    predicted = sum(v for (_, b), v in matrix.items() if b == positive)
    def ratio(a, b):
        return round(a / b, 4) if b else None
    return dict(n=len(pairs), correct=sum(a == b for a,b in pairs),
                accuracy=ratio(sum(a == b for a,b in pairs), len(pairs)), positive=positive,
                precision=ratio(yes, predicted), recall=ratio(yes, actual), f1=ratio(2*yes, actual+predicted),
                confusion=[dict(human=a, system=b, count=v) for (a,b),v in sorted(matrix.items())])


def score(file):
    qs = json.loads(re.search(BLOCK, PAGE.read_text(encoding="utf-8"), re.S)[2])
    data = json.loads(file.read_text(encoding="utf-8-sig"))
    ids = [q["id"] for q in qs]
    if data["version"] != "solo-v1" or data["case_ids"] != ids:
        raise ValueError("答卷和冻结题目不一致")
    strata = {r["id"]: r["group"] for r in json.loads((R7/"个人盲测抽样清单.json").read_bytes())}
    jobs = ROOT / "data/published" / VERSION / "jobs.parquet"
    with duckdb.connect() as db:
        frozen = {r[0]: r[1:] for r in db.execute("""select canonical_job_id,origin,degree_status,ai_level,subcategory
                    from read_parquet(?) where canonical_job_id in (select unnest(?))""", [str(jobs), ids]).fetchall()}
    comparisons = []
    for q in qs:
        jid = q["id"]
        origin, degree, ai, subcategory = frozen[jid]
        if q["task"] == "岗位与学历":
            assert not subcategory
            tasks = [("cs", "是" if origin == "规则补回" else "否"), ("degree", degree)]
        else:
            tasks = [("ai", ai)]
        for field, prediction in tasks:
            answer = data["answers"].get(jid, {}).get(field)
            if not answer:
                raise ValueError(f"岗位 {jid} 尚未完成")
            comparisons.append(dict(id=jid, group=strata[jid], field=field, human=answer, system=prediction,
                                    quote=data["answers"][jid].get("quote", "")))
    report = {}
    for group, field, positive in [("通用","cs","是"), ("通用","degree","最低要求"),
                                   ("AI专题","ai","明确要求"), ("AI加抽","ai","明确要求")]:
        matched = [r for r in comparisons if (r["group"],r["field"])==(group,field)]
        # 人工无法判定单列；系统待核实在人工可判定的样本中仍进入混淆矩阵。
        pairs = [(r["human"],r["system"]) for r in matched if r["human"] not in ("资料不足","待核实")]
        report[group+"/"+field] = dict(total=len(matched),human_uncertain=len(matched)-len(pairs),**metrics(pairs,positive))
    return dict(version=VERSION, answer_sha256=sha256(file.read_bytes()).hexdigest(), metrics=report, details=comparisons)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--prepare", action="store_true")
    command.add_argument("--answers", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.prepare:
        prepare()
    else:
        text = json.dumps(score(args.answers), ensure_ascii=False, indent=2)
        if args.output:
            args.output.write_bytes((text+"\n").encode())
        else:
            print(text)
