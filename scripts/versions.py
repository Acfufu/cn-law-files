"""Document identity, version metadata and generated navigation."""
from datetime import date
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import quote, urlsplit

CODES = {
    "宪法": "XF", "法律": "FL", "行政法规": "XZFG", "监察法规": "JCFG", "地方性法规": "DFXFG",
    "自治条例和单行条例": "ZZTL", "司法解释": "SFJS", "部门规章": "BMGZ",
    "地方政府规章": "DFGZ", "规范性文件": "GFXW", "指导性案例": "ZDAL",
    "典型案例": "DXAL", "法学文献": "FXWX",
}
DATE_FIELDS = ("批准日期", "制定日期", "通过日期", "修订日期", "公布日期", "修正日期", "落款日期", "网页发布日期", "文件名日期", "上游标注日期")
ROOT = Path("corpus")


def require(ok, message):
    if not ok:
        raise ValueError(str(message))


def fields(text):
    result = {}
    for line in text.splitlines():
        key, value = line.split(": ", 1)
        require(key not in result and re.fullmatch(r"[一-龥]+", key), f"元数据键无效或重复 {key}")
        result[key] = json.loads(value)
    return result


def doc_id(category, first, suffix=None):
    require(category in CODES and first and first == first.strip() and "@" not in first, first)
    return f"CN-{CODES[category]}-{first}" + (f"-{suffix}" if suffix else "")


def folder_name(title):
    safe = re.sub(r'[<>:"/\\|?*]', "_", title)
    encoded = safe.encode()
    if safe == title and len(encoded) <= 240:
        return title
    return encoded[:210].decode(errors="ignore") + "-" + hashlib.sha256(title.encode()).hexdigest()[:16]


def check_registry(meta):
    first, name, authority = meta["首次正式名称"], meta["名称"], meta["制定机关"]
    require(name and authority and authority.strip() == authority and "@" not in authority, name)
    names = meta["历史名称"]
    require(isinstance(names, list) and all(isinstance(n, str) and n for n in names)
            and len(set(names)) == len(names) and name not in names and first in [name, *names], name)
    suffix = authority if meta.get("同名区分", False) else None
    require(type(meta.get("同名区分", False)) is bool, name)
    require(meta["文献编号"] == doc_id(meta["类别"], first, suffix), f"文献编号错误 {name}")


def is_official(m):
    return m["获取方式"] == "官方原文"


def source_link(m):
    official = is_official(m)
    url = m["来源"] if official else m.get("官网链接")
    if not url:
        return "待核验"
    host = urlsplit(url).hostname or ""
    require(url.startswith(("https://", "http://")) and host, "无效来源链接")
    if not official:
        require(host.endswith(".gov.cn") or host == "news.12371.cn", "官网链接域名不符")
    label = "官方原文" if official else "官网线索"
    link = f"[{label}](<{url}>)"
    extra = m.get("数据库链接") or (m.get("官网链接") if official else None)
    if extra and extra != url:
        require(re.fullmatch(r"https://flk\.npc\.gov\.cn/detail\?id=[a-fA-F0-9]{32}", extra),
                "无效的国家法律法规数据库链接")
        link += f" · [数据库线索](<{extra}>)"
    return link


def banner(m):
    link = source_link(m)
    if m["获取方式"] != "官方原文":
        if link != "待核验":
            link += " · " + m["校对状态"]
        upstream = m.get("上游链接")
        if upstream:
            require(upstream.startswith("https://github.com/"), "无效上游链接")
            link += f" · [上游资料](<{upstream}>)"
    return "> " + link + " <!-- source -->"


def strip_banner(body):
    return re.sub(r"\A(\s*# [^\n]+\n)\n> [^\n]* <!-- source -->\n", r"\1", body, count=1)


def sync_banner(path, m, write):
    text = path.read_text()
    header, body = text.split("\n---\n", 1)
    first, rest = strip_banner(body).lstrip("\n").split("\n", 1)
    expected = header + "\n---\n\n" + first + "\n\n" + banner(m) + "\n" + rest
    if text != expected:
        generated(path, expected, write)


def read_version(path):
    header, body = path.read_text().split("\n---\n", 1)
    require(header.startswith("---\n"), path)
    m = fields(header[4:])
    for field in ("名称", "文献编号", "类别", "制定机关", "版本", "版本编号", "日期依据", "来源", "获取方式", "校对状态"):
        require(isinstance(m.get(field), str) and m[field], f"{path} 缺少 {field}")
    for key in (*DATE_FIELDS, "施行日期", "获取日期", "版本"):
        if key in m:
            require(date.fromisoformat(m[key]).isoformat() == m[key], f"{path} 日期无效 {key}")
    require(m["日期依据"] in DATE_FIELDS and m.get(m["日期依据"]) == m["版本"], f"{path} 日期依据不符")
    require(path.parent.name == "versions" and path.stem == m["版本"], path)
    require(m["版本编号"] == m["文献编号"] + "@" + m["版本"], f"{path} 版本编号错误")
    return m, strip_banner(body)


def generated(path, content, write):
    if write:
        path.write_text(content)
    require(path.is_file() and path.read_text() == content, f"{path} 请运行 python3 scripts/check.py --index")


def title_key(name):
    """Compare title variants without changing the source title or document ID."""
    folded = name.translate(str.maketrans("〈〉():", "《》（）："))
    folded = re.sub(r"[\s、\u200b\ufeff]+", "", folded)
    folded = re.sub(r"(?:（已?(?:失效|废止)）)+$", "", folded)
    return re.sub(r"[—―–]+|[-－]{2,}", "—", folded)


