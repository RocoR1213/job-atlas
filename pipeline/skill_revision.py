"""在已发布岗位上重读未解析的技能要求，保存新版岗位和逐岗变更。"""
import argparse
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .job_rules import analyze, compile_ai

ROOT = Path(__file__).resolve().parents[1]
SNAP = "e238eba66ce6187eac5c"
BASE = SNAP + "-r5-v1"
VERSION = SNAP + "-skills-v2"
OUT = ROOT / "data/revisions" / VERSION
COLUMNS = ["canonical_job_id", "hard_status", "hard_groups", "preferred_skills", "evidence", "gates"]
FIELD_ORDER = {name: i for i, name in enumerate(("title", "department", "description", "requirements"))}


def revise(job, ai):
    # 旧版在含两种基础能力的岗位上启用了扩展规则，本次沿用同一基础版本。
    extended = bool(re.search("数据库基本原理|算法[与和]?数据结构", job["requirements"] or ""))
    parsed = analyze(job, ai, extended=extended, refine_skills=True)
    groups = [list(g) for g in parsed[5]]
    new = [e for e in parsed[9] if e["kind"] == "技能"]
    old = [e for e in job["evidence"] if e["kind"] == "技能"]
    if (old, job["hard_groups"], job["preferred_skills"], job["hard_status"]) == (new, groups, parsed[6], parsed[7]):
        return None

    # 保留学历、AI、方向和门槛的原证据，只替换技能项，并重定位门槛的证据索引。
    events = [(i, e) for i, e in enumerate(job["evidence"]) if e["kind"] != "技能"]
    events.extend((None, e) for e in new)
    events.sort(key=lambda item: (FIELD_ORDER[item[1]["field"]], item[1]["start"]))
    indices = {old_index: i for i, (old_index, _) in enumerate(events) if old_index is not None}
    gates = [{**g, "evidence_index": indices[g["evidence_index"]]} for g in job["gates"]]
    return dict(canonical_job_id=job["canonical_job_id"], hard_status=parsed[7], hard_groups=groups,
                preferred_skills=parsed[6], evidence=[e for _, e in events], gates=gates)


def build(source, output):
    output.mkdir(parents=True, exist_ok=True)
    ai = compile_ai(ROOT / "pipeline/ai_terms.json")
    jobs = source / "jobs.parquet"
    schema = pq.read_schema(jobs)
    delta_schema = pa.schema([schema.field(k) for k in COLUMNS])
    with TemporaryDirectory(dir=output) as temp, duckdb.connect(config={"threads": 2}) as db:
        stage = Path(temp)
        db.read_parquet(str(jobs)).create_view("old_jobs")
        # 三类目标句式的旧证据分别含举例开头、逗号后孤立的技能名或“理解”。
        candidates = db.sql(r"""select canonical_job_id,title,department,description,requirements,degree_min,
            has_text,hard_status,hard_groups,preferred_skills,evidence,gates
            from old_jobs where hard_status='待核实' and exists (select 1 from unnest(evidence) u(e)
            where e.kind='技能' and e.relation='待核实' and regexp_matches(e.quote,
            '^\s*(包括|如|例如|比如|[A-Za-z][A-Za-z0-9+#./-]*(\s*$|[、,，]|\s*(编程)?语言))|理解','i'))
            order by canonical_job_id""").to_arrow_reader(192)
        scanned = 0
        with pq.ParquetWriter(stage / "changes.parquet", delta_schema, compression="zstd") as writer:
            for batch in candidates:
                changes = []
                for job in batch.to_pylist():
                    scanned += 1
                    row = revise(job, ai)
                    if row is None:
                        continue
                    changes.append(row)
                if changes:
                    writer.write_table(pa.Table.from_pylist(changes, schema=delta_schema))
        db.read_parquet(str(stage / "changes.parquet")).create_view("delta")
        columns = ", ".join(f"coalesce(d.{k}, j.{k}) as {k}" for k in COLUMNS[1:])
        db.sql(f"""select j.* replace ({columns}) from old_jobs j left join delta d
            using(canonical_job_id)""").write_parquet(str(stage / "jobs.parquet"), compression="zstd")
        db.read_parquet(str(stage / "jobs.parquet")).create_view("new_jobs")
        changed = db.sql("select count(*) from delta").fetchone()[0]
        # 对变更岗位逐条比对原句坐标和门槛引用，保证前端可继续回查。
        bad_quotes = db.sql("""select count(*) from new_jobs j semi join delta using(canonical_job_id),
            unnest(evidence) t(e) where e.kind='技能' and e.quote != substring(
            case e.field when 'description' then description else requirements end,e.start+1,e.end-e.start)""").fetchone()[0]
        bad_gates = db.sql("""select count(*) from new_jobs j semi join delta using(canonical_job_id),
            unnest(range(1,len(gates)+1)) t(i) where gate_terms[i].word is distinct from
            evidence[gates[i].evidence_index+1].values[1]""").fetchone()[0]
        if bad_quotes or bad_gates:
            raise ValueError(f"原文或门槛索引不一致：{bad_quotes}, {bad_gates}")
        for name in ("changes.parquet", "jobs.parquet"):
            os.replace(stage / name, output / name)
    print(f"重读 {scanned} 岗，变更 {changed} 岗。{output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "data/published" / BASE)
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    build(args.source, args.output)
