"""为岗位补识别准备正负样本，加入容易与软件开发混淆的硬件岗位。"""
import argparse
from pathlib import Path

import duckdb


def build(jobs, split, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as db:
        db.read_parquet(str(jobs)).create_view("jobs")
        db.read_parquet(str(split)).create_view("folds")
        db.execute("""create temp table pool as
            select j.canonical_job_id, j.company_id, j.subcategory, f.template_id, f.label,
                   sha256(j.canonical_job_id) as ord
            from jobs j join folds f using(canonical_job_id)
            where f.fold='train' and f.eligible and j.is_visible and j.has_text""")
        # 先按模板去重，再轮流从各企业取样，避免一家企业的相似招聘文案占满负例。
        db.sql("""with general as (
                select canonical_job_id, cast(label as integer) as label
                from pool where label is not null
                qualify row_number() over(partition by label order by ord)
                    <= case when label=1 then 2200 else 1800 end
            ), unique_text as (
                select * from pool where subcategory='芯片/硬件'
                and template_id not in (select template_id from pool where label is not null)
                qualify row_number() over(partition by template_id order by ord)=1
            ), chips as (
                select canonical_job_id, 0 as label from unique_text
                order by row_number() over(partition by company_id order by ord), ord limit 400
            )
            select * from general union all select * from chips order by canonical_job_id
        """).write_parquet(str(output), compression="zstd")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("jobs", "split", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.jobs, args.split, args.output)
