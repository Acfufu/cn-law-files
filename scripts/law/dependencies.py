"""Declarations describe ranges. A lock resolves one specific source commit."""
import json
import re
from difflib import unified_diff
from pathlib import Path

from .body import COMMIT, LINES, SHA, Document, coordinates, digest, require
from .errata import affected
from .source import REPOSITORY, atomic, valid_path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10. Corpus validation itself needs no extra packages.
    try:
        import tomli as tomllib
    except ModuleNotFoundError:
        tomllib = None

SCHEMA = 2
FORMAT = "body-line-codepoint-v1"
BASE = {"schema_version": SCHEMA, "repository": REPOSITORY, "range_format": FORMAT}


def validate(data, locked=False):
    extra = "commit" if locked else "errata"
    require(data.keys() <= {*BASE, "references", extra} and all(data.get(k) == v for k, v in BASE.items()),
            "需要 cn-law-files v0.2 格式及已知仓库")
    if locked:
        require(COMMIT.fullmatch(data["commit"]), "锁文件必须固定完整 Git 提交号")
    else:
        require(data.get("errata", "error") in ("error", "warn"), "errata 仅支持 error 或 warn")
    refs = data.get("references")
    require(isinstance(refs, list) and refs, "需要至少一个 [[references]]")
    seen = set()
    for item in refs:
        fields = {"version_id", "ranges"}
        if locked:
            fields.update(("path", "file_sha256", "text_sha256"))
        require(isinstance(item, dict) and item.keys() <= fields, "引用字段不符")
        vid = item["version_id"]
        require(re.fullmatch(r"CN-[^@\n]+@\d{4}-\d\d-\d\d", vid), f"无效版本编号 {vid}")
        if "ranges" in item:
            positions = item["ranges"]
            require(isinstance(positions, list) and positions and all(isinstance(p, str) for p in positions),
                    "ranges 应为非空位置字符串数组，整部引用时省略")
        for pos in item.get("ranges", [None]):
            selector = (vid, coordinates(pos) if pos is not None else None)
            require(selector not in seen, f"重复引用 {vid} {pos}")
            seen.add(selector)
        if locked:
            valid_path(item["path"])
            require(SHA.fullmatch(item["file_sha256"]) and isinstance(item["text_sha256"], list)
                    and len(item["text_sha256"]) == len(item.get("ranges", [None]))
                    and all(SHA.fullmatch(h) for h in item["text_sha256"]), f"摘要不符 {vid}")
    return data


def write(path, data):
    validate(data, "commit" in data)
    def line(key, value):
        return f"{key} = " + json.dumps(value, ensure_ascii=False)
    lines = [line(k, v) for k, v in data.items() if k != "references"]
    for ref in data["references"]:
        lines.extend(("", "[[references]]", *(line(k, v) for k, v in ref.items())))
    atomic(path, ("\n".join(lines) + "\n").encode())


def load(project, locked=False):
    require(tomllib is not None, "Python 3.10 读取 TOML 需要 tomli，请先安装本项目")
    path = Path(project) / ("law.lock" if locked else "law.toml")
    with path.open("rb") as stream:
        return validate(tomllib.load(stream), locked)


def declaration(ref):
    return {k: ref[k] for k in ("version_id", "ranges") if k in ref}


def load_pair(project):
    spec, lock = load(project), load(project, True)
    require(spec["references"] == [declaration(row) for row in lock["references"]],
            "law.toml 与 law.lock 的版本或位置不同，请审查并更新锁文件")
    return spec, lock


def read_doc(source, commit, key, path, sha):
    doc = Document.parse(source.blob(commit, path, sha), key)
    doc.require_official()
    return doc


def selections(doc, ref):
    if "ranges" not in ref:
        yield None, None, doc.body.text
        return
    for position in ref["ranges"]:
        a, b = doc.body.bounds(position)
        yield position, (a, b), doc.body.text[a:b]


