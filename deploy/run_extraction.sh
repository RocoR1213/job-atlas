#!/usr/bin/env bash
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd "$(dirname "$0")/.."
snap=e238eba66ce6187eac5c
python=/opt/bigdata/venv/bin/python
mkdir -p data/runs

clean=/job-atlas/clean/$snap/round2-v1
target=/job-atlas/conditions/$snap/round3-v1
rules=/job-atlas/rules/round3-v1
exec 9>data/runs/extract.lock
flock 9
if hdfs dfs -test -e "$target"; then
    echo "$target"
    exit 0
fi
run=$(mktemp -d -p "$PWD/data/runs" extract-XXXXXXXX)
stage=/job-atlas/conditions/$snap/.$(basename "$run")
hdfs dfs -mkdir -p "$rules" "/job-atlas/conditions/$snap"
# 两个岗位分类器共用同一份企业与正文模板划分。
if ! hdfs dfs -test -e "$rules/split.parquet"; then
    hdfs dfs -get "$clean/canonical_job" "$run/"
    "$python" pipeline/split_samples.py --clean "$run" --dest "$run/split.parquet"
    hdfs dfs -put "$run/split.parquet" "$rules/"
fi
spark-submit --master yarn --deploy-mode cluster --conf spark.sql.shuffle.partitions=16 \
    --conf spark.sql.files.maxPartitionBytes=16m --files pipeline/ai_terms.json --py-files pipeline/job_rules.py \
    pipeline/extract_conditions.py --input "$clean" --split "$rules/split.parquet" \
    --output "$stage" > "$run/submit.log" 2>&1
hdfs dfs -mv "$stage" "$target"
echo "$target"
