"""下载并校验本项目使用的 Windows x64 版 Node.js。"""
import hashlib
from pathlib import Path
import shutil
import tempfile
import urllib.request
import zipfile

VERSION = "24.22.3"
NAME = f"node-v{VERSION}-win-x64"
TOOLS = Path(__file__).resolve().parents[1] / ".tools"
SHA256 = "e612af99f626ab415ea225af6bce5c971feb448cb5cae250bb1c3fa50c5f7d9f"


def install():
    TOOLS.mkdir(exist_ok=True)
    target = TOOLS / NAME
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=TOOLS) as temp:
            archive = Path(temp) / f"{NAME}.zip"
            with urllib.request.urlopen(f"https://nodejs.org/dist/v{VERSION}/{archive.name}", timeout=120) as src:
                with archive.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
            with archive.open("rb") as src:
                if hashlib.file_digest(src, "sha256").hexdigest() != SHA256:
                    raise ValueError("Node.js 压缩包 SHA-256 校验失败")
            with zipfile.ZipFile(archive) as package:
                package.extractall(temp)
            (Path(temp) / NAME).rename(target)
    print(target / "node.exe")


if __name__ == "__main__":
    install()
