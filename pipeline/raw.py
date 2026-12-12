"""核验冻结快照，分表导出，使用 DuckDB 独立核对磁盘数据。"""
import csv
import gzip
import hashlib
import json
import shutil
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq


ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-11-20"
GENERATION = "e238eba66ce6187eac5c"
ARCHIVE = ROOT / "data" / "snapshots" / f"JobRadar-{DAY}.zip"
MANIFEST_SHA = "966b63bab64871d8f7ac9a04616ed27637257b5ff4351720522c9ea10f7b0f5d"
TABLES = {
    "jobs.db": ["job", "company", "job_event", "source_run"],
    "jd_text.db": ["job_text"],
    "calendar.db": ["entry"],
}
TYPES = {"TEXT": pa.string(), "INTEGER": pa.int64(), "REAL": pa.float64()}
PROVENANCE = {"source_db": pa.string(), "source_table": pa.string(), "snapshot_id": pa.string()}
BATCH = 10_000
VISIBLE = f"(j.closed_at IS NULL AND (j.apply_end IS NULL OR j.apply_end >= '{DAY}'))"
# 与 Python str.strip() 一致，覆盖换行、制表符、全角空格等空白字符。
WHITESPACE = "".join(chr(n) for n in range(0x3100) if chr(n).isspace())
HAS_TEXT = f"(trim(coalesce(t.description, ''), '{WHITESPACE}') <> '' OR trim(coalesce(t.requirements, ''), '{WHITESPACE}') <> '')"


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def unpack(temp, evidence, archive_path):
    files = []
    with zipfile.ZipFile(archive_path) as archive:
        manifest_bytes = archive.read("manifest.json")
        if hashlib.sha256(manifest_bytes).hexdigest() != MANIFEST_SHA:
            raise ValueError("清单与冻结版本不一致")
        manifest = json.loads(manifest_bytes)
        expected = {name + ".gz" for name in TABLES}
        if (manifest["generation"] != GENERATION or set(manifest["files"]) != expected
                or sorted(archive.namelist()) != sorted(expected | {"manifest.json"})):
            raise ValueError("快照代号或 ZIP 成员与清单不一致")
        (evidence / "manifest.json").write_bytes(manifest_bytes)
        for name, spec in manifest["files"].items():
            compressed = temp / name
            with archive.open(name) as src, compressed.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            checksum = sha(compressed)
            if checksum != spec["sha256"] or compressed.stat().st_size != spec["size"]:
                raise ValueError(f"{name} 的校验值或长度不符")
            db = compressed.with_suffix("")
            with gzip.open(compressed, "rb") as src, db.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            files.append(dict(member=name, bytes=spec["size"], expected_sha256=spec["sha256"],
                              actual_sha256=checksum, db_bytes=db.stat().st_size, db_sha256=sha(db)))
    write_json(evidence / "checksums.json", dict(snapshot_date=DAY, snapshot_id=GENERATION,
               archive=archive_path.name, zip_sha256=sha(archive_path), manifest_sha256=MANIFEST_SHA, members=files))


def read_db(path):
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True))


def profile(db, table, columns, pk):
    null_counts = ", ".join(f'count(*) - count("{name}")' for name in columns)
    counts = db.execute(f'SELECT count(*), count(DISTINCT "{pk}"), {null_counts} FROM "{table}"').fetchone()
    # 主键在两个引擎内各自排序。逐项加长度前缀，避免换行符等字符导致串接歧义。
    keys = db.execute(f'SELECT "{pk}" FROM "{table}" ORDER BY "{pk}"')
    digest = hashlib.sha256()
    while rows := keys.fetchmany(BATCH):
        for (key,) in rows:
            data = str(key).encode("utf-8")
            digest.update(len(data).to_bytes(4, "big") + data)
    return dict(rows=counts[0], distinct_pk=counts[1], pk_sha256=digest.hexdigest(),
                nulls=dict(zip(columns, counts[2:])))


