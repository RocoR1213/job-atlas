"""生成 Parquet 基础发布版，原子切换当前版本。"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory, NamedTemporaryFile
from time import perf_counter

import duckdb
import pyarrow as pa
from .job_rules import analyze, compile_ai, gates, DIRECTIONS


ROOT = Path(__file__).resolve().parents[1]
SNAP = "e238eba66ce6187eac5c"
VERSION = SNAP+"-r5-v1"
TABLES = ("jobs","sources","locations","geo","regions","ai_terms","profile_jobs","rules",
          "event_daily","collection_daily","region_counts","job_direction","batch_scores")
CODE = Path(__file__).parent


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path, value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")


def verify(path, version):
    manifest = read(path/"manifest.json")
    if manifest["version"] != version:
        raise ValueError("发布目录与清单版本不一致")
    # 指针只在所有表均存在、行数与清单一致后切换。
    with duckdb.connect() as db:
        for name in TABLES:
            actual = db.read_parquet(str(path/(name+".parquet"))).count("*").fetchone()[0]
            if actual != manifest["rows"][name]: raise ValueError(f"{name} 行数不一致")
        for table,key in (("jobs","canonical_job_id"),("sources","id")):
            file=str(path/(table+".parquet"))
            unique=db.execute(f"select count(distinct {key}) from read_parquet(?)",[file]).fetchone()[0]
            if unique!=manifest["rows"][table]: raise ValueError(f"{table} 主键不唯一")


def switch(root, version):
    with NamedTemporaryFile(dir=root, delete=False, mode="w",encoding="utf-8") as f:
        f.write(version)
    os.replace(f.name,root/"CURRENT")


def activate(root, version):
    verify(root/version,version)
    switch(root,version)


def build(args, path):
    start = perf_counter()
    db = duckdb.connect(config={"threads":2})
    clean, cond, rec = args.clean,args.conditions,args.recommendations
    for name, parent in [(n,clean) for n in ("canonical_job","job_source","job_location","job_direction","event_daily","collection_daily","region_counts")] + [
        ("job_conditions",cond),("profile_jobs",rec),("rules",rec),("batch_scores",rec)]:
        db.read_parquet(str(parent/name/"*.parquet")).create_view(name)
    counts = {}
    def export(name, sql):
        dest = str(path/(name+".parquet"))
        db.sql(sql).write_parquet(dest,compression="zstd")
        counts[name] = db.read_parquet(dest).count("*").fetchone()[0]

    # 沿用批量推荐对基础能力与优先章节的修正，同时保留重解析后的全部证据与门槛。
    corrected = db.sql("""select c.*, j.title,j.department,j.description,j.requirements,j.degree_min
        from job_conditions c join canonical_job j using(canonical_job_id)
        where regexp_matches(j.requirements,'数据库基本原理|算法[与和]?数据结构')""").to_arrow_table()
    cols = ["canonical_job_id","degree_status","degree_values","degree_preferred","hard_groups","preferred_skills","hard_status","ai_level","evidence","gates"]
    schema = pa.schema([corrected.schema.field(k) for k in cols])
    rows = []
    ai = compile_ai(CODE/"ai_terms.json")
    for raw in corrected.to_pylist():
        res = analyze(raw,ai,extended=True)
        gate_rows = [dict(zip(("kind","relation","unit","lower","upper","evidence_index"),g)) for g in gates(res[-1])]
        rows.append(dict(zip(cols,[raw["canonical_job_id"],*res[2:],gate_rows])))
    db.register("revision",pa.Table.from_pylist(rows,schema=schema))
    fields = ", ".join(f"coalesce(r.{k},c.{k}) as {k}" for k in cols[1:])
    db.sql(f"""create view enriched as select j.*,c.origin,c.directions,c.model_score,c.grad_year_source,{fields}
        from canonical_job j join job_conditions c using(canonical_job_id) left join revision r using(canonical_job_id)""")
    export("jobs","""select *,list_transform(gates,g->struct_pack(kind:=g.kind,relation:=g.relation,unit:=g.unit,
        lo:=g.lower,hi:=g.upper,word:=evidence[g.evidence_index+1].values[1])) as gate_terms from enriched""")
    export("sources","from job_source")
    export("locations","from job_location")
    export("geo","""select distinct l.canonical_job_id,province_code,province_name,city_code,city_name
        from job_location l join job_source s on s.id=l.source_record_id where s.is_visible""")
    db.read_csv(str(CODE/"geo/places-v1.csv"),all_varchar=True).create_view("places")
    export("regions","select distinct province_code,province_name,city_code,city_name from places where province_code is not null")
    # 提及角色取证据关系，品牌按词表归一；无品牌的原句单列。
    rules = [(r["name"],re.compile(r["pattern"],re.I)) for r in ai[1] if r["kind"]=="工具名"]
    terms = []
    for jid,level,e in db.execute("""select canonical_job_id,ai_level,e from enriched,unnest(evidence) t(e)
        where e.kind='AI'""").fetchall():
        brands = {("Copilot" if "Copilot" in name else name) for name,rx in rules for v in e["values"] if rx.fullmatch(v)}
        for brand in sorted(brands or {"未点名工具"}):
            strength,role = e["relation"].split("·",1)
            terms.append(dict(id=jid,strength=strength,role=role,tool=brand,field=e["field"],start=e["start"],end=e["end"],quote=e["quote"]))
    db.register("terms",pa.Table.from_pylist(terms))
    export("ai_terms","from terms")
    for table in ("profile_jobs","rules","event_daily","collection_daily","region_counts","job_direction"):
        export(table,f"from {table}")
    export("batch_scores", "from batch_scores")
    profile = read(rec / "batch_profile.json")
    ids = db.sql("select count(distinct canonical_job_id),count(distinct snapshot_id),min(snapshot_id) from enriched").fetchone()
    for out,src in (("jobs","canonical_job"),("sources","job_source"),("locations","job_location"),("job_direction","job_direction"),
                    ("event_daily","event_daily"),("collection_daily","collection_daily"),("region_counts","region_counts")):
        if counts[out] != db.table(src).count("*").fetchone()[0]:
            raise ValueError(f"{out} 与上游表行数不一致")
    if ids != (counts["jobs"],1,SNAP) or db.sql("select count(*) from job_conditions").fetchone()[0]!=counts["jobs"]:
        raise ValueError("岗位主键或条件表覆盖不一致")
    if profile["snapshot"] != SNAP:
        raise ValueError("批量计分与岗位快照不一致")
    db.close()
    hashes = {f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (
        CODE/"job_rules.py",CODE/"skill_scoring.py",CODE/"skills-v1.json", CODE/"geo/places-v1.csv",CODE/"publish_data.py")}
    dump(path/"manifest.json",dict(version=args.version,snapshot=SNAP,date="2026-11-20",rows=counts,
         seconds=round(perf_counter()-start,3),inputs=["round2-v1","round3-v1","round4-v1"],model="round3-v1/direction_model",
         geo_version="places-v1",boundary_version=read(ROOT/"api/geo/manifest.json")["version"],directions=list(DIRECTIONS),vocab=read(CODE/"skills-v1.json"),
         batch_profile=profile,code_sha256=hashes))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    data=ROOT/"data"
    p.add_argument("--output",type=Path,default=data/"published")
    p.add_argument("--version",default=VERSION)
    p.add_argument("--activate-only",action="store_true")
    p.add_argument("--clean",type=Path,default=data/"clean"/SNAP/"round2-v1")
    p.add_argument("--conditions",type=Path,default=data/"conditions"/SNAP/"round3-v1")
    p.add_argument("--recommendations",type=Path,default=data/"recommendations"/SNAP/"round4-v1")
    a=p.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+",a.version): p.error("版本号格式不正确")
    a.output.mkdir(parents=True,exist_ok=True)
    target=a.output/a.version
    if not a.activate_only and not target.exists():
        with TemporaryDirectory(dir=a.output) as tmp:
            stage=Path(tmp)/a.version
            stage.mkdir()
            build(a,stage)
            verify(stage,a.version)
            stage.rename(target)
        switch(a.output,a.version)
    else:
        activate(a.output,a.version)
    print(target)


if __name__=="__main__":
    main()
