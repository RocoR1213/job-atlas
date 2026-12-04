"""第 3 轮岗位方向、技能关系和招聘条件规则；位置采用原字段的半开字符区间。"""
import json
import re
from pathlib import Path

DIRECTIONS = {
    "后端": r"后端(?:开发|研发|工程)|服务端(?:研发|开发)",
    "前端": r"(?:web|Web)?前端(?:工程|开发|研发)",
    "嵌入式": r"嵌入式(?:软件|系统|开发|研发|工程|OS)",
    "客户端": r"(?:客户端|Android|iOS)(?:软件)?(?:开发|工程|研发)",
    "数据": r"数据(?:仓库|平台|开发|工程师|挖掘)|大数据(?:研发|开发)",
    "测试": r"软件测试|测试开发|自动化测试(?:平台|框架)",
    "算法": r"算法(?:工程师|研发|开发)|机器学习工程师",
    "安全": r"(?:网络安全|信息安全|应用安全|渗透测试)(?:工程|研发|运维)",
    "运维": r"(?:系统|数据库|网络|云平台)运维|运维.{0,5}信息系统|运维工程师|\bDBA\b",
    "软件开发": r"软件(?:研发|开发)(?:岗|工程师)|软件工程师|程序员",
}
LANG = "C C++ C# Java JavaScript TypeScript Python Scala Go Rust Kotlin Swift Bash R".split()
SKILLS = LANG + "SQL Linux FPGA RTOS Verilog CUDA Hadoop Spark Flink Hive Kafka HDFS Redis MySQL PostgreSQL MongoDB Elasticsearch ClickHouse Airflow Docker Kubernetes Git Jenkins Spring Vue React HTML CSS HTTP TCP/IP PyTorch TensorFlow NumPy pandas Excel Android iOS AUTOSAR FreeRTOS MATLAB Selenium BI".split()
UPPER = {"编程语言": LANG, "AI编程助手": ["Cursor","Copilot","Claude Code","Windsurf","TRAE"]}
aliases = {s:s for s in SKILLS} | {"Golang":"Go","K8s":"Kubernetes","Shell":"Bash"}
SKILL_NAME = "(?:"+"|".join(re.escape(s) for s in sorted(aliases,key=len,reverse=True))+")"
SKILL = re.compile(r"(?<![A-Za-z0-9_])"+SKILL_NAME+r"(?![A-Za-z0-9_+#])",re.I)
LOOKUP = {k.lower():v for k,v in aliases.items()}
DIR = {k:re.compile(v,re.I) for k,v in DIRECTIONS.items()}
# 将样式标签和脚本等长替换为空格，保留原句坐标。
HTML = re.compile(r"<(?:style|script)\b[^>]*>.*?</(?:style|script)>|<[^>\n]{1,2000}>|cursor\s*:\s*[\w-]+",re.I|re.S)
SENT = re.compile(r"[^。\n\r；;！？!?]+")
CLAUSE = re.compile(r"[^，,]+")
# 逗号可以连接同一项要求的举例或并列技能，原句的字符位置始终按原字段计算。
LEAD = r"\s*(?:(?:[-•(（]?\d+[.、)）\-]|[-•])\s*)?(?:(?:能|需|须|应|能够)\s*)?(?:熟练)?(?:掌握|精通|熟悉|运用|使用)\s*"
EXAMPLE_NAME = r"[A-Za-z][A-Za-z0-9+#.\-]*"
LANG_EXAMPLES = (LEAD+r"(?:至少)?一[门种](?:常[用见]的?)?(?:(?:编程|开发|程序设计)语言|语言)"
                 r"\s*[,，]\s*(?:包括(?:但不(?:仅)?限于)?|例如|比如|如)\s*[:：]?\s*"
                 +EXAMPLE_NAME+r"(?:\s*[,，、/]\s*"+EXAMPLE_NAME+r")*(?:\s*等)?")
