"""Validate the working tree against staged LFS pointers. Run from repository root."""
from article_index import sync
from audit import digest as file_digest
from retire import validate
from hashlib import sha256
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

from law import events
from progress import build
from reviews import evidence, proofs
from versions import read_version, registry, require

METHODS = {"官方原文", "文本提取", "OCR", "人工录入", "上游整理", "规章库摘录"}
STATES = {"待校对", "机器校验", "人工校对", "复核完成", "待核验"}


def books():
    return [json.loads(p.read_text()) for p in sorted(Path("collections").glob("*/book.json"))]


def check_excerpt(m, path):
    url = urlsplit(m["来源"])
    require(m["校对状态"] == "待核验" and m.get("待核说明", "").strip()
            and m.get("获取日期") and m.get("官网链接") == m["来源"]
            and url.scheme in ("https", "http") and (url.hostname or "").endswith(".gov.cn"),
            f"{path} 规章库摘录须保留官网线索、获取日期和待核原因")


def check_regulation(m, body, seen):
    """Compare substantive text, ignoring titles, preambles and Markdown headings."""
    if m["类别"] not in ("部门规章", "地方政府规章") or m["获取方式"] not in ("官方原文", "规章库摘录"):
        return
    text = body.strip().partition("\n")[2]
    text = re.sub(r"^#{1,6} ", "", text, flags=re.M)
    text = re.sub(r"\s+", "", text)
    vid = m["版本编号"]
    require(not re.search(r"【关闭窗口】|StartFragment|EndFragment|用来校验该浏览器是否支持HTML5|�", text),
            f"{vid} 含网页残片或损坏字符")
    if m["获取方式"] == "官方原文":
        require(not re.search(r"\?{2,}|\d\?郾?\d|€\?|[一-龥]\?[一-龥]", text),
                f"{vid} 疑似转码损坏，请查同版原文")
    require(not (len(text) < 300 and "第一条" not in text and
                 re.search(r"点击下载|附件下载|\.(?:docx?|pdf|zip)$", text, re.I)),
            f"{vid} 疑似只有下载提示")
    _, marker, articles = text.partition("第一条")
    if marker and len(articles) >= 300 and "第二条" in articles:
        digest = sha256(articles.encode()).digest()
        previous = seen.setdefault(digest, m)
        require(previous["文献编号"] == m["文献编号"],
                f"不同文献条文相同，请核对题文 {previous['版本编号']} / {vid}")


RAWDATA_PACK_KEYS = ("原来源", "原收录来源", "来源")


def pack_ref(m):
    """返回版本指向的 rawdata ZIP 包路径；正文没有原件包时为空串。"""
    for key in RAWDATA_PACK_KEYS:
        value = str(m.get(key, ""))
        if value.startswith("rawdata/") and value.endswith(".zip"):
            return value
    return ""


def check_provenance(m):
    """口径见 README「来源文件摘要」。凡指向 rawdata ZIP 包内原件的版本，
    必须有包内路径和 64 位小写十六进制的来源文件摘要（包成员字节的 SHA-256）。
    正文直接取自官网页面或上游仓库、没有原件包的版本不适用，留空是合规状态。"""
    if m.get("来源文件摘要"):
        require(re.fullmatch(r"[0-9a-f]{64}", m["来源文件摘要"]),
                f"{m['版本编号']} 来源文件摘要须为 64 位小写十六进制 SHA-256")
    ref, within = pack_ref(m), m.get("包内路径")
    if not ref and not within:
        return
    require(ref and within, f"{m['版本编号']} 包内路径与 rawdata 包指向须成对出现")
    target = Path(str(within))
    require(not target.is_absolute() and ".." not in target.parts,
            f"{m['版本编号']} 包内路径越界 {within}")
    require(re.fullmatch(r"[0-9a-f]{64}", m.get("来源文件摘要") or ""),
            f"{m['版本编号']} 缺来源文件摘要：包内原件无 SHA-256 无法复查 {ref} · {within}")


def document(path, seen=None):
    m, body = read_version(path)
    if seen is not None:
        check_regulation(m, body, seen)
    require(m["获取方式"] in METHODS and m["校对状态"] in STATES, path)
    check_provenance(m)
    url = urlsplit(m["来源"])
    if m["日期依据"] in ("文件名日期", "上游标注日期"):
        require(m["校对状态"] == "待核验" and m["获取方式"] != "官方原文", path)
    if m["获取方式"] == "上游整理":
        require(m["来源"] == m.get("上游链接") and url.hostname == "github.com"
                and m.get("上游版本") and m.get("上游编号") and m.get("获取日期"), path)
        require(m.get("官网链接") or m["校对状态"] == "待核验", path)
    elif m["获取方式"] == "规章库摘录":
        check_excerpt(m, path)
    elif m["获取方式"] == "官方原文":
        require(m.get("获取日期"), path)
        require(url.scheme in ("https", "http") and url.hostname, path)
    else:
        require(m["来源"].startswith("rawdata/") and ".." not in Path(m["来源"]).parts
                and Path(m["来源"]).is_file(), path)
        require(re.search(r"<!-- (页码|定位)：.+ -->", body), path)
    require(body.strip().splitlines()[:1] == ["# " + m["名称"]] and len(body.strip().splitlines()) > 1, path)
    require(not re.search(r"^(<<<<<<< |>>>>>>> )", body, re.M), path)
    if "待核" in body:
        print("待核疑点", path)
        require(m["校对状态"] != "复核完成", path)
    numbers = re.findall(r"^### 第([一二三四五六七八九十百千万零〇0-9]+)条(?!之)", body, re.M)
    if len(numbers) != len(set(numbers)):
        print("编号重复，请核查", path)
    return m