def lock_refs(source, spec, commit):
    keys = {r["version_id"] for r in spec["references"]}
    paths = source.resolve(commit, keys)
    require(keys <= paths.keys(), f"指定提交的官方原文索引缺少 {sorted(keys - paths.keys())}")
    refs = []
    for ref in spec["references"]:
        key = ref["version_id"]
        path, sha = paths[key]
        doc = read_doc(source, commit, key, path, sha)
        hashes = [digest(s) for _, _, s in selections(doc, ref)]
        refs.append(dict(ref, path=path, file_sha256=sha, text_sha256=hashes))
    return validate(dict(BASE, commit=commit, references=refs), True)


def checked(source, lock):
    """Offline verification does not consult a mutable remote index."""
    for row in lock["references"]:
        doc = read_doc(source, lock["commit"], row["version_id"], row["path"], row["file_sha256"])
        parts = list(selections(doc, row))
        require([digest(text) for _, _, text in parts] == row["text_sha256"],
                f"引用片段摘要不符 {row['version_id']}")
        yield row, doc, parts


def inspect(source, spec, lock, include_text=False):
    verified = list(checked(source, lock))
    records, status = source.errata()
    hits, refs = [], []
    for row, doc, parts in verified:
        for pos, bounds, text in parts:
            identity = {"版本编号": row["version_id"], "位置": pos}
            for item in records:
                if affected(item, doc, lock["commit"], bounds, whole_lines=bool(pos and LINES.fullmatch(pos))):
                    hits.append({**identity, "勘误记录": item})
            entry = {**identity, "片段摘要": digest(text), "来源": doc.meta["来源"]}
            if include_text:
                entry["原文"] = text
            refs.append(entry)
    mode = spec.get("errata", "error")
    if hits and mode == "error":
        outcome = "阻断"
    elif hits or status["来源"] == "未检查":
        outcome = "告警"
    else:
        outcome = "通过"
    return {"提交": lock["commit"], "引用": refs, "勘误检查": status, "命中": hits, "结果": outcome}


def changes(source, spec, old, commit):
    """Build a reviewable candidate only for exact or unambiguously relocated fragments."""
    before = {(row["version_id"], pos): (row, text)
              for row, _, parts in checked(source, old) for pos, _, text in parts}
    paths = source.resolve(commit, {r["version_id"] for r in spec["references"]})
    report, refs = [], []
    for ref in spec["references"]:
        key = ref["version_id"]
        target = read_doc(source, commit, key, *paths[key]) if key in paths else None
        positions = []
        for pos in ref.get("ranges", [None]):
            previous = before.pop((key, pos), None)
            info = {"版本编号": key, "位置": pos}
            new_pos = pos
            if target is None:
                status = "目标版本缺失"
            elif previous is None:
                if pos is not None:
                    target.body.bounds(pos)
                status = "新增"
            else:
                row, text = previous
                if pos is not None:
                    new_pos = target.body.relocate(text, pos)
                if pos is not None and new_pos is None:
                    status = "需确认"
                    index = target.body.text.find(text)
                    repeated = index >= 0 and target.body.text.find(text, index + 1) >= 0
                    info["原因"] = "多个匹配" if repeated else "原文片段或行边界已变化"
                    try:
                        new_text = target.body.select(pos)
                    except ValueError:
                        new_text = ""
                    info["同位置差异"] = diff(text, new_text)
                elif new_pos != pos:
                    status, info["建议位置"] = "重定位", new_pos
                elif pos is None and target.body.text != text:
                    status, info["差异"] = "需确认", diff(text, target.body.text)
                else:
                    status = "文件变化但片段一致" if row["file_sha256"] != target.file_sha256 else "一致"
                if row["path"] != paths[key][0]:
                    info["新路径"] = paths[key][0]
            report.append({**info, "状态": status})
            if new_pos:
                positions.append(new_pos)
        refs.append(dict(ref, ranges=positions) if positions else ref.copy())
    for key, pos in before:
        report.append({"版本编号": key, "位置": pos, "状态": "移除"})
    ready = all(r["状态"] not in ("目标版本缺失", "需确认") for r in report)
    return report, dict(spec, references=refs) if ready else None


def diff(old, new):
    return "\n".join(unified_diff(old.split("\n"), new.split("\n"), "锁定原文", "候选原文", lineterm=""))
