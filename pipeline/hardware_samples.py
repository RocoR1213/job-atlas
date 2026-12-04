"""从冻结的企业划分建立硬件负例实验的训练、开发和留出清单。"""
import argparse
from pathlib import Path

import duckdb

from .r3_rules import DIRECTIONS
from .skill_revision import ROOT, VERSION

NEGATIVE = "财务审计 人力 教师 法务 市场 采购供应链 销售 门店运营 工艺/设备 机械/电气 生产 质量 行政 酒店运营 医药研发 临床医学".split()


def build(output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as db:
        db.read_parquet(str(ROOT/"data/published"/VERSION/"jobs.parquet")).create_view("jobs")
        db.read_parquet(str(ROOT/"报告材料/第3轮/split.parquet")).create_view("folds")
        db.execute("""create temp table pool as select j.canonical_job_id,j.company_id,j.subcategory,
            f.template_id,f.fold,f.label,case when j.subcategory in (select unnest(?)) then '计算机'
            when j.subcategory in (select unnest(?)) then '其他' when j.subcategory='芯片/硬件' then '芯片硬件' end stratum,
            sha256(j.canonical_job_id) ord from jobs j join folds f using(canonical_job_id)
            where f.eligible and j.is_visible and j.has_text""",[list(DIRECTIONS),NEGATIVE])
        # 保持正负各 2,200 条，新增硬件模板和原训练模板隔离。
        db.execute("""create temp table assignments as select canonical_job_id,fold,'训练' as panel,cast(label as integer) as label,
            company_id,template_id,subcategory from pool where fold='train' and label is not null
            qualify row_number() over(partition by label order by ord)<=case when label=1 then 2200 else 1800 end""")
        db.execute("""insert into assignments with unique_text as (
            select * from pool where fold='train' and stratum='芯片硬件'
            and template_id not in (select template_id from pool where fold='train' and label is not null)
            qualify row_number() over(partition by template_id order by ord)=1),
            firms as (select *,row_number() over(partition by company_id order by ord) firm_rank from unique_text)
            select canonical_job_id,fold,'训练',0,company_id,template_id,subcategory from firms
            order by firm_rank,ord limit 400""")
        db.execute("""insert into assignments select canonical_job_id,fold,'常规',label,company_id,template_id,subcategory
            from pool where fold='dev' and label is not null""")
        # 常规盲测和硬件盲测完全重放上版的模板、企业、分层抽样顺序。
        db.execute("""insert into assignments with unique_text as (
            select * from pool where fold in ('dev','blind') and stratum is not null
            qualify row_number() over(partition by fold,template_id order by ord)=1),
            firms as (select * from unique_text qualify row_number() over(partition by fold,stratum,company_id order by ord)<=30),
            selected as (select * from firms qualify row_number() over(partition by fold,stratum order by ord)<=400)
            select canonical_job_id,fold,case when stratum='芯片硬件' then '硬件' else '常规' end,
            (stratum='计算机')::int,company_id,template_id,subcategory from selected where fold='blind' or stratum='芯片硬件'""")
        db.execute("""insert into assignments with unique_text as (
            select * from pool where fold in ('dev','blind') and subcategory='嵌入式'
            qualify row_number() over(partition by fold,template_id order by ord)=1)
            select canonical_job_id,fold,'嵌入式',1,company_id,template_id,subcategory from unique_text
            qualify row_number() over(partition by fold,company_id order by ord)<=30""")
        db.sql("from assignments order by fold,panel,canonical_job_id").write_parquet(str(output),compression="zstd")
        print(db.sql("select fold,panel,label,count(*) n from assignments group by all order by 1,2,3").fetchall())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,default=ROOT/"报告材料/岗位池升级/样本分组.parquet")
    build(p.parse_args().output)
