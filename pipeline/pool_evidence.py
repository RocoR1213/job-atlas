"""为无细分类岗位寻找计算机工作的标题或原句，保留源字段和字符位置。"""
import argparse
import json
import re
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .r3_rules import HTML, SENT
from .skill_revision import ROOT, VERSION, save_json

# 职位名称直接点名技术角色；复合的销售、运营、产品职位继续按正文判断。
ROLE = re.compile(
    r"(?:软件|固件|嵌入式|网络安全|网络|信息安全|数据库|数据仓库|大数据|机器学习|机器视觉|算法|前端|后端|客户端|服务端|测试开发|运维)"
    r"(?:开发|研发|测试|架构|应用|平台|技术|高级|资深|初级|安全|系统|软件|维护|主管|实习){0,4}(?:工程师|开发岗|研发岗|架构师|专家|实习生)"
    r"|(?:Java|Python|Golang|Android|iOS|C\+\+|\.NET)(?:软件|平台)?(?:开发|研发|工程师)"
    r"|\b(?:software|firmware|backend|front[- ]?end|full[- ]?stack|site reliability|machine learning|data|security)"
    r"\s+(?:development\s+)?(?:engineer|developer|scientist|architect)\b|\b(?:DevOps|SRE|DBA)\b",re.I)
NONTECH_ROLE = re.compile(r"销售|市场营销|运营|产品经理|产品运营|项目管理|讲师|商务|招聘专员")
OBJECT = (
    r"(?:嵌入式软件|固件(?:程序)?|底层软件|驱动(?:程序|软件)|设备驱动|Linux\s*内核|操作系统内核|软件(?:系统|应用|模块|平台|产品|功能|代码)?"
    r"|(?:前端|后端|服务端|客户端)(?:应用|程序|服务|系统|功能|模块)|微服务|中间件|数据库集群|数据仓库|数据管道|数据平台"
    r"|信息系统|业务系统|智能制造系统|管理信息系统|云平台|容器平台|自动化测试框架|测试脚本|应用程序|程序代码|源代码"
    r"|机器学习模型|深度学习模型|(?:推荐|搜索|定位|视觉|识别|分割|感知)算法|大语言模型|大模型|推理框架|网络安全平台|入侵检测系统|测试程序"
    r"|(?<![A-Za-z])(?:API|SDK|BSP|RTOS|MES|ERP|WMS)(?![A-Za-z]))")
ACTION = r"(?:研发|开发|编写|编码|实现|维护|运维|部署|测试|架构设计|迭代|训练|调优|移植|调试)"
GAP = r"[^，,。；;、\n]{0,8}?"
WORK = re.compile(OBJECT+GAP+ACTION+"|"+ACTION+GAP+OBJECT
                  +r"|(?:前端|后端|客户端|服务端)(?:开发|研发|编码)|(?:数据库|网络)(?:运维|性能调优|集群部署)"
                  +r"|(?:安全漏洞|系统漏洞|数据泄露|网络入侵|软件漏洞)(?:检测|分析|排查|修复|监测)"
                  +r"|\b(?:design|develop|implement|maintain|deploy|debug|build|test)(?:s|ed|ing)?\b"
                  +r"[^.,;\n]{0,45}\b(?:software|firmware|backend|frontend|microservices?|APIs?|SDKs?|data pipelines?)\b",re.I)
INCIDENTAL = re.compile(r"协助.{0,5}团队招聘|配合(?:软件|开发|研发)团队|与.{0,8}(?:团队|工程师)(?:合作|协作|对接)|招募|无需|不要求")
QUALIFICATION = re.compile(r"经验|经历|独立(?:完成|承担)|实际项目|hands.on|experience",re.I)
OPTIONAL = re.compile(r"优先|加分|更佳|为佳|preferred|nice.to.have",re.I)