def check_names(records):
    aliases, first_names = {}, {}
    for meta in records:
        category, key = meta["类别"], meta["文献编号"]
        first = (category, title_key(meta["首次正式名称"]))
        first_names.setdefault(first, []).append(meta)
        for name in [meta["名称"], *meta["历史名称"]]:
            alias = (category, title_key(name), meta["制定机关"])
            previous = aliases.setdefault(alias, key)
            require(previous == key, f"名称或历史名称冲突，请核对并合并同一文献：{previous} / {key}")
    for same in first_names.values():
        if len(same) > 1:
            require(all(m.get("同名区分") for m in same), f"同名文献须追加制定机关 {same[0]['首次正式名称']}")


def lookup(name, category=None):
    target = title_key(name)
    for file in ROOT.rglob("metadata.yaml"):
        meta = fields(file.read_text())
        if category and meta["类别"] != category:
            continue
        if any(title_key(n) == target for n in [meta["名称"], *meta["历史名称"]]):
            yield meta["文献编号"], meta["制定机关"], file


def registry(docs, write=False):
    groups, used = {}, set()
    for file in ROOT.rglob("metadata.yaml"):
        meta = fields(file.read_text())
        check_registry(meta)
        folder = file.parent
        require(folder.parts[1] == meta["类别"] and folder.name in (meta["首次正式名称"], folder_name(meta["首次正式名称"])), file)
        key = meta["文献编号"]
        require(key not in groups, f"重复文献 {key}")
        groups[key] = (folder, meta, [])
    check_names(meta for _, meta, _ in groups.values())
    for path, m in docs.items():
        key = m["文献编号"]
        require(key in groups, f"缺少文献级元数据 {path}")
        folder, meta, versions = groups[key]
        require(Path(path).parent.parent == folder and m["类别"] == meta["类别"]
                and m["制定机关"] == meta["制定机关"]
                and m["名称"] in [meta["名称"], *meta["历史名称"]], path)
        require(m["版本编号"] not in used, f"重复版本 {path}")
        used.add(m["版本编号"])
        sync_banner(Path(path), m, write)
        versions.append(m)
    sections = {}
    for key, (folder, meta, versions) in sorted(groups.items(), key=lambda item: (item[1][1]["名称"], item[0])):
        require(versions, f"缺少正文 {key}")
        title = meta["名称"]
        section = meta["类别"]
        if section in ("地方性法规", "地方政府规章") and len(folder.parts) > 3:
            section += "·" + folder.parts[2]
        sections.setdefault(section, []).append((folder, title, meta["制定机关"], len(versions)))
        nav = [f"# {title}", "", f"`{key}` · {meta['制定机关']} · [文献元数据](metadata.yaml)", ""]
        if meta["历史名称"]:
            nav.extend(["历史名称包括 " + "、".join(meta["历史名称"]), ""])
        nav.extend(["| 版本 | 日期依据 | 当时名称 | 文号 | 校对状态 | 官方原文 |", "| --- | --- | --- | --- | --- | --- |"])
        for m in sorted(versions, key=lambda x: x["版本"], reverse=True):
            day = m["版本"]
            nav.append(f"| [{day}](versions/{day}.md) | {m['日期依据']} | {m['名称']} | {m.get('文号','—')} | {m['校对状态']} | {source_link(m)} |")
        generated(folder / "README.md", "\n".join(nav) + "\n", write)
    navigation(sections, len(groups), len(docs), write)
    return len(groups)


def navigation(sections, count, total, write, size=500):
    index = ["# 文献索引", "", f"共 {count} 部文献，{total} 份版本正文。各分区内按名称排序。", ""]
    pages = ROOT / "索引"
    expected = set()
    for section, entries in sorted(sections.items()):
        index.append(f"- {section}（{len(entries)} 部）")
        for start in range(0, len(entries), size):
            chunk = entries[start:start + size]
            page = pages / section / str(start // size + 1) / "README.md"
            expected.add(page)
            if write:
                page.parent.mkdir(parents=True, exist_ok=True)
            label = f"{start + 1}–{start + len(chunk)}"
            link = quote(str(page.relative_to(ROOT)))
            index.append(f"  - [{label}]({link}) · {chunk[0][1]} 至 {chunk[-1][1]}")
            lines = [f"# {section} · {label}", "", "[返回文献索引](../../../INDEX.md)", ""]
            for folder, title, authority, versions in chunk:
                link = quote(str(folder.relative_to(ROOT)))
                lines.append(f"- [{title}](../../../{link}/README.md) · {authority} · {versions} 版")
            generated(page, "\n".join(lines) + "\n", write)
    for stale in set(pages.glob("*/*/README.md")) - expected:
        require(write, f"分区索引已过期 {stale}")
        require("[返回文献索引](../../../INDEX.md)" in stale.read_text(), stale)
        stale.unlink()
    generated(ROOT / "INDEX.md", "\n".join(index) + "\n", write)

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="在现名和历史名称中查找同名文献及标点变体")
    parser.add_argument("name", help="待查正式题名")
    parser.add_argument("--category", choices=CODES, help="仅查所选类别")
    args = parser.parse_args()
    matches = sorted(lookup(args.name, args.category))
    for row in matches:
        print(*row, sep="\t")
    if not matches:
        print("未找到同名记录，请继续检查曾用名和开放 PR。")
