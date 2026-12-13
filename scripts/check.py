"""Validate the working tree against staged LFS pointers. Run from repository root."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit


TYPES = "宪法 法律 行政法规 地方性法规 自治条例和单行条例 司法解释 部门规章 地方政府规章 规范性文件 指导性案例 典型案例 法学文献".split()
METHODS = {"official", "extracted", "ocr", "manual"}
STATES = {"pending", "machine_checked", "human_checked", "verified"}


def require(ok, message):
    if not ok:
        raise ValueError(str(message))


def books():
    return [json.loads(p.read_text()) for p in sorted(Path("collections").glob("*/book.json"))]


def document(path):
    header, body = path.read_text().split("\n---\n", 1)
    require(header.startswith("---\n"), path)
    m = {k: json.loads(v) for k, v in (line.split(": ", 1) for line in header[4:].splitlines())}
    for name in "title type authority version source_url source_type verification".split():
        require(m.get(name), f"{path} 缺少 {name}")
    require(path.parts[1] == m["type"] in TYPES and path.parent.name == m["title"], path)
    require(str(m["version"]) == path.stem, path)
    require(m["source_type"] in METHODS and m["verification"] in STATES, path)
    url = urlsplit(m["source_url"])
    if m["source_type"] == "official":
        require(m.get("retrieved"), path)
        require(url.scheme in ("https", "http") and url.hostname, path)
    else:
        require(m["source_url"].startswith("rawdata/") and ".." not in Path(m["source_url"]).parts
                and Path(m["source_url"]).is_file(), path)
        require(re.search(r"<!-- (页码|定位)：.+ -->", body), path)
    require(body.strip().startswith("# " + m["title"]) and len(body.strip().splitlines()) > 1, path)
    require(not re.search(r"^(<<<<<<< |>>>>>>> )", body, re.M), path)
    if "待核" in body:
        print("待核疑点", path)
        require(m["verification"] != "verified", path)
    numbers = re.findall(r"^### 第([一二三四五六七八九十百千万零〇0-9]+)条(?!之)", body, re.M)
    if len(numbers) != len(set(numbers)):
        print("编号重复，请核查", path)
    return m


def main():
    docs = {}
    identities = set()
    for path in sorted(Path("corpus").rglob("*.md")):
        if path.name == "README.md":
            continue
        m = document(path)
        key = (m["title"], str(m["version"]), m["authority"])
        require(key not in identities, f"文献重复 {path}")
        identities.add(key)
        docs[str(path)] = m
    index = ["# 馆藏目录", "", "按书号在转换看板认领。附件及重复副本仅供追溯。", ""]
    seen, raws, linked = {}, set(), set()
    for b in books():
        key, raw = b["id"], Path(b["raw"])
        require(re.fullmatch("B[0-9]{3,}", key), key)
        require(json.loads(Path(f"collections/{key}/book.json").read_text()) == b, key)
        require(not raw.is_absolute() and raw == Path("rawdata") / b["source"] and ".." not in raw.parts, key)
        require(raw not in raws and not raw.is_symlink(), raw)
        raws.add(raw)
        digest = b["sha256"]
        require(b["kind"] in ("待整理", "附件", "重复", "待检查") and b["rights"] and b["version"], key)
        require(b["duplicate_of"] == seen.get(digest), key)
        seen.setdefault(digest, key)
        pointer = subprocess.check_output(["git", "show", f":{raw}"])
        require(re.fullmatch("[0-9a-f]{64}", digest), raw)
        require(pointer.startswith(b"version https://git-lfs.github.com/spec/v1\n")
                and f"oid sha256:{digest}".encode() in pointer.splitlines(), raw)
        data = raw.read_bytes()
        if data != pointer:
            require(hashlib.sha256(data).hexdigest() == digest, raw)
        for e in b["entries"]:
            require(e["location"] and e["title"] and e["version"], key)
            if e["path"] is None:
                continue
            doc = docs[e["path"]]
            require(doc["title"] == e["title"] and str(doc["version"]) == str(e["version"]), key)
            linked.add(e["path"])
        label = b["duplicate_of"] or ("书目" if b["kind"] == "待整理" else b["kind"])
        index.append(f"- [{key} {b['title']}](collections/{key}/book.json) · {raw.parent.name} · {label} · [原件]({quote(str(raw))})")
    require(raws and raws == {p for p in Path("rawdata").rglob("*") if p.is_file()}, "原件与目录不符")
    require(set(docs) == linked, f"缺少书目映射 {set(docs)-linked}")
    catalog = Path("CATALOG.md")
    content = "\n".join(index) + "\n"
    if "--index" in sys.argv:
        catalog.write_text(content)
    require(catalog.read_text() == content, "请运行 python3 scripts/check.py --index")
    print(f"校验通过，{len(raws)} 份原件，{len(docs)} 份版本正文")


if __name__ == "__main__":
    main()
