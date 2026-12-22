"""Errata identify an erroneous body across commits, then the affected portion of it."""
import re
from difflib import SequenceMatcher

from .body import COMMIT, SHA, coordinates, digest, require

REQUIRED = {"版本编号", "错误正文摘要", "受影响提交", "位置", "原文", "更正为", "依据"}
OPTIONAL = {"修复提交", "引入提交"}


def validate(data):
    require(isinstance(data, dict) and set(data) == {"格式版本", "勘误"} and data["格式版本"] == 1
            and isinstance(data["勘误"], list), "勘误清单的格式不符")
    seen = set()
    for item in data["勘误"]:
        require(isinstance(item, dict) and REQUIRED <= item.keys() <= REQUIRED | OPTIONAL,
                f"勘误字段不符 {item}")
        for key, value in item.items():
            if key != "受影响提交":
                require(isinstance(value, str) and (value or key == "更正为"), f"勘误字段无效 {key}")
        commits = item["受影响提交"]
        require(isinstance(commits, list) and all(isinstance(c, str) and COMMIT.fullmatch(c) for c in commits)
                and len(set(commits)) == len(commits), "受影响提交无效")
        for k in OPTIONAL & item.keys():
            require(COMMIT.fullmatch(item[k]), f"{k} 应为完整的提交号")
        require(item.get("修复提交") not in commits and SHA.fullmatch(item["错误正文摘要"])
                and re.fullmatch(r"CN-[^@]+@\d{4}-\d\d-\d\d", item["版本编号"]), "勘误版本信息无效")
        pos = item["位置"]
        require(item["原文"] != item["更正为"], f"更正内容无变化 {pos}")
        key = item["版本编号"], item["错误正文摘要"], coordinates(pos)
        require(key not in seen, f"重复勘误 {key}")
        seen.add(key)
    return data["勘误"]


def affected(item, doc, commit, bounds, *, whole_lines=False):
    """Whole documents match any correction. Fragments match changed text within their boundaries."""
    if item["版本编号"] != doc.meta["版本编号"]:
        return False
    if digest(doc.body.text) != item["错误正文摘要"]:
        require(commit not in item["受影响提交"] and commit != item.get("引入提交"),
                "勘误记录的提交与正文摘要矛盾")
        return False
    a, b = doc.body.bounds(item["位置"])
    before, after = item["原文"], item["更正为"]
    require(doc.body.text[a:b] == before, f"勘误位置与错误原文不符 {item['位置']}")
    if bounds is None:
        return True
    lo, hi = bounds
    # A correction can quote context on both sides. Unchanged context must not block a build.
    if hi <= a or lo >= b:
        return False
    for op, i, j, x, y in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if op != "equal" and lo < a + j and hi > a + i:
            return True
        if whole_lines and op == "insert":
            # The outer boundaries of an explicit character range exclude adjacent insertions.
            # A whole-line reference includes a missing word at either end of that line.
            if lo == a + i and not after[x:y].endswith("\n"):
                return True
            if hi == a + i and not after[x:y].startswith("\n"):
                return True
    return False
