"""按企业分组，跨组共享的非空模板退出训练与抽样，保留在岗位产物。"""
import argparse
from pathlib import Path
import duckdb
from job_rules import DIRECTIONS

def prepare(clean, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    db=duckdb.connect()
    db.read_parquet(str(clean/"canonical_job/*.parquet")).create_view("jobs")
    # 企业按固定哈希分组，跨组出现的同文模板不进入训练集。
    db.execute("""create temp table assigned as
        select canonical_job_id,company_id,is_visible,subcategory,has_text,
        case when not has_text then 'empty:'||canonical_job_id else sha256(to_json([
            regexp_replace(coalesce(description,''),'\\s+','','g'),regexp_replace(coalesce(requirements,''),'\\s+','','g')])) end template_id,
        case when md5_number_lower(company_id::varchar)%10 < 6 then 'train'
        when md5_number_lower(company_id::varchar)%10 < 8 then 'dev' else 'reserved' end fold
        from jobs""")
    db.execute("""create temp table pool as select *,min(fold) over(partition by template_id)=
              max(fold) over(partition by template_id) as eligible from assigned""")
    db.execute("""create temp table weak as with labels as (select *, case when subcategory in(select unnest(?))
              then 1 else 0 end as label from pool where eligible and is_visible and has_text and
              subcategory in(select unnest(?)) and fold in ('train','dev')),
              templates as (select * from labels qualify row_number() over(partition by template_id order by md5(canonical_job_id))=1),
              firms as (select * from templates qualify row_number() over(partition by fold,label,company_id order by md5(canonical_job_id))<=30)
              select canonical_job_id,label from firms qualify row_number() over(partition by fold,label order by md5(canonical_job_id))<=
              case when fold='train' then 2200 else 400 end""",
              [list(DIRECTIONS),list(DIRECTIONS)+"财务审计 人力 教师 法务 市场 采购供应链 销售 门店运营 工艺/设备 机械/电气 生产 质量 行政 酒店运营 医药研发 临床医学".split()])
    db.sql("select p.canonical_job_id,p.company_id,p.template_id,p.fold,p.eligible,w.label from pool p left join weak w using(canonical_job_id)").to_parquet(str(dest),compression="zstd")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("clean","dest"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args();prepare(a.clean,a.dest)

