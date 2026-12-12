"""招聘需求地图、AI 专题、技能共现和补足推荐查询接口。"""
import json
from pathlib import Path
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi import FastAPI, HTTPException
from .models import Query, RecommendationQuery
from .store import ROOT, session, rows, base, conditions, replay, ai_levels, skill_associations
from .personal import Personal, filter_personal, id_table

app=FastAPI(title="中国计算机招聘需求地图与岗位技能补足推荐",version="0.6")
GEO = Path(__file__).with_name("geo")
BOUNDARY = json.loads((GEO/"manifest.json").read_text(encoding="utf-8"))
app.mount("/api/boundaries/"+BOUNDARY["version"],StaticFiles(directory=GEO),name="boundaries")
TYPES={"campus":"校招","social":"社招","intern":"实习"}


def picked(db,q,meta):
    base(db,q,"all" if q.mode=="demand" else "cs")
    if q.mode=="demand":
        where,args=conditions(q)
        db.execute("create temp table selected as select id from base where "+where,args)
        unknown=("not has_text or ai_level='待核实'" if q.ai_level or q.tool else
                 "hard_status='待核实'" if q.skills else "false")
        db.execute("create temp view pending as select id from base where ("+unknown+") and id not in (from selected)")
    else:
        filter_personal(db, q)
        personal=Personal(db,q,meta)
        id_table(db,"selected",personal.select())
        id_table(db, "pending", personal.groups["pending"])


@app.get("/api/options")
def options(version:str|None=None):
    with session(version) as (meta,db):
        return dict(version=meta["version"],date=meta["date"],geo_version=meta["geo_version"],
            boundary_version=meta["boundary_version"] or BOUNDARY["version"],
            boundaries=[dict(code=a["code"],url=f"/api/boundaries/{BOUNDARY['version']}/{a['file']}",sha256=a["sha256"]) for a in BOUNDARY["assets"]],
            regions=rows(db,"from regions order by province_code,city_code"),
            directions=meta["directions"],types=TYPES,max_availability=meta.get("max_availability",False),scopes=["all","cs"] if meta.get("pool_model") else ["all","cs","cs_suspected"],
            degrees=["大专","本科","硕士","博士"],skills=meta["vocab"]["candidates"]+["数据库基本原理"],
            known_extra=["算法与数据结构"],tools=[r[0] for r in db.execute("select distinct tool from ai_terms order by tool").fetchall()])


@app.get("/api/skill-associations")
def associations(version:str|None=None):
    with session(version) as (meta, _):
        return skill_associations(meta["version"])


@app.post("/api/jobs")
def jobs(q:Query):
    with session(q.version,q.date) as (meta,db):
        picked(db,q,meta)
        total=db.sql("select count(*) from selected").fetchone()[0]
        items=rows(db,"""with page_jobs as (
            select id,title,company_name,recruit_type,directions,origin,degree_status,ai_level
            from base semi join selected using(id) order by id limit ? offset ?)
            select p.*, array(select distinct coalesce(city_name,province_name) as place from geo
                where canonical_job_id=p.id and coalesce(city_name,province_name) is not null order by place) as cities
            from page_jobs p order by id""",[q.size,(q.page-1)*q.size])
        return dict(version=meta["version"],date=meta["date"],total=total,page=q.page,items=items)


@app.get("/api/jobs/{job_id:path}")
def detail(job_id:str,version:str|None=None,date:str|None=None):
    with session(version,date) as (meta,db):
        data=rows(db,"select * exclude(gate_terms) from jobs where canonical_job_id=?",[job_id])
        if not data: raise HTTPException(404,"未找到规范岗位")
        job = data[0]
        # 查询快照仅含短摘录。导入同批原始数据后，按代表记录补齐岗位正文。
        texts = ROOT / "data/raw" / meta["snapshot"] / "job_text"
        if "description" not in job and texts.is_dir():
            body = rows(db, "select description, requirements from read_parquet(?) where job_id=?",
                        [str(texts / "*.parquet"), job["representative_id"]])
            if body:
                job.update(body[0])
        return dict(version=meta["version"],date=meta["date"],job=job,
                    sources=rows(db,"from sources where canonical_job_id=? order by id",[job_id]),
                    locations=rows(db,"from locations where canonical_job_id=? order by source_record_id,raw_place",[job_id]))


