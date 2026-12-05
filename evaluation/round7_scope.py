"""复核冻结条件、技能补足的计数界限和留出企业的分组。"""
import gzip
import json
from itertools import combinations

import duckdb

from evaluation.revision_audit import check_fp
from evaluation.round7_reference import OUT, ROOT, read, write


def main():
    cases = json.loads(read(OUT / "冻结条件.json"))
    earlier = json.loads(read(ROOT / "报告材料/第7轮/冻结条件.json"))
    with gzip.open(OUT / "单机穷举.json.gz", "rt", encoding="utf-8") as stream:
        reference = json.load(stream)
    pairs = 0
    for case, old, result in zip(cases, earlier, reference, strict=True):
        # 沿用原画像、候选词和预算，只有发布数据的版本变化。
        assert case == {**old, "version": case["version"]} and case["id"] == result["id"]
        skills = [skill for skill in case["candidates"] if skill not in case["profile"]["known"]]
        gains = result["scores"]
        singles = dict(zip(skills, gains[:len(skills)], strict=True))
        for (a, b), gain in zip(combinations(skills, 2), gains[len(skills):], strict=True):
            assert max(singles[a], singles[b]) <= gain <= result["states"].get("scored", 0)
            pairs += 1

    # 只比较真正参与训练或留出评价的岗位，分别检查企业和原文模板。
    with duckdb.connect() as db:
        db.read_parquet(str(ROOT / "报告材料/第3轮/split.parquet")).create_view("folds")
        overlaps = {}
        for field in ("company_id", "template_id"):
            overlaps[field] = db.sql(f"""
                select count(*) from (select {field} from folds
                where eligible and fold in ('train','blind') and {field} is not null
                group by {field} having count(distinct fold)>1)
            """).fetchone()[0]
        assert not any(overlaps.values())

    version = cases[0]["version"]
    output = dict(version=version, unchanged_profiles=len(cases), skill_pairs_checked=pairs,
                  train_blind_overlap=overlaps, published_fp=check_fp(version))
    write("实验口径核对.json", output)


if __name__ == "__main__":
    main()
