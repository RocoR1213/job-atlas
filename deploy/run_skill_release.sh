#!/usr/bin/env bash
# 先生成候选发布版并跑两项下游实验，完成对账后单独执行 activate。
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd "$(dirname "$0")"
snap=e238eba66ce6187eac5c
edition=${2:-skills}
version=$snap-skills-v2
results=$PWD
if [[ $edition == pool ]]; then version=$snap-pool-v3-e1; results=$PWD/$version; fi
published=/srv/job-atlas/round5/data/published
parent=/job-atlas/published/$snap
python=/opt/bigdata/venv/bin/python
if [[ ${1:-build} == activate ]]; then
    if [[ $edition == pool ]]; then
        # 网页先兼容两个版本；显式读到新口径和共现结果后才切换默认数据。
        api=http://127.0.0.1:8055/api
        curl -fsS "$api/options?version=$version" | "$python" -c 'import json,sys; assert json.load(sys.stdin)["scopes"]==["all","cs"]'
        curl -fsS "$api/skill-associations?version=$version" -o /dev/null
        "$python" -m pipeline.publish_round5 --output "$published" --activate-only --version "$version"
        exit 0
    fi
    current=/srv/job-atlas/web-current
    previous=$(readlink -f "$current")
    previous_version=$(cat "$published/CURRENT")
    site=$(mktemp -d -p /srv/job-atlas/web-releases skills-v2-XXXXXXXX)
    chmod 755 "$site"
    cp -a "$previous/." "$site/"
    install -m644 api/personal.py "$site/api/personal.py"
    install -m644 pipeline/r4_score.py "$site/pipeline/r4_score.py"
    install -m644 fp.json "$site/api/association_data/$version.json"
    switch_site() { ln -sfn "$1" "$current.next"; mv -Tf "$current.next" "$current"; }
    switch_data() { sudo -u jobatlas "$python" -c 'from pathlib import Path; import sys; from pipeline.publish_round5 import switch; switch(Path(sys.argv[1]),sys.argv[2])' "$published" "$1"; }
    restore_site() { switch_data "$previous_version"; switch_site "$previous"; systemctl restart job-atlas-api; }
    trap restore_site ERR
    switch_site "$site"
    systemctl restart job-atlas-api
    curl -fsS --retry 8 --retry-connrefused --retry-delay 1 "http://127.0.0.1:8055/api/skill-associations?version=$version" -o /dev/null
    switch_data "$version"
    curl -fsS http://127.0.0.1:8055/api/options | "$python" -c 'import json,sys; assert json.load(sys.stdin)["version"]==sys.argv[1]' "$version"
    trap - ERR
    echo "$site"
    exit 0
fi
exec 9>skills.lock
flock 9
if [[ $edition == pool ]]; then
    "$python" -m pipeline.pool_release --published "$published" --scores "$PWD/candidate_scores" --evidence admission.parquet --comparison comparison.json
else
    "$python" -m pipeline.skill_release --published "$published" --revision "$PWD"
fi
if ! hdfs dfs -test -e "$parent/$version/manifest.json"; then
    stage="$parent/.skills-$(date +%s)-$$"
    hdfs dfs -put "$published/$version" "$stage"
    hdfs dfs -mv "$stage" "$parent/$version"
fi
common=(--master yarn --deploy-mode client --num-executors 2 --executor-cores 2 --executor-memory 2g
        --conf spark.executor.memoryOverhead=1g --conf spark.dynamicAllocation.enabled=false
        --conf spark.sql.adaptive.enabled=false --conf spark.sql.shuffle.partitions=12)
mkdir -p "$results"
if [[ ! -s "$results/fp.json" ]]; then
    spark-submit "${common[@]}" pipeline/fp_itemsets.py --input "$parent/$version/jobs.parquet" \
        --version "$version" --output "$results/fp.tmp.json" > "$results/fp-submit.log" 2>&1
    mv "$results/fp.tmp.json" "$results/fp.json"
fi
if [[ ! -s "$results/grouped/timings.json" ]]; then
    spark-submit "${common[@]}" --py-files pipeline/r4_score.py evaluation/round7_spark.py \
        --data "$parent/$version" --output "$results/grouped" --executors 2 --compare-grouped > "$results/grouped-submit.log" 2>&1
fi
