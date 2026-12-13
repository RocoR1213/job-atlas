# Job Atlas 运行指南

[项目首页](../README.md) · [本地运行](#本地运行) · [数据快照](#数据快照) · [集群作业](#集群作业)

## 本地运行

在 Windows x64 上安装 Python 3.12，解压源码包或克隆仓库。在包含 `start.py` 的目录打开 PowerShell，执行以下命令。

```powershell
py -3.12 -X utf8 start.py
```

首次启动会创建 `.venv/`，通过华为云镜像安装 Python 依赖、Node.js 24.22.3 和前端依赖，再用 Vite 构建页面。程序从本地读取岗位快照，启动后可直接访问四个页面。

[城市岗位地图](http://127.0.0.1:28055/#market) · [AI 需求专题](http://127.0.0.1:28055/#ai) · [企业技能共现](http://127.0.0.1:28055/#associations) · [岗位技能补足](http://127.0.0.1:28055/#personal)

按 `Ctrl+C` 停止服务。再次运行同一条命令即可启动。当前端文件和依赖清单没有变化时，程序复用已有环境和构建结果。

| 场景 | 命令 |
| --- | --- |
| 使用其他端口 | `py -3.12 -X utf8 start.py --port 8080` |
| 只安装依赖并构建页面 | `py -3.12 -X utf8 start.py --prepare-only` |

<details>
<summary>前端开发、浏览器检查与 SSH 转发</summary>

保持本地服务运行，在第二个 PowerShell 窗口启动 Vite。开发服务器会把 API 请求转发到本地 28055 端口。

```powershell
$env:Path = (Resolve-Path '.tools/node-v24.22.3-win-x64').Path + ';' + $env:Path
$env:JOB_ATLAS_API = 'http://127.0.0.1:28055'
npm.cmd --prefix web run dev
```

使用 `node web/check.mjs` 检查构建产物，使用 `node web/check_pages.mjs` 在 Chrome 中检查四个页面。可通过 `ATLAS_URL` 指定服务地址，通过 `CHROME_PATH` 指定浏览器路径。

若网站已部署在 master，且本机已配置 SSH 别名 `bigdata-master`，也可以先停止本地服务，再通过端口转发访问集群上的网站。

```powershell
ssh -N -L 127.0.0.1:28055:127.0.0.1:8055 bigdata-master
```

</details>

## 数据快照

项目采用 [JobRadar](https://github.com/lijiaqi-AI-Product-Manager/job_radar) 2026 年 11 月 20 日的招聘数据。网站使用的查询版本为 `e238eba66ce6187eac5c-availability-v1`。

| 文件 | 内容 | 使用场景 |
| --- | --- | --- |
| `Job-Atlas-源码.zip` | 与 GitHub 仓库同版本的源码、运行文档和 `snapshot/` 查询快照 | 直接运行四个页面，查询岗位和招聘摘录，计算技能补足收益 |
| `JobRadar-2026-11-20.zip` | 单独提供的原始 SQLite 数据集 | 查看完整招聘正文，或从源表开始清洗数据、训练模型 |

### 网站如何读取数据

`snapshot/CURRENT` 指向版本目录。目录中的六张 Parquet 表覆盖岗位、招聘来源、原始地点、规范地区映射、行政区划和 AI 工具用法。`associations.json` 保存 FP-Growth 挖掘的技能组合与有向规则。个人推荐由接口根据用户条件实时计算。

岗位详情展示命中条件附近的短摘录和原招聘链接。查看完整正文时，按 [JobRadar 数据使用说明](https://github.com/lijiaqi-AI-Product-Manager/job_radar/blob/main/COMPLIANCE.md) 在本机导入原始快照。

### 导入原始快照

此步骤可选。将原始 ZIP 放在项目目录旁，保留压缩格式。解压源码包或克隆仓库后，目录结构如下。

```text
工作目录/
├── JobRadar-2026-11-20.zip
└── job-atlas/
    ├── start.py
    ├── snapshot/
    └── pipeline/
```

在 `job-atlas/` 中打开 PowerShell。若已启动过网站，可直接执行第二条命令。

```powershell
py -3.12 -X utf8 start.py --prepare-only
.\.venv\Scripts\python.exe -X utf8 -m pipeline.import_snapshot run --archive "..\JobRadar-2026-11-20.zip"
```

数据集存放在其他目录时，将 `--archive` 后的路径替换为实际路径即可。导入程序将六张源表写入 `data/raw/e238eba66ce6187eac5c/`，将 AI 相关原句写入 `data/screening/`。再次打开岗位详情时，接口会按代表记录 ID 从 `job_text` 读取岗位职责和任职要求。

### 切换数据版本

API 依次选用环境变量 `JOB_ATLAS_PUBLISHED` 指定的目录、包含 `CURRENT` 的 `data/published/`、内置的 `snapshot/`。切换目录后重启服务。要在已有发布数据的机器上查看内置快照，可在启动前执行以下命令。

```powershell
$env:JOB_ATLAS_PUBLISHED = (Resolve-Path '.\snapshot').Path
```

## 集群作业

需要重新清洗岗位、训练模型或挖掘技能组合时，先[导入原始快照](#导入原始快照)，再把项目源码和 `data/raw/` 复制到集群 master，保留目录结构。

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

完整发布版的 `CURRENT` 指向包含 `manifest.json` 和 Parquet 表的版本目录。网站从 `api/association_data/` 读取对应的共现结果。当前版本沿用上一版岗位池的 `e238eba66ce6187eac5c-pool-v3-e1.json`。

在原有云端环境发布时，先将 master 生成的共现文件同步到本机 `api/association_data/`。在本机执行 [publish_web.ps1](../deploy/publish_web.ps1) 上传页面和接口，再在 master 执行 `bash deploy/run_skill_release.sh activate availability` 切换数据版本。

### 导出查询快照

完整发布版就绪后，在有权读取发布表和共现文件的机器上运行以下命令。示例使用项目内的 `data/published/` 和 `api/association_data/`。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pipeline.export_snapshot --output data/query-snapshot
```

导出程序按 `CURRENT` 选择版本，只保留网站使用的字段，截取原句并遮蔽常见联系方式。可用 `--published` 和 `--associations` 指定两个输入目录。将 `JOB_ATLAS_PUBLISHED` 指向导出目录即可使用该快照。