def proof(title, description, requirements):
    """选取一个可读的原句；任职要求须同时写明相关项目或工作经历。"""
    for field,body in (("title",title),("description",description),("requirements",requirements)):
        if not body:
            continue
        if field=="title":
            if ROLE.search(body) and not NONTECH_ROLE.search(body):
                return dict(field=field,start=0,end=len(body),quote=body)
            continue
        clean=HTML.sub(lambda m:" "*len(m[0]),body) if "<" in body else body
        for sentence in SENT.finditer(clean):
            line=sentence[0]
            if OPTIONAL.search(line) or (field=="requirements" and not QUALIFICATION.search(line)):
                continue
            for match in WORK.finditer(line):
                left=max(0,match.start()-36)
                right=min(len(line),match.end()+48)
                if INCIDENTAL.search(line[left:right]):
                    continue
                start,end=sentence.start()+len(line)-len(line.lstrip()),sentence.start()+len(line.rstrip())
                return dict(field=field,start=start,end=end,quote=body[start:end])
    return None


def collect(scores, output, report):
    source=ROOT/"data/published"/VERSION/"jobs.parquet"
    with duckdb.connect() as db:
        db.read_parquet(str(source)).create_view("jobs")
        db.read_parquet(str(scores/"*.parquet")).create_view("sc")
        rows=db.sql("""select canonical_job_id,title,description,requirements from jobs semi join
            (select canonical_job_id from sc where accepted) c using(canonical_job_id) order by canonical_job_id""")
        entries=[]
        for batch in rows.to_arrow_reader(256):
            for row in batch.to_pylist():
                e=proof(row["title"],row["description"],row["requirements"])
                if e:
                    entries.append(dict(canonical_job_id=row["canonical_job_id"],**e))
        pq.write_table(pa.Table.from_pylist(entries),output,compression="zstd")
        db.read_parquet(str(output)).create_view("proofs")
        counts=db.sql("""select recruit_type,count(*) as scored,count(p.canonical_job_id) as admitted
            from sc left join proofs p using(canonical_job_id) where accepted group by recruit_type order by recruit_type""").to_arrow_table().to_pylist()
        # 固定抽取分数入围前后两批原文，留给读者回查真实岗位。
        def examples(join,seed):
            return db.execute(f"""select j.canonical_job_id,j.title,j.company_name,j.recruit_type,s.score,
                substring(j.description,1,240) as description,p.field,p.start,p.end,p.quote
                from jobs j join sc s using(canonical_job_id) left join proofs p using(canonical_job_id)
                where s.accepted {join} order by sha256(? || j.canonical_job_id) limit 20""",[seed]).to_arrow_table().to_pylist()
        # 同一留出岗位可属于两个分组，此处单独记录“过阈值且有原句”的通过率。
        db.read_parquet(str(report/"evaluation_scores/*.parquet")).create_view("ev")
        threshold=json.loads((report/"模型对照.json").read_text(encoding="utf-8"))["holdout"]["trained"]["threshold"]
        tests=db.sql("""select distinct j.canonical_job_id,title,description,requirements
            from jobs j join ev using(canonical_job_id) where fold='blind'""").fetchall()
        proved={i for i,t,d,q in tests if proof(t,d,q)}
        db.register("test_proof",pa.table({"canonical_job_id":sorted(proved)}))
        diagnostics=db.execute("""select panel,label,count(*) as jobs,count(*) filter(where trained>=?) as positive,
            count(*) filter(where trained>=? and p.canonical_job_id is not null) as with_evidence
            from ev left join test_proof p using(canonical_job_id) where fold='blind' group by 1,2 order by 1,2""",
            [threshold,threshold]).to_arrow_table().to_pylist()
        save_json(report/"入池原句核对.json",dict(counts=counts,holdout=diagnostics,
                  score_sample=examples("","pool-audit-20261201"),admitted_sample=examples("and p.canonical_job_id is not null","entry-audit-v1")))
        print(counts,diagnostics)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    base=ROOT/"data/revisions/direction-hardware-v1"
    p.add_argument("--scores",type=Path,default=base/"candidate_scores")
    p.add_argument("--output",type=Path,default=base/"admission.parquet")
    p.add_argument("--report",type=Path,default=ROOT/"报告材料/岗位池升级")
    args=p.parse_args()
    collect(args.scores,args.output,args.report)