@app.post("/api/market")
def market(q:Query):
    with session(q.version,q.date) as (meta,db):
        picked(db,q,meta)
        code=q.level+"_code"; name=q.level+"_name"
        # 已选地区限制落图范围，多城岗位在同一个区域只保留一次。
        filters=[code+" is not null"]
        args=[]
        for regions in (q.regions,[q.area] if q.area else []):
            if regions:
                filters.append("(province_code in (select unnest(?)) or city_code in (select unnest(?)))")
                args.extend((regions,regions))
        db.execute(f"create temp table mapped as select distinct canonical_job_id id,{code} as code,{name} as name from geo where "+
                   " and ".join(filters),args)
        db.execute("""create temp view stats as select b.id,b.company_id,s.id is not null hit,p.id is not null pending
                    from base b left join selected s using(id) left join pending p using(id)""")
        local_share = q.mode == "demand" and bool((q.scope or "all") != "all" or q.types or
                                                  q.directions or q.skills or q.ai_level or q.tool)
        metrics = """count(s.id) as base,count(*) filter(where not s.pending) as decidable,
            count(*) filter(where s.pending) as pending,count(*) filter(where s.hit) as jobs,
            count(distinct s.company_id) filter(where s.hit) as companies"""
        total = rows(db, "select " + metrics + " from stats s")[0]
        total["denominator"] = total["base"]
        if local_share:
            # 地区过滤同时作用于分子和分母；全行业基数包含只有省级地点的岗位。
            population = "select count(*) from visible"
            if args:
                population += " semi join (select canonical_job_id id from geo where " + " and ".join(filters[1:]) + ") using(id)"
            total["denominator"] = db.execute(population, args).fetchone()[0]
        share = "local" if local_share else "area" if q.mode == "demand" else "base"

        def region_counts(mapping, params=()):
            if local_share:
                source = " join visible using(id) left join stats s using(id)"
                denominator = "count(*)"
            else:
                source = " join stats s using(id)"
                denominator = str(total["base"]) if share == "area" else "count(*)"
            return rows(db, "select code,name," + metrics + "," + denominator + " as denominator from " +
                        mapping + source + " group by code,name order by jobs desc,code", params)

        regions = region_counts("mapped")
        unmapped=db.sql("select count(*) from selected anti join mapped using(id)").fetchone()[0]
        query=replay(q,meta)
        for region in regions:region["query"]={**query,"area":region["code"]}
        if q.level=="city":
            cities=regions
        else:
            city_filter=filters.copy()
            city_filter[0]="city_code is not null"
            cities=region_counts("(select distinct canonical_job_id id,city_code as code,city_name as name from geo where " +
                                 " and ".join(city_filter) + ") m",args)
            for city in cities: city["query"]={**query,"area":city["code"],"level":"city"}
        # 三张图与地图共用同批已选岗位，每个技能在同一岗位中只计一次。
        dimensions = rows(db, """select recruit_type, case when degree_status='最低要求'
            then degree_values[1] else degree_status end as education, count(*) as jobs
            from base semi join selected using(id) group by all order by jobs desc""")
        skills = rows(db, """select skill,count(*) as jobs from (
            select unnest(list_distinct(list_transform(list_filter(hard_groups,g->len(g)=1),
            g->g[1]))) as skill from base semi join selected using(id)
            where hard_status='已解析硬组') group by skill order by jobs desc,skill limit 6""")
        mix=[]
        city_context=[]
        if q.compare_cities:
            # 每城先按岗位去重，再计算招聘类型与学历构成。
            part=filters.copy()
            part[0]="city_code in (select unnest(?))"
            mix=rows(db,"select code,recruit_type,case when degree_status='最低要求' then degree_values[1] else degree_status end as degree,"
                     "count(*) as jobs from base semi join selected using(id) join (select distinct city_code as code,"
                     "canonical_job_id id from geo where "+" and ".join(part)+") m using(id) group by all order by code,recruit_type,degree",
                     [q.compare_cities,*args])
            # 城市背景比例按同一招聘类型汇总全行业，不附加用户技能条件。
            types_clause="where recruit_type in (select unnest(?))" if q.types else ""
            city_context=rows(db,"select code,count(*) as all_jobs,count(*) filter(where origin in ('原标签','规则补回','模型识别')) as cs "
                "from visible join (select distinct canonical_job_id id,city_code as code from geo "
                "where city_code in (select unnest(?))) m using(id) "+types_clause+" group by code order by code",
                [q.compare_cities]+([q.types] if q.types else []))
            found={r["code"] for r in city_context}
            city_context.extend(dict(code=c,all_jobs=0,cs=0) for c in q.compare_cities if c not in found)
        return dict(version=meta["version"],date=meta["date"],total=total,unmapped=unmapped,dimensions=dimensions,top_skills=skills,city_context=city_context,city_mix=mix,
                    regions=regions,city_ranking=cities,share=share,query=query)


