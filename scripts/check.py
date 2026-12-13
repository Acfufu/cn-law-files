"""Run from the repository root with Python 3.10+ and Git."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import quote

index = ["# 馆藏目录", ""]
errors = []
group = None
for file in sorted(Path("books").rglob("metadata.yaml")):
    folder = file.parent
    meta = {}
    for line in file.read_text().splitlines():
        key, value = line.split(":", 1)
        meta[key] = json.loads(value)
    for key in ("title", "source", "version", "rights", "sha256"):
        if not meta.get(key):
            errors.append(f"{file} 缺少 {key}")
    original, = folder.glob("original.*")
    pointer = subprocess.check_output(["git", "show", f":{original}"])
    digest = meta["sha256"]
    if f"oid sha256:{digest}".encode() not in pointer.splitlines():
        errors.append(f"{original} 暂存区 LFS 指针与元数据不符")
    if original.read_bytes() != pointer:
        if hashlib.sha256(original.read_bytes()).hexdigest() != digest:
            errors.append(f"{original} 文件校验失败")
    if not (folder / "README.md").is_file() or not (folder / "chapters").is_dir():
        errors.append(f"{folder} 缺少进度文件或章节目录")
    if group != folder.parent:
        group = folder.parent
        index.extend([f"## {group.relative_to('books')}", ""])
    index.append(f"- [{meta['title']}]({quote(str(folder))}/README.md)")
    for chapter in (folder / "chapters").glob("*.md"):
        body = chapter.read_text()
        if not re.fullmatch(r"\d{3}-.+\.md", chapter.name):
            errors.append(f"{chapter} 文件名应为 001-标题.md")
        if not body.startswith("# ") or not re.search(r"^<!-- (页码|定位)：.+ -->$", body, re.M):
            errors.append(f"{chapter} 缺少标题或原文定位")
        if re.search(r"^(<<<<<<< |>>>>>>> )", body, re.M):
            errors.append(f"{chapter} 存在冲突标记")
catalog = Path("CATALOG.md")
content = "\n".join(index) + "\n"
if "--index" in sys.argv:
    catalog.write_text(content)
elif catalog.read_text() != content:
    errors.append("请运行 python3 scripts/check.py --index 更新目录")
if errors:
    sys.exit("\n".join(errors))
print("校验通过，共", sum(s.startswith("- ") for s in index), "份资料")