SKILL_LIST = LEAD+SKILL_NAME+r"(?:\s*[,，、]\s*"+SKILL_NAME+r")+(?:\s*(?:语言|编程语言))?"
QUAL_CLAUSE = re.compile("(?:"+LANG_EXAMPLES+"|"+SKILL_LIST+r")\s*(?=$)|"+CLAUSE.pattern,re.I)
LANG_EXAMPLE_CLAUSE = re.compile(LANG_EXAMPLES+r"\s*$",re.I)
UNDERSTAND_SKILL = re.compile(r"理解\s*"+SKILL.pattern,re.I)
ACTION = re.compile(r"掌握|使用|熟练|熟悉|精通|具备|了解|擅长|会用|善用|经验|能用|运用|应用|借助|利用|基础|能力")
OPT = re.compile(r"优先|加分|更佳|尤佳|preferred|nice.to.have",re.I)
ONE = re.compile(r"三选一|任选|任一|至少一|一种|一门|其一|之一|或者|或")
OPEN = re.compile(r"例如|比如|诸如|举例|如[:：]?|包括但不限于|等")
LANGUAGE = re.compile(r"语言|编程")
COUNT = re.compile(r"至少\s*[2-9两二三四五]|[两二三四五2-9](?:门|项|种).{0,3}(?:以上|及以上)")
DEG = re.compile(r"大专|专科|本科|学士|硕士|博士|研究生|学历不限|不限学历")
RANK = {"专科":"大专","学士":"本科"}
AI_CLASSES = ["明确要求","优先或加分","职责中使用","其他提及","待核实"]
LIMITS = {
    "经验": re.compile(r"(?:(?:至少|不低于)\s*)?\d+(?:\s*[-~至到]\s*\d+)?\s*年(?:以上|及以上)?(?:的)?(?:相关|开发|行业|工作|项目|从业|岗位){0,3}经验|经验不限"),
    "届别": re.compile(r"(?:20)?2[5-9]\s*届"),
    "实习时长": re.compile(r"(?:实习(?:时长|周期|时间)?[：:\s]*(?:至少|不少于)?\s*\d+(?:[-~至]\d+)?\s*个?月(?:以上|及以上)?|(?:至少|不少于)\s*\d+个?月.{0,3}实习|每周.{0,8}[1-7一二三四五六七]\s*天)"),
    "在读状态": re.compile(r"在校生|在读|应届毕业生|应届生"),
}
def compile_ai(path):
    rules=json.loads(Path(path).read_text(encoding="utf-8"))["rules"]
    return re.compile("|".join(f"(?P<t{i}>{r['pattern']})" for i,r in enumerate(rules)),re.I),rules


def analyze(row, ai, extended=False, refine_skills=False):
    title,dept,desc,req = (row.get(k) or "" for k in ("title","department","description","requirements"))
    fields={"title":title,"department":dept,"description":desc,"requirements":req}
    evidence=[]
    def add(kind,relation,values,field,start,end):
        evidence.append(dict(kind=kind,relation=relation,values=values,field=field,start=start,end=end,
                             quote=fields[field][start:end]))
    dirs=list(row.get("source_directions") or [])
    directions=sorted(set(dirs).intersection(DIRECTIONS))
    origin="原标签" if directions else "其他已分类" if dirs else "未补入"
    if not dirs:
        for field in ("title","department","description"):
            for name,pattern in DIR.items():
                m=pattern.search(fields[field])
                if m and (field=="title" or re.search(r"负责|开发|维护|运维|研发|建设",desc)):
                    add("方向","补回",[name],field,*m.span())
                    directions.append(name)
            if directions: break
        if directions: origin="规则补回"
    groups=[]; preferred=[]; review=False; req_section=False
    degrees=[]; degree_pref=[]; ai_status=set()
    for field,body in (("description",desc),("requirements",req)):
        section="资格" if field=="requirements" else "职责"
        clean=HTML.sub(lambda m:" "*len(m[0]),body) if "<" in body or "cursor" in body.lower() else body
        for sent in SENT.finditer(clean):
            text=sent[0]
            if re.search(r"任职资格|任职要求|岗位要求|任职条件",text): section="资格"
            if re.search(r"(?:^|\s|【)(?:加分项|优先条件)",text): section="加分"
            if re.search(r"团队介绍|关于我们|团队简介|加入我们",text): section="介绍"
            if extended and re.search(r"^\s*(?:具备以下经验者优先|以下经验优先)",text): section="加分"
            if extended and "【岗位亮点】" in text: section="介绍"
            if re.search(r"工作职责|岗位职责",text): section="职责"
            if section in ("资格","加分") and text.strip(): req_section=True
            clauses = QUAL_CLAUSE if refine_skills and section in ("资格","加分") else CLAUSE
            for c in clauses.finditer(text):
                line=c[0]; start=sent.start()+c.start();end=start+len(line)
                pref=bool(OPT.search(line)) or section=="加分"
                qualification=section in ("资格","加分")
                for kind,pat in LIMITS.items():
                    for m in pat.finditer(line):
                        if qualification or kind in ("实习时长","届别"):
                            add(kind,"优先" if pref else "条件",[m[0]],field,start,end)
                if qualification:
                    m=DEG.search(line)
                    if m:
                        degree=RANK.get(m[0],m[0])
                        (degree_pref if pref else degrees).append(degree)
                        add("学历","优先" if pref else "正文",[degree],field,start,end)
                ai_matches=[m for m in ai[0].finditer(line) if not (
                    ai[1][int(m.lastgroup[1:])]["kind"]=="工具名" and
                    re.search(r"[A-Za-z0-9_]",line[max(0,m.start()-1):m.start()]+line[m.end():m.end()+1]))]
                if ai_matches:
                    tools=list(dict.fromkeys(m[0] for m in ai_matches))
                    alternative=bool(re.search(r"或\s*Agent",line,re.I))
                    if section=="介绍" or re.search(r"团队已推出|支持.{0,50}应用场景|无需|不要求",text):
                        level="其他提及"
                    elif alternative: level="待核实"
                    elif pref: level="优先或加分"
                    elif qualification and ACTION.search(line): level="明确要求"
                    elif section=="职责" and ACTION.search(line): level="职责中使用"
                    else: level="待核实"
                    role="备选" if alternative else "举例" if "如" in line else "任选" if ONE.search(line) else "点名" if any(ai[1][int(m.lastgroup[1:])]["kind"]=="工具名" for m in ai_matches) else "通用能力"
                    add("AI",level+"·"+role,tools,field,start,end);ai_status.add(level)
                    if alternative and qualification: groups.append(["AI编程助手","Agent产品使用"])
                    elif level=="明确要求":
                        brands=[m[0] for m in ai_matches if ai[1][int(m.lastgroup[1:])]["kind"]=="工具名"]
                        if role in ("点名","任选") and brands:
                            norm=[re.sub(r"^GitHub\s*","",b,flags=re.I) for b in brands]
                            if role=="任选": groups.append(norm)
                            else: groups.extend([b] for b in norm)
                        else: groups.append(["AI编程助手"])
                if not qualification: continue
                names=list(dict.fromkeys(LOOKUP[m[0].lower()] for m in SKILL.finditer(line)))
                # 补足计算保留基础能力，沿用所在章节的必需或优先关系。
                if extended and ACTION.search(line):
                    for label, pattern in (("数据库基本原理",r"数据库基本原理"),("算法与数据结构",r"算法(?:与|和)?数据结构")):
                        if re.search(pattern,line): names.append(label)
                if not names and not (ONE.search(line) and LANGUAGE.search(line)):
                    if (not extended or not pref) and re.search(r"(?:熟悉|掌握|精通).{1,16}(框架|编程语言|数据库|工具链)",line): review=True
                    continue
                if pref:
                    if names: add("技能","优先",names,field,start,end);preferred.extend(names)
                    continue
                if COUNT.search(line) or re.search(r"不要求|并非必须",line) or ("或" in line and len(names)<2):
                    relation="待核实";review=True
                elif refine_skills and LANG_EXAMPLE_CLAUSE.fullmatch(line):
                    relation="开放列举";groups.append(["编程语言"])
                elif ONE.search(line) and LANGUAGE.search(line) and (OPEN.search(line) or not names):
                    relation="开放列举";groups.append(["编程语言"])
                elif ONE.search(line) and len(names)>1:
                    relation="任选";groups.append(names)
                elif OPEN.search(line) or ("/" in line and len(names)>1):
                    relation="待核实";review=True
                elif names and (ACTION.search(line) or (refine_skills and UNDERSTAND_SKILL.search(line))):
                    relation="必需";groups.extend([n] for n in names)
                else:
                    relation="待核实";review=True
                add("技能",relation,names or ["编程语言"],field,start,end)
    structured=row.get("degree_min") or ""
    sm=DEG.search(structured)
    sd=RANK.get(sm[0],sm[0]) if sm else None
    levels=set(degrees+([sd] if sd else []))
    degree_status=("冲突" if len(levels)>1 else "明确不限" if levels & {"不限学历","学历不限"}
                   else "最低要求" if levels else "优先" if degree_pref else "未注明")
    result_groups=sorted({tuple(sorted(set(g))) for g in groups})
    status="待核实" if review else "已解析硬组" if groups else "未识别硬组" if req_section else "待核实"
    ai_level=next((a for a in AI_CLASSES if a in ai_status),"有正文未提及" if row["has_text"] else "缺正文")
    return (origin, sorted(set(directions)),degree_status,sorted(levels),sorted(set(degree_pref)),result_groups,
            sorted(set(preferred)),status,ai_level,evidence)

