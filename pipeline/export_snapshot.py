"""从集群发布目录导出四个页面使用的查询快照。"""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from .publish_data import ROOT, dump, read, switch, verify

# 截取命中词附近的短句，原始起止位置仍用于回查。
EXCERPTS = r"""
    CREATE MACRO redact(s) AS regexp_replace(s,
        '(?i)[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|1[3-9]([ -]?[0-9]){9}|0[0-9]{2,3}[- ]?[0-9]{7,8}|(联系方式[:：]|联系人[:：]|联系我们|联系电话|微信号[:：]|(微信|QQ|电话|手机|邮箱)\s*[:：]|https?://|www\.).*',
        '…', 'g');
    CREATE MACRO clip(s, pos) AS
        IF(pos > 1, '…', '') || substr(s, pos, 98) || IF(pos + 97 < len(s), '…', '');
    CREATE MACRO centered(s, word) AS
        IF(len(s) <= 100, s, clip(s, greatest(1, least(instr(lower(s), lower(word)) - 40, len(s) - 97))));
    CREATE MACRO excerpt(s, word) AS centered(redact(s), word);
"""

# 只保留查询、计分和岗位回查所需的列。招聘正文留在原始数据库中。
QUERIES = {
    "jobs": """
        SELECT canonical_job_id, representative_id, company_id, company_name,
               redact(title) AS title, recruit_type, is_visible, has_text, origin,
               directions, grad_year_source, degree_status, degree_values,
               degree_preferred, hard_groups, preferred_skills, hard_status,
               ai_level, gate_terms,
               list_filter(
                   list_transform(evidence, e -> struct_update(e, quote := excerpt(e.quote, e.values[1]))),
                   e -> trim(e.quote) <> '…'
               ) AS evidence,
               IF(pool_evidence IS NULL, NULL,
                  struct_update(pool_evidence, quote := excerpt(pool_evidence.quote, ''))) AS pool_evidence
        FROM jobs ORDER BY canonical_job_id""",
    "sources": """
        SELECT id, canonical_job_id, company_name, recruit_type, url
        FROM sources ORDER BY canonical_job_id, id""",
    "locations": """
        SELECT canonical_job_id, source_record_id, raw_place
        FROM locations ORDER BY canonical_job_id, source_record_id, raw_place""",
    "geo": "FROM geo ORDER BY canonical_job_id, province_code, city_code",
    "regions": "FROM regions ORDER BY province_code, city_code",
    "ai_terms": """
        WITH matches AS (
            SELECT canonical_job_id AS id, e.field, e.start, e.quote
            FROM public_jobs, unnest(evidence) t(e) WHERE e.kind = 'AI'
        )
        SELECT a.* REPLACE (coalesce(m.quote, excerpt(a.quote, a.tool)) AS quote)
        FROM ai_terms a LEFT JOIN matches m USING (id, field, start)
        ORDER BY id, field, start, tool""",
}


def export(published, associations, output):
    version = (published / "CURRENT").read_text(encoding="utf-8").strip()
    if (output / version).exists():
        raise FileExistsError(f"{output / version} 已存在，请用 --output 指定新的导出目录")
    source = published / version
    verify(source, version)
    meta = read(source / "manifest.json")
    association = meta.get("association_version", version)
    result = read(associations / f"{association}.json")
    if result["version"] != association:
        raise ValueError("技能共现结果与岗位版本不匹配")

    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp, duckdb.connect() as db:
        stage = Path(temp) / version
        stage.mkdir()
        db.execute(EXCERPTS)
        for name, query in QUERIES.items():
            db.read_parquet(str(source / f"{name}.parquet")).create_view(name)
            path = stage / f"{name}.parquet"
            db.execute(f"COPY ({query}) TO ? (FORMAT PARQUET, COMPRESSION ZSTD, COMPRESSION_LEVEL 9)", [str(path)])
            table = db.read_parquet(str(path))
            if name == "jobs":
                table.create_view("public_jobs")
            count = table.count("*").fetchone()[0]
            if count != meta["rows"][name]:
                raise ValueError(f"{name} 导出行数不一致")
            print(f"{name}: {count:,} 行，{path.stat().st_size / 1024**2:.2f} MiB")
        manifest = {key: meta[key] for key in (
            "version", "snapshot", "date", "geo_version", "boundary_version",
            "directions", "vocab", "pool_model", "max_availability", "association_version"
        ) if key in meta}
        manifest["rows"] = {name: meta["rows"][name] for name in QUERIES}
        dump(stage / "manifest.json", manifest)
        dump(stage / "associations.json", {k: v for k, v in result.items() if k not in ("source", "application")})
        stage.rename(output / version)
    switch(output, version)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", type=Path, default=ROOT / "data/published")
    parser.add_argument("--associations", type=Path, default=ROOT / "api/association_data")
    parser.add_argument("--output", type=Path, default=ROOT / "snapshot")
    args = parser.parse_args()
    export(args.published, args.associations, args.output)
