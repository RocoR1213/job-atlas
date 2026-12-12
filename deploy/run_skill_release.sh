#!/usr/bin/env bash
# 按顺序生成技能修订、岗位池和实习门槛版本。切换数据前先检查线上查询。
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd "$(dirname "$0")/.."
snap=e238eba66ce6187eac5c
edition=${2:-skills}
case "$edition" in
    skills) version=$snap-skills-v2 ;;
    pool) version=$snap-pool-v3-e1 ;;
    availability) version=$snap-availability-v1 ;;
    *) echo '版本可选 skills、pool、availability' >&2; exit 2 ;;
esac
results=$PWD/data/revisions/$version
mkdir -p "$results"
published=${JOB_ATLAS_PUBLISHED:-/srv/job-atlas/round5/data/published}
parent=/job-atlas/published/$snap
python=/opt/bigdata/venv/bin/python
exec 9>data/revisions/skills.lock
flock 9
case "${1:-build}" in
    activate)
        # 网站代码由 publish_web.ps1 统一发布，这里只切换数据指针。
        api=http://127.0.0.1:8055/api
        curl -fsS "$api/options?version=$version" -o /dev/null
        curl -fsS "$api/skill-associations?version=$version" -o /dev/null
        "$python" -m pipeline.publish_data --output "$published" --activate-only --version "$version"
        exit 0 ;;
    build) ;;
    *) echo '操作可选 build、activate' >&2; exit 2 ;;
esac
if [[ ! -f "$published/$version/manifest.json" ]]; then
    case "$edition" in
        skills)
            "$python" -m pipeline.skill_revision --source "$published/$snap-r5-v1" --output "$results"
            "$python" -m pipeline.skill_release --published "$published" --revision "$results" ;;
        pool)
            work=$(mktemp -d -p "$results" model-XXXXXXXX)
            hdfs dfs -get "/job-atlas/models/$snap/direction-hardware-v1/candidate_scores" "$work/"
            "$python" -m pipeline.pool_release --published "$published" --scores "$work/candidate_scores" ;;
        availability)
            "$python" -m pipeline.availability_release --published "$published" ;;
    esac
fi
if ! hdfs dfs -test -e "$parent/$version/manifest.json"; then
    stage="$parent/.skills-$(date +%s)-$$"
    hdfs dfs -put "$published/$version" "$stage"
    hdfs dfs -mv "$stage" "$parent/$version"
fi
# 仅调整实习门槛时复用岗位池的技能事务。
if [[ $edition == availability ]]; then exit 0; fi
common=(--master yarn --deploy-mode client --num-executors 2 --executor-cores 2 --executor-memory 2g
        --conf spark.executor.memoryOverhead=1g --conf spark.dynamicAllocation.enabled=false
        --conf spark.sql.adaptive.enabled=false --conf spark.sql.shuffle.partitions=12)
if [[ ! -s "$results/fp.json" ]]; then
    spark-submit "${common[@]}" pipeline/fp_itemsets.py --input "$parent/$version/jobs.parquet" \
        --version "$version" --output "$results/fp.tmp.json" > "$results/fp-submit.log" 2>&1
    mv "$results/fp.tmp.json" "$results/fp.json"
fi
mkdir -p api/association_data
install -m 644 "$results/fp.json" "api/association_data/$version.json"