# 从时间数量旁边的量词识别单位，“周期”本身不表示每周到岗。
INTERN_AMOUNT = re.compile(r"(\d+|[一二两三四五六七])(?:\s*[-－—–~～至到]\s*(\d+|[一二两三四五六七]))?\s*个?(月|天)")
DAY_DIGITS = str.maketrans("一二两三四五六七", "12234567")


def internship_term(text):
    match = INTERN_AMOUNT.search(text)
    if not match:
        return ("天/周" if text.startswith("每周") else "月"), None, None
    lower, upper, unit = match.groups()
    return ("月" if unit == "月" else "天/周"), int(lower.translate(DAY_DIGITS)), int(upper.translate(DAY_DIGITS)) if upper else None


def gates(events):
    result=[]
    for i,e in enumerate(events):
        kind=e["kind"]
        if kind not in ("经验","届别","实习时长","在读状态"): continue
        text=e["values"][0]; nums=[int(x) for x in re.findall(r"\d+",text)]
        if kind=="实习时长":
            unit, lower, upper = internship_term(text)
            result.append((kind,e["relation"],unit,lower,upper,i))
            continue
        if kind=="届别" and nums: nums=[2000+nums[0] if nums[0]<100 else nums[0]]
        unit="届" if kind=="届别" else "年" if kind=="经验" else "状态"
        result.append((kind,e["relation"],unit,nums[0] if nums else None,
                       nums[1] if len(nums)>1 else nums[0] if kind=="届别" and nums else None,i))
    return result
