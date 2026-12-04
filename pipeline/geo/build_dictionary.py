"""从国内镜像的固定版本行政区数据生成离线地名字典。"""
import csv
import hashlib
import io
import json
import re
import tarfile
import urllib.request
from collections import defaultdict
from pathlib import Path

VERSION = "9.0.0"
BASE = "https://registry.npmmirror.com/province-city-china"
blob = urllib.request.urlopen(f"{BASE}/-/province-city-china-{VERSION}.tgz").read()
meta = json.load(urllib.request.urlopen(f"{BASE}/{VERSION}"))
assert hashlib.sha1(blob).hexdigest() == meta["dist"]["shasum"]
archive = tarfile.open(fileobj=io.BytesIO(blob))
def records(name):
    return json.load(archive.extractfile(f"package/dist/{name}.json"))

aliases = defaultdict(set)
provinces = {r["code"]: r["name"] for r in records("province")}
cities = {r["code"]: r["name"] for r in records("city") if "-" not in r["name"]}
municipal = {"110000","120000","310000","500000","810000","820000"}
def register(names, province, city="", name=""):
    row = (province, provinces[province], city, name, "city" if city else "province")
    for alias in names:
        aliases[alias].add(row)

for code, name in provinces.items():
    short = re.sub(r"(特别行政区|壮族自治区|回族自治区|维吾尔自治区|自治区|省|市)$","",name)
    register([name,short],code,code if code in municipal else "",name if code in municipal else "")
for code,name in cities.items():
    register([name,re.sub(r"(市|地区|盟)$","",name)],code[:2]+"0000",code,name)
# 县级市、区县映射到所属城市，重名且跨市的别名留待核实。
for r in records("area"):
    code,name = r["code"],r["name"]
    p,c = code[:2]+"0000",code[:4]+"00"
    if p in municipal: c,cn=p,provinces[p]
    elif c in cities: cn=cities[c]
    elif code[2:4]=="90": c,cn=code,name
    else: continue
    names=[name] if not name.endswith("市") else [name,name[:-1]]
    if name not in ("市辖区","城区","郊区"): register(names,p,c,cn)
for r in records("country"):
    if r["alpha2"] not in ("CN","HK","MO","TW"):
        aliases[r["cnname"]].add(("","","","","overseas"))
for name in "国外 海外 境外 新泽西州 东京 伦敦 纽约 硅谷".split():
    aliases[name].add(("","","","","overseas"))
for name in ("全国","全国各地","全国范围"):
    aliases[name].add(("","","","","nationwide"))
with Path(__file__).with_name("places-v1.csv").open("w",encoding="utf-8",newline="") as f:
    w=csv.writer(f)
    w.writerow(["alias","province_code","province_name","city_code","city_name","level"])
    for alias,rows in sorted(aliases.items()):
        if alias and len(rows)==1: w.writerow([alias,*next(iter(rows))])
print("province-city-china", VERSION, "MIT", hashlib.sha256(blob).hexdigest())

