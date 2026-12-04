"""从发布接口取回 Q21 两个方案的交集、各自独有岗位及招聘原句。"""
import argparse
import json
from urllib.parse import quote
from urllib.request import Request, urlopen
from round7_reference import OUT, read, write


def collect(host):
    def query(route, body=None):
        data = json.dumps(body).encode() if body is not None else None
        with urlopen(Request(host + "/api/" + route, data=data, headers={"Content-Type": "application/json"})) as response:
            return json.load(response)

    q = next(q for q in json.loads(read(OUT / "冻结条件.json")) if q["id"] == "Q21")
    case_id = q.pop("id")
    methods = next(r["methods"] for r in json.loads(read(OUT / "同范围方案比较.json")) if r["id"] == case_id)
    q["plans"] = [methods[key]["skills"] for key in ("exact", "popular")]
    comparison = query("recommendations", q)["comparison"]
    result = {}
    for key in ("left", "shared", "right"):
        item = comparison[key]
        listing = query("jobs", {**item["query"], "page": 1, "size": 1})
        assert item["count"] == listing["total"]
        example = None
        if listing["items"]:
            jid = listing["items"][0]["id"]
            detail = query("jobs/" + quote(jid, safe="") + "?version=" + q["version"])
            job = detail["job"]
            evidence = [e for e in job["evidence"] if e["kind"] == "技能" and e["relation"] == "必需"]
            for e in evidence:
                assert job[e["field"]][e["start"]:e["end"]] == e["quote"]
            example = dict(id=jid, company=job["company_name"], title=job["title"], hard_groups=job["hard_groups"],
                           evidence=evidence, sources=[{k: s[k] for k in ("id","source_job_id","url")} for s in detail["sources"]])
        result[key] = dict(count=item["count"], example=example)
    assert result["left"]["count"] + result["shared"]["count"] == methods["exact"]["gain"]
    assert result["right"]["count"] + result["shared"]["count"] == methods["popular"]["gain"]
    write("Q21方案与岗位原句.json", dict(id="Q21",version=q["version"],plans=q["plans"],comparison=result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:28055")
    collect(parser.parse_args().url)
