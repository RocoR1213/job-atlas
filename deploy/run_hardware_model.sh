#!/usr/bin/env bash
# 样本和模型随版本归档，已有结果直接读回。
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd "$(dirname "$0")"
snap=e238eba66ce6187eac5c
parent=/job-atlas/experiments/$snap
target=$parent/direction-hardware-v1
exec 9>train.lock
flock 9
if hdfs dfs -test -e "$target/comparison.json"; then
    hdfs dfs -cat "$target/comparison.json" > comparison.json
    exit 0
fi
run=$(mktemp -d -p "$PWD" train-XXXXXXXX)
stage=$parent/.$(basename "$run")
hdfs dfs -mkdir -p "$stage"
hdfs dfs -put samples.parquet "$stage/"
spark-submit --master yarn --deploy-mode client --num-executors 2 --executor-cores 2 --executor-memory 2g \
    --conf spark.executor.memoryOverhead=1g --conf spark.dynamicAllocation.enabled=false \
    --conf spark.sql.shuffle.partitions=12 --conf spark.sql.files.maxPartitionBytes=16m \
    --py-files round3.py,r3_rules.py,compare_direction.py hardware_model.py \
    --jobs "/job-atlas/published/$snap/$snap-skills-v2/jobs.parquet" --samples "$stage/samples.parquet" \
    --baseline "$parent/direction-context-v1" --output "$stage" --report "$run/comparison.json" > "$run/submit.log" 2>&1
hdfs dfs -put "$run/comparison.json" "$stage/"
hdfs dfs -mv "$stage" "$target"
cp "$run/comparison.json" comparison.json
echo "$run"
