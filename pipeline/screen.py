"""从全行业岗位正文提取词表候选，保留逐处原文和逐岗状态。"""
from collections import Counter
import json
import re
import shutil

import pyarrow as pa

from .raw import DAY, GENERATION, HAS_TEXT, ROOT, VISIBLE, write_csv


TERMS = ROOT / "pipeline" / "ai_terms.json"
BREAK = re.compile(r"[。！？；;!?\r\n]+|(?<=\.)[ \t]+")
TYPES = {"campus": "校招", "social": "社招", "intern": "实习"}


def matches(text, rules):
    spans = []
    for rule, pattern in rules:
        for m in pattern.finditer(text):
            left, right = m.span()
            # 英文工具名按独立词匹配，中文紧邻、网页样式、普通产品介绍仍保留。
            if rule["kind"] == "工具名":
                neighbors = text[max(0, left-1):left] + text[right:right+1]
                if any(c.isascii() and (c.isalnum() or c == "_") for c in neighbors):
                    continue
            spans.append((left, right, rule))
    if not spans:
        return
    ends = list(BREAK.finditer(text))
    for left, right, rule in sorted(spans, key=lambda item: item[:2]):
        start = max((b.end() for b in ends if b.end() <= left), default=0)
        end = next((b.end() for b in ends if b.start() >= right), len(text))
        yield dict(term=rule["name"], kind=rule["kind"], matched=text[left:right],
                   start=left, end=right, sentence_start=start, sentence_end=end, sentence=text[start:end])


def screen(db, evidence):
    spec = json.loads(TERMS.read_text(encoding="utf-8"))
    rules = [(r, re.compile(r["pattern"], re.I)) for r in spec["rules"]]
    shutil.copyfile(TERMS, evidence / "ai_terms.json")
    db.execute(f"""CREATE TEMP TABLE scope AS
        SELECT j.id, j.recruit_type, {VISIBLE} AS visible, {HAS_TEXT} AS has_text
        FROM job j LEFT JOIN job_text t ON t.job_id=j.id""")
    # DuckDB 先对全量两字段做宽匹配，再在保留原貌的字段里找每个匹配的位置。
    prefilter = "(?i)" + "|".join("(?:" + r["pattern"] + ")" for r, _ in rules)
    postings = db.execute("""SELECT j.id, j.recruit_type, s.visible, j.title, j.url, t.description, t.requirements
        FROM job_text t JOIN job j ON j.id=t.job_id JOIN scope s ON s.id=j.id
        WHERE regexp_matches(t.description, ?) OR regexp_matches(t.requirements, ?) ORDER BY j.id""",
        [prefilter, prefilter])
    counts = Counter()
    with (evidence / "hit_sentences.jsonl").open("w", encoding="utf-8", newline="\n") as file:
        while batch := postings.fetchmany(256):
            for job_id, recruit, visible, title, url, desc, req in batch:
                for field, body in (("description", desc), ("requirements", req)):
                    for hit in matches(body or "", rules):
                        row = dict(snapshot_id=GENERATION, rule_version=spec["version"], job_id=job_id,
                                   recruit_type=recruit, visible=visible, title=title, url=url, field=field, **hit)
                        file.write(json.dumps(row, ensure_ascii=False) + "\n")
                        counts[job_id] += 1

    candidates = pa.table({"id": pa.array(list(counts), type=pa.string()),
                           "occurrences": pa.array(list(counts.values()), type=pa.int64())})
    db.register("hits", candidates)
    db.execute("""CREATE TEMP TABLE screened AS
        SELECT s.*, coalesce(h.occurrences, 0) AS occurrences,
               CASE WHEN h.id IS NOT NULL THEN '候选命中' WHEN s.has_text THEN '有正文未命中'
                    ELSE '缺正文' END AS status FROM scope s LEFT JOIN hits h USING (id)""")
    db.sql("SELECT * FROM screened ORDER BY id").to_parquet(str(evidence / "screened_ids.parquet"), compression="zstd")
    # 从已写出的逐岗状态表重新聚合，历史状态和三类可见分母均可复算。
    db.read_parquet(str(evidence / "screened_ids.parquet")).create_view("saved_screen")
    totals = db.execute("""SELECT recruit_type, count(*), count(*) FILTER (WHERE visible),
        count(*) FILTER (WHERE visible AND has_text), count(*) FILTER (WHERE visible AND occurrences>0),
        count(*) FILTER (WHERE visible AND NOT has_text), count(*) FILTER (WHERE occurrences>0)
        FROM saved_screen GROUP BY recruit_type""").fetchall()
    order = list(TYPES)
    summary = [dict(snapshot_date=DAY, recruit_type=r, label=TYPES[r], all_jobs=n, visible=v, with_text=t,
                    candidate_hits=h, missing_text=m, all_candidate_hits=all_h)
               for r, n, v, t, h, m, all_h in sorted(totals, key=lambda row: order.index(row[0]))]
    write_csv(evidence / "ai_summary.csv", summary)
    return summary