def export_table(db, database, table, dest):
    info = db.execute(f'PRAGMA table_info("{table}")').fetchall()
    pk, = [row[1] for row in info if row[5]]
    columns = {row[1]: TYPES[row[2]] for row in info}
    schema = pa.schema(columns | PROVENANCE)
    stats = profile(db, table, columns, pk)
    stats.update(database=database, table=table, primary_key=pk, declared_types={r[1]: r[2] for r in info})
    dest.mkdir()
    cursor = db.execute(f'SELECT * FROM "{table}" ORDER BY "{pk}"')
    # 每批一万行、每片最多四批，空表也输出一个携带字段类型的分片。
    for index, _ in enumerate(range(0, max(1, stats["rows"]), 4 * BATCH)):
        with pq.ParquetWriter(dest / f"part-{index:05}.parquet", schema, compression="zstd") as writer:
            for _ in range(4):
                rows = cursor.fetchmany(BATCH)
                if not rows:
                    break
                arrays = [pa.array(values, type=dtype) for values, dtype in zip(zip(*rows), columns.values())]
                arrays.extend(pa.repeat(pa.scalar(value), len(rows)) for value in (database, table, GENERATION))
                writer.write_batch(pa.RecordBatch.from_arrays(arrays, schema=schema))
    return stats


def export(temp, raw, evidence):
    stats = {}
    inventory = {}
    for database, tables in TABLES.items():
        with read_db(temp / database) as db:
            inventory[database] = [r[0] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            for name in tables:
                stats[name] = export_table(db, database, name, raw / name)
                print(f"  {database}.{name}  {stats[name]['rows']:,}", flush=True)
    write_json(evidence / "sqlite_schema.json", {"tables_in_databases": inventory, "exported": stats})
    return stats


def connect(raw):
    db = duckdb.connect()
    for tables in TABLES.values():
        for table in tables:
            db.read_parquet(str(raw / table / "*.parquet"), hive_partitioning=False).create_view(table)
    return db


def reconcile(db, stats):
    rows, nulls = [], []
    for name, src in stats.items():
        pk = src["primary_key"]
        disk = profile(db, name, src["declared_types"], pk)
        provenance = db.execute(f'SELECT DISTINCT source_db, source_table, snapshot_id FROM "{name}"').fetchall()
        if (any(src[k] != disk[k] for k in disk) or disk["distinct_pk"] != disk["rows"]
                or (disk["rows"] and provenance != [(src["database"], name, GENERATION)])):
            raise ValueError(f"{name} 的行数、主键、空值或来源对账失败")
        rows.append(dict(source_db=src["database"], source_table=name, primary_key=pk,
                         sqlite_rows=src["rows"], parquet_rows=disk["rows"], difference=disk["rows"]-src["rows"],
                         distinct_pk=disk["distinct_pk"], null_pk=disk["nulls"][pk],
                         sqlite_pk_sha256=src["pk_sha256"], parquet_pk_sha256=disk["pk_sha256"]))
        nulls.extend(dict(source_table=name, column=col, sqlite_null=src["nulls"][col], parquet_null=count)
                     for col, count in disk["nulls"].items())
    return rows, nulls


def join_counts(db):
    result = []
    for scope, where in (("全历史", "TRUE"), ("快照日可见", VISIBLE)):
        before = db.execute(f"SELECT count(*), count(DISTINCT id) FROM job j WHERE {where}").fetchone()
        after = db.execute(f"""
            SELECT count(*), count(DISTINCT j.id), count(*) FILTER (WHERE {HAS_TEXT}),
                   count(*) FILTER (WHERE t.job_id IS NULL),
                   count(*) FILTER (WHERE t.job_id IS NOT NULL AND NOT {HAS_TEXT})
            FROM job j LEFT JOIN job_text t ON j.id=t.job_id WHERE {where}
        """).fetchone()
        if before != after[:2] or before[0] != sum(after[2:]):
            raise ValueError(f"{scope}岗位关联校验失败")
        result.append(dict(scope=scope, before_rows=before[0], before_ids=before[1], joined_rows=after[0],
                           joined_ids=after[1], with_text=after[2], missing_text=after[3]+after[4],
                           no_text_row=after[3], blank_fields=after[4]))
    return result
