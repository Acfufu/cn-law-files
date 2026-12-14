"""Public tasks derived from the version registry and corpus."""
import hashlib

from progress import targets
from versions import ROOT, fields, is_official

# Permanent pool numbers. A claim identifies a version within its pool.
POOLS = {
    "V001": "法律", "V002": "行政法规", "V003": "司法解释", "V004": "地方性法规",
    "V005": "宪法", "V006": "监察法规", "V007": "部门规章", "V008": "规范性文件",
    "V009": "自治条例和单行条例", "V010": "地方政府规章", "V011": "指导性案例",
    "V012": "典型案例", "V013": "法学文献",
}


def versions(root=ROOT):
    for path in root.rglob("versions/*.md"):
        with path.open() as stream:
            if stream.readline().strip() != "---":
                raise ValueError(path)
            header = []
            for line in stream:
                if line.strip() == "---":
                    break
                header.append(line)
        yield path, fields("".join(header))


def history(registry, actual, available, busy):
    for code, task in registry.items():
        if code not in available or code in busy:
            continue
        items = [*targets(task), *targets(task, True)]
        for vid, item in items:
            if vid in actual:
                continue
            result = {"任务号": code, "类型": "历史补收", "优先级": task["优先级"],
                      "名称": item.get("名称", task["名称"]), "版本编号": vid,
                      "目录依据": task["目录依据"], "来源线索": item["依据"]}
            if any(other != vid and row["依据"] == item["依据"] for other, row in items):
                result["提示"] = "此链接对应多个日期，请另查同版官方全文，不能用其他版本代替。"
            yield result


def official_task(path, meta, pool):
    if is_official(meta):
        return None
    vid = meta["版本编号"]
    tag = hashlib.sha256(vid.encode()).hexdigest()[:16]
    return {"任务号": f"{pool}-{tag}", "类型": "官方原文补全", "版本编号": vid,
            "路径": str(path), "日期依据": meta["日期依据"], "来源": meta["来源"],
            "官网线索": meta.get("官网链接"),
            "任务": "查找同版官方全文，直接提取到原路径并记录出处。检查日期、末条和附件，无法确认则保留原稿。"}
