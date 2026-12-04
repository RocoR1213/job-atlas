#!/usr/bin/env bash
# 在同一训练集上只拟合新版，复用 HDFS 中第一次答辩的模型作对照。
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd "$(dirname "$0")"
snap=e238eba66ce6187eac5c
parent=/job-atlas/experiments/$snap
target=$parent/direction-context-v1
exec 9>direction.lock
flock 9
hdfs dfs -mkdir -p "$parent"
if hdfs dfs -test -e "$target/comparison.json"; then
    hdfs dfs -cat "$target/comparison.json" > direction-comparison.json
    exit 0
fi
run=$(mktemp -d -p "$PWD" direction-XXXXXXXX)
stage=$parent/.$(basename "$run")
spark-submit --master yarn --deploy-mode client --num-executors 2 --executor-cores 2 --executor-memory 2g \
    --conf spark.executor.memoryOverhead=1g --conf spark.dynamicAllocation.enabled=false \
    --conf spark.sql.shuffle.partitions=12 --conf spark.sql.files.maxPartitionBytes=16m \
    --py-files round3.py,r3_rules.py compare_direction.py --output "$stage" \
    --jobs "/job-atlas/published/$snap/$snap-r5-v1/jobs.parquet" --split "/job-atlas/rules/round3-v1/split.parquet" \
    --model "/job-atlas/conditions/$snap/round3-v1/direction_model" --report "$run/comparison.json" > "$run/submit.log" 2>&1
hdfs dfs -put "$run/comparison.json" "$stage/"
hdfs dfs -mv "$stage" "$target"
cp "$run/comparison.json" direction-comparison.json
echo "$run"
