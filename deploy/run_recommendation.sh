#!/usr/bin/env bash
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd "$(dirname "$0")/.."
snap=e238eba66ce6187eac5c
mkdir -p data/runs

run=$(mktemp -d -p "$PWD/data/runs" recommend-XXXXXXXX)
target=/job-atlas/recommendations/$snap
stage=$target/.$(basename "$run")
hdfs dfs -mkdir -p "$target"
spark-submit --master yarn --deploy-mode client --num-executors 2 --executor-cores 2 \
    --conf spark.dynamicAllocation.enabled=false --conf spark.sql.shuffle.partitions=12 \
    --conf spark.sql.adaptive.enabled=false --files pipeline/ai_terms.json \
    --py-files pipeline/job_rules.py,pipeline/skill_scoring.py pipeline/batch_recommend.py \
    --profile pipeline/batch_profile.json --out "$run" --target "$stage" > "$run/submit.log" 2>&1

# 画像、岗位表和方案得分作为同一批数据发布。
hdfs dfs -put pipeline/batch_profile.json "$run/recommendations.json" "$stage/"
published=$target/$(basename "$run")
hdfs dfs -mv "$stage" "$published"
echo "$published"
