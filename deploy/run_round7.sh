#!/usr/bin/env bash
# 同批求职条件复跑单双执行器、三种计数实现和留出企业实验。
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd "$(dirname "$0")"
run=$(mktemp -d -p "$PWD" run-XXXXXXXX)
version=${1:-e238eba66ce6187eac5c-r5-v1}
data=/job-atlas/published/e238eba66ce6187eac5c/$version
edition=()
if [[ $# -gt 0 ]]; then edition=(--final); fi
common=(--master yarn --deploy-mode client --executor-cores 2 --executor-memory 2g
        --conf spark.executor.memoryOverhead=1g --conf spark.dynamicAllocation.enabled=false
        --conf spark.sql.shuffle.partitions=12 --conf spark.sql.adaptive.enabled=false)
for name in 1 2 ablation; do
    n=$name
    flags=()
    if [[ $name == ablation ]]; then n=2; flags=(--ablation); fi
    mkdir "$run/$name"
    spark-submit "${common[@]}" --num-executors "$n" --py-files r4_score.py round7_spark.py \
        --data "$data" --executors "$n" --output "$run/$name" "${flags[@]}" "${edition[@]}" > "$run/$name/submit.log" 2>&1
done
mkdir "$run/fp"
spark-submit "${common[@]}" --num-executors 2 round7_fp.py --data "$data" --out "$run/fp" > "$run/fp-submit.log" 2>&1
/opt/bigdata/venv/bin/python round7_history.py "$run" 1 2 ablation
# 按应用编号归档 HDFS 原始事件，方便以后在 History Server 重放。
for name in 1 2 ablation fp; do
    meta=timings.json
    if [[ $name == fp ]]; then meta=summary.json; fi
    app=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["application"])' "$run/$name/$meta")
    hdfs dfs -get "/job-atlas/spark-events/eventlog_v2_$app" "$run/$name/spark-events"
done
echo "$run"
