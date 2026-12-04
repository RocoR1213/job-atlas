"""两位标注人提交答案后，合并单标记录和已裁决的分歧，生成只读评价输入。"""
import argparse
import hashlib
import json
from pathlib import Path

def read(path):
    return [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines() if s.strip()]

def answers(path, expected):
    rows=read(path)
    data={r["canonical_job_id"]:r for r in rows}
    if set(data)!=expected or len(rows)!=len(data):
        raise ValueError(f"{path.name} 的岗位与分派清单不一致")
    fields={"计算机方向","学历","硬技能组","优先技能","经验","届别","实习时长","AI强度","AI工具关系"}
    for key,r in data.items():
        if not isinstance(r["人工标签"],dict) or not fields.issubset(r["人工标签"]):
            raise ValueError(f"{key} 尚缺人工标签")
        if not isinstance(r["依据原句"],list):
            raise ValueError(f"{key} 尚缺证据列表")
        for e in r["依据原句"]:
            if e["原句"] not in (r.get(e["字段"]) or "") or not e["原句"]:
                raise ValueError(f"{key} 的证据与原字段不符")
    return data

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("assignment","a","b","decisions","output"):p.add_argument("--"+k,type=Path,required=True)
    args=p.parse_args()
    planned=[r for r in read(args.assignment) if r["fold"]=="blind"]
    a,b=[answers(path,{r["canonical_job_id"] for r in planned if who in r["assessors"]})
         for who,path in (("A",args.a),("B",args.b))]
    decisions={r["canonical_job_id"]:r for r in read(args.decisions)}
    merged=[]
    for r in planned:
        key=r["canonical_job_id"]
        row=a.get(key) or b[key]
        if key in a and key in b and a[key]["人工标签"]!=b[key]["人工标签"]:
            d=decisions.get(key,{})
            if not d.get("理由") or d.get("采用") not in ("A","B","裁决"):
                raise ValueError(f"{key} 的判定存在分歧，请记录裁决")
            if d["采用"]=="裁决":
                if not isinstance(d.get("人工标签"),dict) or not set(a[key]["人工标签"]).issubset(d["人工标签"]):
                    raise ValueError(f"{key} 缺少裁决标签")
                if not isinstance(d.get("依据原句"),list) or any(not e["原句"] or e["原句"] not in (row.get(e["字段"]) or "") for e in d["依据原句"]):
                    raise ValueError(f"{key} 缺少有效裁决证据")
                row=d
            else:
                row=(a if d["采用"]=="A" else b)[key]
        merged.append(dict(canonical_job_id=key,group=r["group"],人工标签=row["人工标签"],依据原句=row["依据原句"]))
    with args.output.open("x",encoding="utf-8") as f:
        for row in merged:f.write(json.dumps(row,ensure_ascii=False)+"\n")
    print(len(merged),hashlib.sha256(args.output.read_bytes()).hexdigest())

if __name__=="__main__":
    main()

