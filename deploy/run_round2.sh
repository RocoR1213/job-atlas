#!/usr/bin/env bash
# 在 master 以 jobatlas 运行。新批次验收后发布，同版本复跑逐表对照已有清洗结果。
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd /srv/job-atlas/round2
exec 9>run.lock
flock -n 9 || { echo '当前已有清洗作业'; exit 1; }
g=e238eba66ce6187eac5c
raw=/job-atlas/raw/$g
target=/job-atlas/clean/$g/round2-v1
run=$(mktemp -d -p "$PWD" run-XXXXXXXX)
stage=/job-atlas/clean/$g/.$(basename "$run")
rules=/job-atlas/rules/places-v1.csv
py=/opt/bigdata/venv/bin/python

hdfs dfs -mkdir -p "/job-atlas/clean/$g" /job-atlas/rules
if ! hdfs dfs -test -e "$rules"; then hdfs dfs -put places-v1.csv "$rules"; fi
hdfs dfs -cat "$rules" | cmp places-v1.csv -
spark-submit --master yarn --deploy-mode cluster --conf spark.sql.shuffle.partitions=16 \
    --conf spark.sql.files.maxPartitionBytes=16m round2.py --engine spark --input "$raw" \
    --places "$rules" --output "$stage" > "$run/submit.log" 2>&1
app=$(grep -oE 'application_[0-9]+_[0-9]+' "$run/submit.log" | tail -1)
hdfs dfs -get "$stage" "$run/clean"
"$py" audit_round2.py --raw "/srv/job-atlas/input/$g" --clean "$run/clean" --output "$run/audit.json"
yarn application -status "$app" > "$run/status.txt"
yarn logs -applicationId "$app" > "$run/containers.log" 2>&1
hdfs dfs -get "/job-atlas/spark-events/*$app*" "$run/"
# 已发布版本保留原分片；以 SQL 全字段逻辑摘要核对重算结果。
if hdfs dfs -test -e "$target"; then
    hdfs dfs -get "$target/_audit.json" "$run/published.json"
    cmp "$run/audit.json" "$run/published.json"
    hdfs dfs -rm -r "$stage"
else
    hdfs dfs -put "$run/audit.json" "$stage/_audit.json"
    hdfs dfs -mv "$stage" "$target"
fi
printf '作业 %s\n证据 %s\n清洗层 %s\n' "$app" "$run" "$target"