def main():
    list(evidence())
    proofs()
    docs, seen_texts = {}, {}
    for path in sorted(Path("corpus").rglob("*.md")):
        if path.name == "README.md" or path == Path("corpus/INDEX.md"):
            continue
        docs[str(path)] = document(path, seen_texts)
    count = registry(docs, "--index" in sys.argv)
    events.check(docs)
    index = ["# 馆藏目录", "", "按书号在社区任务看板选择原件转换任务。附件及重复副本仅供追溯。", ""]
    seen, raws, linked = {}, set(), set()
    inventory = books()
    archived = set()
    for b in inventory:
        key, raw = b["书号"], Path(b["原件"])
        require(re.fullmatch("B[0-9]{3,}", key), key)
        require(json.loads(Path(f"collections/{key}/book.json").read_text()) == b, key)
        require(not raw.is_absolute() and raw == Path("rawdata") / b["来源路径"] and ".." not in raw.parts, key)
        require(raw not in raws and not raw.is_symlink(), raw)
        raws.add(raw)
        digest = b["摘要"]
        require(b["类型"] in ("待整理", "附件", "重复", "待检查") and b["授权说明"] and b["版次"], key)
        require(b["重复书号"] == seen.get(digest), key)
        seen.setdefault(digest, key)
        require(re.fullmatch("[0-9a-f]{64}", digest), raw)
        if "退出记录" in b:
            validate(b, docs)
            require(not raw.exists() and not subprocess.check_output(
                ["git", "ls-files", "-z", "--", str(raw)]), f"已退出原件仍在当前目录或索引 {raw}")
            archived.add(raw)
        else:
            pointer = subprocess.check_output(["git", "show", f":{raw}"])
            require(pointer.startswith(b"version https://git-lfs.github.com/spec/v1\n")
                    and f"oid sha256:{digest}".encode() in pointer.splitlines(), raw)
            if raw.stat().st_size != len(pointer) or raw.read_bytes() != pointer:
                require(file_digest(raw) == digest, raw)
        for e in b["条目"]:
            require(e["定位"] and e["名称"] and e["版本"], key)
            if e["路径"] is None:
                require(not e.get("版本编号"), f"{key} 未匹配条目不能引用版本编号")
                continue
            doc = docs[e["路径"]]
            require(all(doc[k] == e[k] for k in ("名称", "文献编号", "版本", "版本编号")), key)
            linked.add(e["路径"])
        label = b["重复书号"] or ("书目" if b["类型"] == "待整理" else b["类型"])
        url = quote(str(raw))
        caption = "原件"
        if raw in archived:
            caption = "已退出 · 历史原件"
            url = f"https://github.com/lean-cn-law/cn-law-files/blob/{b['退出记录']['退出前提交']}/{url}"
        index.append(f"- [{key} {b['书名']}](collections/{key}/book.json) · {raw.parent.name} · {label} · [{caption}]({url})")
    require(raws and raws - archived == {p for p in Path("rawdata").rglob("*") if p.is_file()}, "原件与目录不符")
    linked.update(p for p, m in docs.items() if m["获取方式"] in ("上游整理", "规章库摘录"))
    # Directly sourced official texts from government portals do not require a rawdata book mapping.
    linked.update(p for p, m in docs.items() if m["获取方式"] == "官方原文"
                  and ((urlsplit(m["来源"]).hostname or "").endswith(".gov.cn")
                       or urlsplit(m["来源"]).hostname == "news.12371.cn"))
    # A directly sourced replacement may retain the upstream catalogue as its only mapping.
    linked.update(p for p, m in docs.items() if m["获取方式"] == "官方原文"
                  and m.get("原来源") == m.get("上游链接") and m.get("上游版本") and m.get("上游编号")
                  and urlsplit(m.get("上游链接") or "").hostname == "github.com")
    linked.update(build(docs, "--index" in sys.argv, inventory))
    sync(docs, "--index" in sys.argv)
    require(set(docs) == linked, f"缺少书目映射 {set(docs)-linked}")
    catalog = Path("CATALOG.md")
    content = "\n".join(index) + "\n"
    if "--index" in sys.argv:
        catalog.write_text(content)
    require(catalog.read_text() == content, "请运行 python3 scripts/check.py --index")
    print(f"校验通过，{len(raws)-len(archived)} 份在库原件，{len(archived)} 份已退出，{count} 部文献，{len(docs)} 份版本正文")


if __name__ == "__main__":
    main()
