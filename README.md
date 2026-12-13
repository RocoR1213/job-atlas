# Job Atlas

**中国计算机招聘需求分析与岗位技能补足推荐**

Job Atlas 帮助求职者比较不同城市的招聘需求，了解企业通常要求哪些技能。输入学历、经验和已掌握的技能，系统会推荐一到两项补学内容，并列出补学后新符合要求的岗位。

数据来自 [JobRadar](https://github.com/lijiaqi-AI-Product-Manager/job_radar) 2026 年 11 月 20 日的招聘快照。系统对 359,100 条源记录进行跨来源去重和有效期筛选，得到 **314,996** 个当日可见岗位，其中 **41,305** 个与计算机相关。

## 快速启动

在 Windows x64 上安装 Python 3.12，解压 `Job-Atlas-源码.zip` 或克隆仓库。在包含 `start.py` 的目录打开 PowerShell，运行以下命令。

```powershell
py -3.12 -X utf8 start.py
```

首次运行需要联网安装依赖。启动后打开 [Job Atlas](http://127.0.0.1:28055/#market) 即可使用四个页面。源码包与 GitHub 仓库均内置[查询快照](snapshot/)，无需连接集群或另行下载数据。

原始数据集 `JobRadar-2026-11-20.zip` 单独提供。需要查看完整招聘正文或从源表开始处理数据时，请按[导入原始快照](docs/running.md#导入原始快照)操作。

[运行指南](docs/running.md) · [数据快照](docs/running.md#数据快照) · [集群作业](docs/running.md#集群作业)

## 主要功能

| 页面 | 功能 |
| --- | --- |
| [城市岗位地图](web/src/Market.vue) | 比较不同城市的岗位需求，查看校招、社招和实习岗位的学历流向 |
| [AI 需求专题](web/src/Ai.vue) | 从招聘原句中区分 AI 工具的使用场景、硬性要求和加分项 |
| [企业技能共现](web/src/AssociationRules.vue) | 查看哪些技能经常成对出现，比较双向置信度和提升度 |
| [岗位技能补足](web/src/Personal.vue) | 比较不同补学方案，查看各自独有和共同覆盖的岗位 |

## 技术栈

- **数据处理**　Python 3.12、PyArrow、Parquet、Hadoop HDFS、YARN、Spark SQL
- **机器学习与挖掘**　Spark ML、字符 N-gram、逻辑回归、FP-Growth
- **后端**　FastAPI、DuckDB、Uvicorn
- **前端**　Vue 3、ECharts、Vite

## 系统架构

```mermaid
flowchart TB
    source["JobRadar · SQLite"] -->|PyArrow 导入| lake[("HDFS · Parquet")]
    lake --> jobs["Spark on YARN<br/>去重、分类与条件抽取"]

    jobs --> batch["补足推荐<br/>分区精确计数"]
    jobs --> tables[("岗位与招聘原句")]
    jobs --> fp["技能共现<br/>FP-Growth"]

    batch -. 共用计分算法 .-> api["FastAPI · 查询与推荐"]
    tables --> snapshot[("内置查询快照")]
    fp -->|技能组合与规则| snapshot
    snapshot -->|DuckDB 查询| api
    api --> ui["Vue 3 · ECharts"]

    classDef data fill:#e8f1fc,stroke:#547eac,color:#163c63
    classDef compute fill:#e5f4ef,stroke:#438675,color:#164f45
    classDef service fill:#fef2dd,stroke:#bd8842,color:#704413
    class source,lake,tables,snapshot data
    class jobs,batch,fp compute
    class api,ui service
```

离线作业在华为云三节点 Hadoop 集群上运行，Spark 负责数据处理和批量计分。用户调整求职条件时，FastAPI 通过 DuckDB 查询岗位快照，复用同一套计分算法实时计算推荐结果。

## 代码目录

```text
job-atlas/
├── start.py                  安装依赖、构建页面并启动服务
├── snapshot/                 网站查询表、招聘摘录与技能共现结果
├── pipeline/                 数据处理、模型训练与推荐算法
│   ├── import_snapshot.py    导入 SQLite 快照
│   ├── clean_jobs.py         岗位清洗与去重
│   ├── extract_conditions.py 抽取招聘条件，识别岗位方向
│   ├── skill_scoring.py      技能缺口编码与精确计数
│   ├── fp_itemsets.py        挖掘频繁技能组合
│   └── export_snapshot.py    从发布数据导出网站查询快照
├── api/                      FastAPI 接口与 DuckDB 查询
│   └── personal.py           求职条件筛选、方案排序与岗位回查
├── web/src/                  四个业务页面及图表组件
├── deploy/                   集群配置、作业提交与网站发布
└── docs/                     安装与运行指南
```
