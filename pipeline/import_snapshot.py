"""导入招聘快照并核对源表。运行 python -m pipeline.import_snapshot --help 查看入口。"""
import argparse
import json
import tempfile
from pathlib import Path

from . import raw
from .screen import TERMS, screen


RAW = raw.ROOT / "data" / "raw" / raw.GENERATION
RULE_VERSION = json.loads(TERMS.read_text(encoding="utf-8"))["version"]
RESULT = raw.ROOT / "data" / "screening" / raw.GENERATION / RULE_VERSION


def inventory(directory):
    return {f.relative_to(directory).as_posix(): raw.sha(f) for f in sorted(directory.rglob("*")) if f.is_file()}


def publish(stage, target, hashes):
    # 同一批次先在临时目录重算，已有结果按文件比对，不追加行。
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        stage.rename(target)
        return "首次发布"
    except FileExistsError:
        if inventory(target) != hashes:
            raise ValueError(f"此次计算与已有批次不同，已保留原批次：{target}") from None
        return "重新生成，逐文件 SHA-256 相同"


def validate_screen(db, directory):
    db.read_parquet(str(directory / "screened_ids.parquet")).create_view("ids", replace=True)
    # 明确 JSON 字段类型，带冒号的源 ID 和纯数字形态的原句都按原字符串读取。
    cols = {"job_id": "VARCHAR", "field": "VARCHAR", "matched": "VARCHAR", "sentence": "VARCHAR",
            "start": "BIGINT", "end": "BIGINT", "sentence_start": "BIGINT", "sentence_end": "BIGINT"}
    db.read_json(str(directory / "hit_sentences.jsonl"), columns=cols, format="newline_delimited").create_view("quotes")
    bad_spans, lines = db.execute("""
        WITH checked AS (SELECT q.*, CASE q.field WHEN 'description' THEN t.description
            WHEN 'requirements' THEN t.requirements END AS body FROM quotes q LEFT JOIN job_text t ON q.job_id=t.job_id)
        SELECT count(*) FILTER (WHERE body IS NULL OR start<sentence_start OR "end">sentence_end
            OR substr(body,start+1,"end"-start) IS DISTINCT FROM matched
            OR substr(body,sentence_start+1,sentence_end-sentence_start) IS DISTINCT FROM sentence), count(*)
        FROM checked""").fetchone()
    bad_counts = db.execute("""
        WITH counted AS (SELECT job_id, count(*) AS n FROM quotes GROUP BY job_id)
        SELECT count(*) FROM ids FULL JOIN counted c ON ids.id=c.job_id
        WHERE ids.id IS NULL OR ids.occurrences<>coalesce(c.n,0) OR (occurrences>0 AND NOT has_text)
    """).fetchone()[0]
    bad_ids = db.execute("""SELECT count(*) FROM job j FULL JOIN ids ON j.id=ids.id
        WHERE j.id IS NULL OR ids.id IS NULL""").fetchone()[0]
    n, distinct_ids = db.execute("SELECT count(*), count(DISTINCT id) FROM ids").fetchone()
    if bad_spans or bad_counts or bad_ids or n != distinct_ids:
        raise ValueError("逐岗状态与原句证据未通过回查")
    return dict(scanned_jobs=n, evidence_occurrences=lines, mismatched_spans=bad_spans,
                mismatched_occurrence_counts=bad_counts, unmatched_job_ids=bad_ids)


def run(archive):
    if not archive.is_file():
        raise SystemExit(f"未找到原始快照 {archive}。可用 --archive 指定 JobRadar-{raw.DAY}.zip 的路径。")
    RAW.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".snapshot-", dir=RAW.parent.parent) as temp:
        temp = Path(temp)
        stage, evidence = temp / "raw", temp / "evidence"
        stage.mkdir()
        evidence.mkdir()
        print(f"核验 {raw.DAY} 快照 {raw.GENERATION}", flush=True)
        raw.unpack(temp, evidence, archive)
        print("以只读方式打开 SQLite，按主键顺序导出", flush=True)
        stats = raw.export(temp, stage, evidence)
        with raw.connect(stage) as db:
            db.execute("SET threads=1")
            print("DuckDB 独立读回已关闭的 Parquet 分片", flush=True)
            counts, nulls = raw.reconcile(db, stats)
            raw.write_csv(evidence / "table_counts.csv", counts)
            raw.write_csv(evidence / "field_nulls.csv", nulls)
            joins = raw.join_counts(db)
            raw.write_csv(evidence / "join_counts.csv", joins)
            print("扫描全库职责和任职要求，回查原句位置", flush=True)
            summary = screen(db, evidence)
            checks = validate_screen(db, evidence)
            orphan, = db.execute("SELECT count(*) FROM job_text t ANTI JOIN job j ON j.id=t.job_id").fetchone()
            if (checks["scanned_jobs"] != joins[0]["before_rows"]
                    or sum(x["visible"] for x in summary) != joins[1]["before_rows"]
                    or sum(x["with_text"] for x in summary) != joins[1]["with_text"]):
                raise ValueError("AI 初筛分母与岗位左连接结果不符")
            raw.write_json(evidence / "evidence_checks.json", dict(orphan_job_text=orphan, **checks))
        hashes = inventory(stage)
        raw.write_json(evidence / "parquet_sha256.json", hashes)
        raw_status = publish(stage, RAW, hashes)
        publish(evidence, RESULT, inventory(evidence))
    print(f"{raw_status}；{len(hashes)} 个分片。{checks['evidence_occurrences']:,} 处匹配均可回查。")


def check():
    stats = json.loads((RESULT / "sqlite_schema.json").read_text(encoding="utf-8"))["exported"]
    expected = json.loads((RESULT / "parquet_sha256.json").read_text(encoding="utf-8"))
    if inventory(RAW) != expected:
        raise ValueError("原始表分片与导入清单不一致")
    print(f"快照 {raw.DAY}  {raw.GENERATION}  |  {len(expected)} 个 Parquet 分片 SHA-256 通过")
    with raw.connect(RAW) as db:
        db.execute("SET threads=1")
        rows, _ = raw.reconcile(db, stats)
        print("源表                  SQLite     Parquet     不同主键   差额")
        for r in rows:
            print(f"{r['source_table']:<15}{r['sqlite_rows']:>12,}{r['parquet_rows']:>12,}"
                  f"{r['distinct_pk']:>13,}{r['difference']:>7}")
        for row in raw.join_counts(db):
            print(f"{row['scope']}  左连前后 {row['before_rows']:,} → {row['joined_rows']:,}，"
                  f"不同岗位 {row['joined_ids']:,}，有正文 {row['with_text']:,}，缺正文 {row['missing_text']:,}")
        checks = validate_screen(db, RESULT)
        print(f"核过 {checks['scanned_jobs']:,} 个源岗位及 {checks['evidence_occurrences']:,} 处匹配的原文位置")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    importer = commands.add_parser("run", help="导入快照并扫描 AI 相关原句")
    importer.add_argument("--archive", type=Path, default=raw.ARCHIVE, help="冻结快照 ZIP 的路径")
    commands.add_parser("check", help="从磁盘读回已发布批次，复核分片和原句")
    args = parser.parse_args()
    if args.action == "run":
        run(args.archive)
    else:
        check()
