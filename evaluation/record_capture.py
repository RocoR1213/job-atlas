"""记录服务器截图的来源、取景尺寸与文件校验值，打包两轮材料。"""
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tarfile

root = Path(__file__).resolve().parents[1]
browser = subprocess.check_output([os.environ["CHROME_PATH"], "--version"], text=True).strip()
photos = {"revisionPhotos": ("答辩后优化", "revision-photos.tgz"), "poolPhotos": ("岗位池升级", "pool-photos.tgz")}
selected = next((photos[key] for key in sys.argv if key in photos), None)
albums, bundle = ([selected[0]], selected[1]) if selected else (["第6轮", "第7轮"], "screenshots.tgz")
with tarfile.open(root / bundle, "w:gz") as archive:
    for album in albums:
        directory = root / "报告材料" / album / "系统截图"
        files = {}
        for path in sorted(directory.glob("*.png")):
            data = path.read_bytes()
            width, height = struct.unpack(">II", data[16:24])
            files[path.name] = {
                "width": width, "height": height, "sha256": sha256(data).hexdigest(),
                "captured": datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
            }
        if not files:
            continue
        meta = dict(host=socket.gethostname(), platform="Ubuntu 24.04 / Xvfb / scrot",
                    display="1600x1360x24", browser=browser, browser_zoom="100%",
                    web=os.environ["ATLAS_URL"], history=os.environ["ATLAS_HISTORY"], files=files)
        manifest = directory / "服务器截图清单.json"
        # 按轮次更新索引，与相应的原始 PNG 一起回传。
        pending = manifest.with_suffix(".tmp")
        pending.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pending.replace(manifest)
        archive.add(directory, arcname=directory.relative_to(root))
        print(f"{album} · {len(files)} 张服务器截图")
