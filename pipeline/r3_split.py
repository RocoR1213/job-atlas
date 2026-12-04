"""按企业分组，跨组共享的非空模板退出训练与抽样，保留在岗位产物。"""
import argparse
import json
from pathlib import Path
import duckdb
from r3_rules import DIRECTIONS

def prepare(clean, reviewed, dest):
    db=duckdb.connect()
    db.read_parquet(str(clean/"canonical_job/*.parquet")).create_view("jobs")
    seen={json.loads(s)["job_id"] for s in reviewed.read_text(encoding="utf-8").splitlines()}
    seen.update(["hotjob-crrc:6a9a8eddded00b8cb6903cb4","beisen-tayho:67303878-cb87-4635-800a-185867c8c2e1",
                 "beisen-transsion:8cb55326-45ff-4377-b52d-33bce1e9e9a3","beisen-transsion:b9224f2f-a189-4d10-942a-1f6b9b5295c4"])
    # 已读岗位及早期小试中的公司进入开发侧。盲测人员只领取原文。
    db.execute("""create temp table assigned as with known as (select company_id from jobs where
        canonical_job_id in(select unnest(?)) or title like '%J20252%' or title like '%J20051%' or title like '%J28422%'
        or canonical_job_id like '%e1970f04-e58e-4730-afc6-3766920e2fb9%' or canonical_job_id like '%6959cf855174e77272782587%')
        select canonical_job_id,company_id,is_visible,subcategory,has_text,
        case when not has_text then 'empty:'||canonical_job_id else sha256(to_json([
            regexp_replace(coalesce(description,''),'\\s+','','g'),regexp_replace(coalesce(requirements,''),'\\s+','','g')])) end template_id,
        case when company_id in(select company_id from known) then 'dev'
        when md5_number_lower(company_id::varchar)%10 < 6 then 'train'
        when md5_number_lower(company_id::varchar)%10 < 8 then 'dev' else 'blind' end fold
        from jobs""",[sorted(seen)])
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
    for name in ("clean","reviewed","dest"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args();prepare(a.clean,a.reviewed,a.dest)

