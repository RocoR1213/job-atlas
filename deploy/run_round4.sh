#!/usr/bin/env bash
# 同一份条件表先用双 executor 计数，再用单 executor 核对最终实现。
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd /srv/job-atlas/round4
run=$(mktemp -d -p "$PWD" run-XXXXXXXX)
target=/job-atlas/recommendations/e238eba66ce6187eac5c
stage=$target/.$(basename "$run")
hdfs dfs -mkdir -p "$target"
for n in 2 1; do
    args=()
    if [[ $n == 1 ]]; then args+=(--single); fi
    spark-submit --master yarn --deploy-mode client --num-executors "$n" --executor-cores 2 \
        --conf spark.dynamicAllocation.enabled=false --conf spark.sql.shuffle.partitions=12 \
        --conf spark.sql.adaptive.enabled=false --files ai_terms.json \
        --py-files r3_rules.py,round3.py,r4_score.py round4.py --profile round4-profile.json \
        --out "$run/$n" --target "$stage" "${args[@]}" > "$run/submit-$n.log" 2>&1
done
hdfs dfs -get "$stage/profile_jobs" "$run/"
/opt/bigdata/venv/bin/python audit_round4.py "$run"
hdfs dfs -put "$run/2/recommendations.json" "$run/2/count.json" "$run/2/run.json" "$run/audit.json" "$stage/"
# 每次通过对账的结果按运行目录发布，保留既有版本。
hdfs dfs -mv "$stage" "$target/$(basename "$run")"
echo "$target/$(basename "$run")" > "$run/published.txt"
# History Server 收录完成的应用后，保存界面使用的阶段指标。
for i in {1..12}; do
    if /opt/bigdata/venv/bin/python r4_metrics.py "$run"; then break; fi
    if [[ $i == 12 ]]; then exit 1; fi
    sleep 5
done
for n in 1 2; do
    app=$(/opt/bigdata/venv/bin/python -c "import json; print(json.load(open('$run/$n/run.json'))['app'])")
    yarn application -status "$app" > "$run/$n/status.txt" 2>&1
    hdfs dfs -get "/job-atlas/spark-events/*$app*" "$run/$n/"
done
hdfs dfs -get "$target/$(basename "$run")/rules" "$run/"
echo "$run"

