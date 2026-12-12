#!/usr/bin/env bash
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd "$(dirname "$0")/.."
snap=e238eba66ce6187eac5c
python=/opt/bigdata/venv/bin/python
mkdir -p data/runs

published=${JOB_ATLAS_PUBLISHED:-/srv/job-atlas/round5/data/published}
parent=/job-atlas/models/$snap
target=$parent/direction-hardware-v1
exec 9>data/runs/train.lock
flock 9
if hdfs dfs -test -e "$target/candidate_scores/_SUCCESS"; then
    echo "$target"
    exit 0
fi
run=$(mktemp -d -p "$PWD/data/runs" train-XXXXXXXX)
stage=$parent/.$(basename "$run")
hdfs dfs -mkdir -p "$stage"
hdfs dfs -get /job-atlas/rules/round3-v1/split.parquet "$run/"
"$python" -m pipeline.hardware_samples --jobs "$published/$snap-skills-v2/jobs.parquet" \
    --split "$run/split.parquet" --output "$run/samples.parquet"
hdfs dfs -put "$run/samples.parquet" "$stage/"
spark-submit --master yarn --deploy-mode client --num-executors 2 --executor-cores 2 --executor-memory 2g \
    --conf spark.executor.memoryOverhead=1g --conf spark.dynamicAllocation.enabled=false \
    --conf spark.sql.shuffle.partitions=12 --conf spark.sql.files.maxPartitionBytes=16m \
    --py-files pipeline/extract_conditions.py,pipeline/job_rules.py pipeline/hardware_model.py \
    --jobs "/job-atlas/published/$snap/$snap-skills-v2/jobs.parquet" --samples "$stage/samples.parquet" \
    --output "$stage" > "$run/submit.log" 2>&1
hdfs dfs -mv "$stage" "$target"
echo "$target"
