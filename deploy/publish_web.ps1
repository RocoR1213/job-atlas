# 构建业务页面，用同一发布目录提供页面与 API。
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
Push-Location $repo
$bundle = Join-Path ([IO.Path]::GetTempPath()) ("job-atlas-web-" + [guid]::NewGuid() + ".tgz")
try {
    & .\.tools\node-v24.22.3-win-x64\node.exe web/node_modules/vite/bin/vite.js build web
    if ($LASTEXITCODE) { throw '前端构建失败' }
    tar.exe -czf $bundle api/main.py api/models.py api/personal.py api/store.py api/geo api/association_data pipeline/skill_scoring.py web/dist
    if ($LASTEXITCODE) { throw '构建包生成失败' }
    $name = (Get-FileHash -Algorithm SHA256 -LiteralPath $bundle).Hash.Substring(0,12).ToLower()
    scp -q $bundle "bigdata-master:/srv/job-atlas/web-$name.tgz"
    if ($LASTEXITCODE) { throw '构建包上传失败' }
    $commands = @'
set -eu
cd /srv/job-atlas
dest=/srv/job-atlas/web-releases/VERSION
mkdir -p "$dest"
tar -xzf web-VERSION.tgz -C "$dest"
ln -sfn "$dest" web-current.next
mv -Tf web-current.next web-current
mkdir -p /etc/systemd/system/job-atlas-api.service.d
printf '%s\n' '[Service]' 'WorkingDirectory=/srv/job-atlas/web-current' 'Environment=JOB_ATLAS_PUBLISHED=/srv/job-atlas/round5/data/published' > /etc/systemd/system/job-atlas-api.service.d/web.conf
systemctl daemon-reload
systemctl restart job-atlas-api
curl --retry 8 --retry-connrefused --retry-delay 1 -fsS http://127.0.0.1:8055/api/options -o /dev/null
curl -fsS http://127.0.0.1:8055/ -o /dev/null
echo "$dest"
'@
    $scriptBytes = [Text.Encoding]::UTF8.GetBytes($commands.Replace('VERSION',$name).Replace("`r",''))
    $encoded = [Convert]::ToBase64String($scriptBytes)
    ssh bigdata-master "echo $encoded | base64 -d | bash"
    if ($LASTEXITCODE) { throw '管理节点发布失败' }
} finally {
    Pop-Location
    if (Test-Path -LiteralPath $bundle) { Remove-Item -LiteralPath $bundle }
}
