"""按学生能提供的最长实习时间更新发布版的时间条件与固定校招画像。"""
import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .pool_release import VERSION as BASE
from .publish_round5 import TABLES, dump, read, verify
from .r3_rules import internship_term
from .skill_release import rebuild_fixed
from .skill_revision import ROOT, SNAP

VERSION = SNAP + "-availability-v1"


def build(root):
    source, target = root / BASE, root / VERSION
    if target.is_dir():
        verify(target, VERSION)
        return target
    meta = read(source / "manifest.json")
    meta.update(version=VERSION, inputs=[BASE], max_availability=True, association_version=BASE)
    with TemporaryDirectory(dir=root) as tmp, duckdb.connect(config={"threads": 2}) as db:
        stage = Path(tmp) / VERSION
        stage.mkdir()
        for table in set(TABLES) - {"jobs", "profile_jobs", "batch_scores", "rules"}:
            os.link(source / (table+".parquet"), stage / (table+".parquet"))
        db.read_parquet(str(source/"jobs.parquet")).create_view("previous")
        rows = db.sql("""select canonical_job_id,gates,gate_terms from previous
            where list_contains(list_transform(gate_terms,g->g.kind),'实习时长')""").to_arrow_table().to_pylist()
        changed = []
        for row in rows:
            modified = False
            for gate, term in zip(row["gates"], row["gate_terms"], strict=True):
                if term["kind"] != "实习时长":
                    continue
                unit, lower, upper = internship_term(term["word"])
                if (unit, lower, upper) != (term["unit"], term["lo"], term["hi"]):
                    gate.update(unit=unit, lower=lower, upper=upper)
                    term.update(unit=unit, lo=lower, hi=upper)
                    modified = True
            if modified:
                changed.append(row)
        schema = pq.read_schema(source/"jobs.parquet")
        fields = pa.schema([schema.field(k) for k in ("canonical_job_id","gates","gate_terms")])
        db.register("updates", pa.Table.from_pylist(changed, schema=fields))
        db.sql("""select j.* replace(coalesce(u.gates,j.gates) as gates,coalesce(u.gate_terms,j.gate_terms) as gate_terms)
            from previous j left join updates u using(canonical_job_id)""").write_parquet(str(stage/"jobs.parquet"), compression="zstd")
        db.read_parquet(str(stage/"jobs.parquet")).create_view("jobs")
        db.read_parquet(str(source/"profile_jobs.parquet")).create_view("old_profile")
        # 校招公告也可能包含实习要求，固定画像与自由查询沿用同一口径。
        affected = db.sql("""select j.* from jobs j semi join old_profile p on j.canonical_job_id=p.id
            where list_contains(list_transform(gate_terms,g->g.kind),'实习时长')""").to_arrow_table().to_pylist()
        rebuild_fixed(db, source, stage, meta, affected)
        meta["reparsed_duration_jobs"] = len(changed)
        dump(stage/"manifest.json", meta)
        verify(stage, VERSION)
        stage.rename(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", type=Path, default=ROOT/"data/published")
    print(build(parser.parse_args().published))
