#!/usr/bin/env bash
# 在 master 上以 jobatlas 用户运行，每次作业单独保存输出。
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
generation=e238eba66ce6187eac5c
raw=/job-atlas/raw/$generation
base=/srv/job-atlas
run=$(date +%Y%m%d-%H%M%S)
out=/job-atlas/acceptance/$run
logs=$base/acceptance/$run
mkdir -p "$logs"
cd "$logs"

# 从 HDFS 取回全部分片，逐文件与第 1 轮冻结摘要对照。
python3 - "$raw" "$base/jobs/parquet_sha256.json" <<'PY'
import hashlib, json, subprocess, sys, tempfile
from pathlib import Path
with tempfile.TemporaryDirectory() as temp:
    copied = Path(temp) / "raw"
    subprocess.run(["hdfs", "dfs", "-get", sys.argv[1], str(copied)], check=True)
    actual = {}
    for path in sorted(copied.rglob("*.parquet")):
        with path.open("rb") as f:
            actual[path.relative_to(copied).as_posix()] = hashlib.file_digest(f, "sha256").hexdigest()
    expected = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    if actual != expected:
        raise ValueError("HDFS 分片摘要与第 1 轮不一致")
    Path("hdfs-sha256.json").write_text(json.dumps(actual, indent=2), encoding="utf-8")
    print(f"HDFS 分片与基线一致：{len(actual)}")
PY
hdfs fsck "$raw" -files -blocks -locations > fsck.txt
spark-submit --master yarn --deploy-mode cluster --conf spark.sql.shuffle.partitions=12 \
    --conf spark.sql.files.maxPartitionBytes=16m "$base/jobs/verify_cluster.py" "$raw" "$out" > spark-submit.log 2>&1
hdfs dfs -cat "$out/part-00000" > spark-result.json
app=$(python3 -c 'import json;print(json.load(open("spark-result.json"))["application_id"])')
yarn application -status "$app" > spark-status.txt
yarn logs -applicationId "$app" > spark-containers.log 2>&1
hdfs dfs -get "/job-atlas/spark-events/*$app*" .
python3 - "$base/jobs" <<'PY'
import csv, json, sys
from pathlib import Path
base = Path(sys.argv[1])
audit = json.loads(Path("spark-result.json").read_text(encoding="utf-8"))
with (base/"table_counts.csv").open(encoding="utf-8") as f:
    for row in csv.DictReader(f):
        table = row["source_table"]
        expected = {"rows":int(row["sqlite_rows"]), "distinct_pk":int(row["distinct_pk"])}
        assert audit["tables"][table] == expected, table
with (base/"join_counts.csv").open(encoding="utf-8") as f:
    for row in csv.DictReader(f):
        scope = row.pop("scope")
        assert audit["joins"][scope] == {k:int(v) for k,v in row.items()}, scope
print("六张表和两个范围的正文左连接均与第 1 轮一致。")
PY
printf '%s\n' "$logs"

