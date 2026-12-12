#!/usr/bin/env bash
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd "$(dirname "$0")/.."
snap=e238eba66ce6187eac5c
python=/opt/bigdata/venv/bin/python
mkdir -p data/runs

raw=/job-atlas/raw/$snap
target=/job-atlas/clean/$snap/round2-v1
places=/job-atlas/rules/places-v1.csv
exec 9>data/runs/clean.lock
flock 9
if hdfs dfs -test -e "$target"; then
    echo "$target"
    exit 0
fi
run=$(mktemp -d -p "$PWD/data/runs" clean-XXXXXXXX)
stage=/job-atlas/clean/$snap/.$(basename "$run")
hdfs dfs -mkdir -p /job-atlas/raw "/job-atlas/clean/$snap" /job-atlas/rules
if ! hdfs dfs -test -e "$raw"; then
    hdfs dfs -put "data/raw/$snap" "$raw"
fi
if ! hdfs dfs -test -e "$places"; then
    hdfs dfs -put pipeline/geo/places-v1.csv "$places"
fi
hdfs dfs -cat "$places" | cmp pipeline/geo/places-v1.csv -
spark-submit --master yarn --deploy-mode cluster --conf spark.sql.shuffle.partitions=16 \
    --conf spark.sql.files.maxPartitionBytes=16m pipeline/clean_jobs.py --engine spark \
    --input "$raw" --places "$places" --output "$stage" > "$run/submit.log" 2>&1
# 检查来源映射和地区统计，检查通过后再将目录发布到 HDFS。
hdfs dfs -get "$stage" "$run/clean"
"$python" pipeline/audit_cleaning.py --raw "data/raw/$snap" --clean "$run/clean"
hdfs dfs -mv "$stage" "$target"
echo "$target"
