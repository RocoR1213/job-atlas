#!/usr/bin/env bash
# 冻结发布表到 HDFS，管理节点从完整目录取回或重新激活指定版本。
set -euo pipefail
source /etc/profile.d/bigdata-course.sh
cd /srv/job-atlas/round5
snapshot=e238eba66ce6187eac5c
version=$snapshot-r5-v1
python=/opt/bigdata/venv/bin/python
root=$PWD/data/published
parent=/job-atlas/published/$snapshot
mkdir -p "$root"
exec 9>"$root/.publish-lock"
flock 9
stage=$(mktemp -d -p "$root" .export-XXXXXXXX)
hdfs dfs -mkdir -p "$parent"
if ! hdfs dfs -test -e "$parent/$version/manifest.json"; then
    local_version=$root/$version
    if [[ ! -d "$local_version" ]]; then
        upstream=/job-atlas/recommendations/$snapshot/run-z5aakM8y
        hdfs dfs -get "/job-atlas/clean/$snapshot/round2-v1" "$stage/clean"
        hdfs dfs -get "/job-atlas/conditions/$snapshot/round3-v1/job_conditions" "$stage/"
        hdfs dfs -get "$upstream" "$stage/recommendations"
        "$python" pipeline/publish_round5.py --clean "$stage/clean" --conditions "$stage" \
            --recommendations "$stage/recommendations" --batch "$stage/recommendations" \
            --audit /srv/job-atlas/round2/spark-audit.json --output "$stage/build"
        local_version=$stage/build/$version
    fi
    "$python" -c 'from pathlib import Path; import sys; from pipeline.publish_round5 import verify; verify(Path(sys.argv[1]),sys.argv[2])' "$local_version" "$version"
    remote_stage=$parent/$(basename "$stage")
    hdfs dfs -put "$local_version" "$remote_stage"
    hdfs dfs -mv "$remote_stage" "$parent/$version"
fi
if [[ ! -d "$root/$version" ]]; then
    hdfs dfs -get "$parent/$version" "$stage/$version"
    "$python" -c 'from pathlib import Path; import sys; from pipeline.publish_round5 import verify; verify(Path(sys.argv[1]),sys.argv[2])' "$stage/$version" "$version"
    mv "$stage/$version" "$root/$version"
fi
"$python" pipeline/publish_round5.py --output "$root" --activate-only --version "$version"
# 本次的临时导出只服务于这一版，HDFS 已保存完整发布表。
rm -r -- "$stage"
echo "$parent/$version"

