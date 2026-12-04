#!/usr/bin/env bash
# 分组清单在本机生成后传到 master；全量计算只提交一次。
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd /srv/job-atlas/round3
g=e238eba66ce6187eac5c
target=/job-atlas/conditions/$g/round3-v1
exec 9>publish.lock
flock -n 9 || { echo '已有第 3 轮作业运行中'; exit 1; }
if hdfs dfs -test -e "$target"; then
    echo "已发布 $target"
    exit 0
fi
run=$(mktemp -d -p "$PWD" run-XXXXXXXX)
stage=/job-atlas/conditions/$g/.$(basename "$run")
rules=/job-atlas/rules/round3-v1
hdfs dfs -mkdir -p "$rules" "/job-atlas/conditions/$g"
if ! hdfs dfs -test -e "$rules/split.parquet"; then hdfs dfs -put split.parquet "$rules"; fi
spark-submit --master yarn --deploy-mode cluster --conf spark.sql.shuffle.partitions=16 \
    --conf spark.sql.files.maxPartitionBytes=16m --files ai_terms.json --py-files r3_rules.py \
    round3.py --input "/job-atlas/clean/$g/round2-v1" --split "$rules/split.parquet" --output "$stage" > "$run/submit.log" 2>&1
printf '%s\n' "$stage" > "$run/stage.txt"
hdfs dfs -get "$stage/job_conditions" "$run/"
hdfs dfs -cat "$stage/model_fit/part-*" > "$run/model-fit.json"
app=$(grep -oE 'application_[0-9]+_[0-9]+' "$run/submit.log" | tail -1)
yarn application -status "$app" > "$run/status.txt"
yarn logs -applicationId "$app" > "$run/containers.log" 2>&1
hdfs dfs -get "/job-atlas/spark-events/*$app*" "$run/"
/opt/bigdata/venv/bin/python r3_review.py --clean /srv/job-atlas/round2/spark-clean \
    --conditions "$run/job_conditions" --split split.parquet --out "$run/report"
hdfs dfs -put skills-v1.json "$stage/_skills.json"
hdfs dfs -put "$run/report/核验.json" "$stage/_audit.json"
hdfs dfs -mv "$stage" "$target"
echo "$run"

