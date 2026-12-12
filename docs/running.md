# Job Atlas 运行指南

[返回项目首页](../README.md) · [数据准备](#数据准备) · [本地运行](#本地运行) · [集群作业](#集群作业)

已有发布数据时，完成前两节即可浏览四个页面。要从原始快照生成数据，请继续阅读集群作业部分。下文的 PowerShell 命令均在仓库根目录执行。

## 数据准备

网站读取发布后的 Parquet 表和 FP-Growth 结果。以 2026 年 11 月 20 日快照为例，文件布局如下。

| 路径 | 用途 |
| --- | --- |
| `data/published/CURRENT` | 当前发布目录名，现用 `e238eba66ce6187eac5c-availability-v1` |
| `data/published/<版本>/` | `manifest.json` 及其中列出的 Parquet 表 |
| `api/association_data/<关联版本>.json` | FP-Growth 输出。现用版只更新实习门槛，沿用 `e238eba66ce6187eac5c-pool-v3-e1.json` |

将发布表放在其他目录时，设置环境变量 `JOB_ATLAS_PUBLISHED`，指向包含 `CURRENT` 的目录。

## 本地运行

### 安装依赖并构建前端

以下命令使用 Windows x64 和 Python 3.12。`web/setup_node.py` 会将 Node.js 24.22.3 安装到项目内的 `.tools/`。

```powershell
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -i https://repo.huaweicloud.com/repository/pypi/simple -r pipeline/requirements-compute.txt -r pipeline/requirements-query.txt
& $python -X utf8 web/setup_node.py
$nodeDir = (Resolve-Path '.tools/node-v24.22.3-win-x64').Path
$env:Path = "$nodeDir;$env:Path"
$env:npm_config_cache = Join-Path $PWD '.tools/npm-cache'
npm.cmd --prefix web ci --no-fund --no-audit
npm.cmd --prefix web run build
node web/check.mjs
```

### 启动网站

```powershell
.\.venv\Scripts\python.exe -X utf8 -m uvicorn api.main:app --host 127.0.0.1 --port 28055
```

打开[城市岗位地图](http://127.0.0.1:28055/#market)、[AI 需求专题](http://127.0.0.1:28055/#ai)、[企业技能共现](http://127.0.0.1:28055/#associations)或[岗位技能补足](http://127.0.0.1:28055/#personal)。

<details>
<summary>前端开发、浏览器检查与 SSH 转发</summary>

在第二个 PowerShell 窗口连接本地 API 并启动 Vite。

```powershell
$env:Path = (Resolve-Path '.tools/node-v24.22.3-win-x64').Path + ';' + $env:Path
$env:JOB_ATLAS_API = 'http://127.0.0.1:28055'
npm.cmd --prefix web run dev
```

已有网站运行时，用 `node web/check_pages.mjs` 检查四个页面。`ATLAS_URL` 可指定服务地址，`CHROME_PATH` 可指定浏览器路径。

如果网站已部署在 master，且本机已配置 SSH 别名 `bigdata-master`，可通过端口转发访问。请先释放本地 28055 端口。

```powershell
ssh -N -L 127.0.0.1:28055:127.0.0.1:8055 bigdata-master
```

</details>

## 集群作业

已有发布数据时可以跳过本节。以下步骤用于从 JobRadar 原始快照构建网站所需的岗位表和技能共现结果。

### 导入快照

在 Windows 上运行以下命令。将 `--archive` 改为本机的快照文件路径。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pipeline.import_snapshot run --archive '..\数据快照\JobRadar-2026-11-20.zip'
```

六张源表导出到 `data/raw/e238eba66ce6187eac5c/`，AI 相关原句保存在 `data/screening/`。将源码目录和 `data/raw/` 复制到集群 master，保留目录结构。

### 生成岗位表

在 master 的项目根目录执行以下 Bash 命令。脚本从 `/etc/profile.d/bigdata-course.sh` 加载 Hadoop 和 Spark 环境，使用 `/opt/bigdata/venv/bin/python` 处理本地数据。集群节点配置见 [configure_node.py](../deploy/configure_node.py)。

```bash
set -e
bash deploy/run_cleaning.sh
bash deploy/run_extraction.sh
recommendations=$(bash deploy/run_recommendation.sh)
bash deploy/run_publish.sh "$recommendations"
```

清洗作业将原始表上传至 HDFS，抽取作业从规范岗位生成企业分组并训练分类器。批量推荐作业输出本批次的 HDFS 目录，发布脚本据此读取岗位、技能组合和方案得分。发布目录默认是 `/srv/job-atlas/round5/data/published`，可用 `JOB_ATLAS_PUBLISHED` 指定其他目录。

### 更新技能与岗位池

```bash
bash deploy/run_skill_release.sh build skills
bash deploy/run_hardware_model.sh
bash deploy/run_skill_release.sh build pool
bash deploy/run_skill_release.sh build availability
```

第一步更新技能组。第二步加入芯片和硬件类负样本，训练岗位分类器。第三步依据模型得分和技术职能原句补入计算机岗位，并用 FP-Growth 生成共现数据。最后一步更新实习门槛，沿用上一步的共现结果。

### 连接网站

本地运行时，复制最终版本目录及 `api/association_data/` 下对应的 JSON 文件，按[数据准备](#数据准备)设置 `CURRENT`。启动网站前确认其中的版本名与目录名一致。

在原有云端环境发布时，先将 master 生成的共现文件同步到本机 `api/association_data/`。在本机执行 [publish_web.ps1](../deploy/publish_web.ps1) 上传页面和接口，再在 master 执行 `bash deploy/run_skill_release.sh activate availability` 切换网站使用的数据版本。