@app.post("/api/ai")
def ai(q:Query):
    with session(q.version,q.date) as (meta,db):
        base(db,q,"cs")
        strength=q.ai_level or "明确要求"
        levelq=q.model_copy(update={"ai_level":strength})
        skill_filter,args=conditions(q.model_copy(update={"ai_level":None,"tool":None}))
        db.execute("create temp table ai_base as select * from base where "+skill_filter,args)
        where,args=conditions(levelq.model_copy(update={"skills":[]}))
        db.execute("create temp table selected as select id from base where "+where,args)
        db.execute("""create temp view samples as select a.*,s.id is not null hit from ai_base a
                   left join selected s using(id)""")
        agg="""count(*) as base,count(*) filter(where hit) as jobs,count(*) filter(where has_text) as with_text,
            count(*) filter(where not has_text) as missing_text,count(*) filter(where ai_level='待核实') as pending,
            count(distinct company_id) filter(where hit) as companies"""
        total=rows(db,"select "+agg+" from samples")[0]
        city=bool(q.area or q.regions)
        grid=rows(db,("select null as direction,recruit_type,"+agg+" from samples group by recruit_type" if city else
               "select direction,recruit_type,"+agg+" from samples,unnest(case when len(directions)=0 then ['其他或未定'] else directions end) t(direction) group by direction,recruit_type"))
        lookup={(r["direction"],r["recruit_type"]):r for r in grid}
        directions=[None] if city else q.directions or (meta["directions"]+(["其他或未定"] if (q.scope or "cs")!="cs" else []))
        cells=[]
        for d in directions:
            for t in q.types or TYPES:
                counts=lookup.get((d,t),dict.fromkeys(total,0))
                query=replay(q,meta,scope=q.scope or "cs",mode="demand",ai_level=strength,types=[t],directions=[d] if d else q.directions)
                cells.append({**counts,"direction":d,"recruit_type":t,"query":query})
        tools=rows(db,"""select t.tool,t.role,count(distinct t.id) as jobs from ai_terms t join samples s using(id)
            where t.strength=s.ai_level and s.ai_level in (select unnest(?))
            group by t.tool,t.role order by jobs desc,t.tool""",[ai_levels(strength)])
        # 一个岗位对同一个工具只贡献一个色段，多种角色并列时单列。
        tool_mix=rows(db,"""with per_job as (select t.tool,t.id,
            case when count(distinct t.role)>1 then '多种方式' else min(t.role) end as role
            from ai_terms t join samples s using(id) where t.strength=s.ai_level
            and s.ai_level in (select unnest(?)) group by t.tool,t.id)
            select tool,role,count(*) as jobs from per_job group by tool,role order by tool,role""",[ai_levels(strength)])
        evsql="""select distinct t.*,s.company_id,s.company_name,s.title from ai_terms t join samples s using(id)
                 where s.hit and t.strength=s.ai_level"""
        params=[]
        if q.tool:evsql+=" and tool=?";params.append(q.tool)
        # 每家企业的同一原句展示一次，保留代表岗位和涉及岗位数。
        samples=rows(db,"""with evidence as (""" + evsql + """), grouped as (
            select *,count(distinct id) over w as quote_jobs,row_number() over
              (partition by coalesce(company_id::varchar,company_name,id),quote order by id,field,start,tool) as seq
            from evidence window w as (partition by coalesce(company_id::varchar,company_name,id),quote))
            select * exclude(seq,company_id) from grouped where seq=1 order by id,field,start,tool
            limit ? offset ?""",params+[q.size+1,(q.page-1)*q.size])
        if samples:
            evidence = db.execute("""select canonical_job_id,e.field,e.start,e.values from
                (select canonical_job_id,evidence from jobs where canonical_job_id in (select unnest(?))) j,
                unnest(j.evidence) t(e) where e.kind='AI'""",[[s["id"] for s in samples]]).fetchall()
            matches = {(job,field,start):terms for job,field,start,terms in evidence}
            for sample in samples:
                sample["matches"] = matches.get((sample["id"],sample["field"],sample["start"]),[])
        return dict(version=meta["version"],date=meta["date"],tool_mix=tool_mix,strength=strength,total=total,cells=cells,tools=tools,
            evidence=samples[:q.size],has_more=len(samples)>q.size,query=replay(q,meta,scope=q.scope or "cs",mode="demand",ai_level=strength))


@app.post("/api/recommendations")
def recommendations(q:RecommendationQuery):
    with session(q.version,q.date) as (meta,db):
        personal = Personal(db, q, meta, reuse_jobs=True)
        return dict(version=meta["version"], date=meta["date"], **personal.response())
    
# 业务接口先匹配，首页与静态资源取自同一次前端构建。
WEB = Path(__file__).resolve().parents[1]/"web/dist"
if WEB.is_dir():
    # 浏览器每次打开首页都核对构建版本，带哈希的脚本仍可复用。
    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
    def index():
        return FileResponse(WEB/"index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/", StaticFiles(directory=WEB,html=True),name="web")
