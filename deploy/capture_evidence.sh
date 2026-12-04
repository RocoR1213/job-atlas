#!/usr/bin/env bash
# 在 master 的独立 X11 显示器中打开正式网站和 Spark 历史界面。
set -euo pipefail
cd /srv/job-atlas/capture
export LANG=C.UTF-8
export CHROME_PATH=/opt/job-atlas-capture/chrome-linux64/chrome
# 截图专用浏览器使用中文页面，不弹出翻译提示。
export ATLAS_BROWSER_PROFILE=/srv/job-atlas/capture/browser-profile
mkdir -p "$ATLAS_BROWSER_PROFILE/Default"
printf '%s\n' '{"translate":{"enabled":false},"intl":{"accept_languages":"zh-CN,zh,en","selected_languages":"zh-CN,zh,en"},"translate_blocked_languages":["zh-CN","zh","en"],"translate_site_blacklist":["127.0.0.1","master"]}' > "$ATLAS_BROWSER_PROFILE/Default/Preferences"
export ATLAS_URL=http://127.0.0.1:8055
export ATLAS_HISTORY=http://master:18080
if [[ $# == 0 ]]; then set -- poolPhotos; fi
xvfb-run -a -s '-screen 0 1600x1360x24 -nolisten tcp' \
    /opt/job-atlas-capture/node-v24.22.3-linux-x64/bin/node evaluation/accept_round6.mjs --capture "$@"
python3 evaluation/record_capture.py "$@"
