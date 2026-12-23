"""Validate and invert the event arrays that live on the instruments creating them."""
import json
from collections import defaultdict
from datetime import date
from functools import lru_cache
from pathlib import Path

from .body import Document, digest, require, unique
from .errata import validate
from .source import ERRATA

KINDS = {
    "制定", "通过", "批准", "公布", "施行", "实施", "修订", "修正", "废止", "失效", "解释",
    "授权", "暂时调整适用", "暂停适用", "恢复适用", "延期", "更名", "重新公布", "过渡", "期限届满",
}
FIELDS = {"类型", "日期", "截至日期", "日期规则", "地域", "条件", "说明", "目标文献", "目标版本",
          "变更前版本", "变更后版本", "范围", "范围摘要", "依据位置", "依据摘要"}


def iso(day):
    require(isinstance(day, str) and date.fromisoformat(day).isoformat() == day, f"日期格式错误 {day}")
    return day


def as_list(value):
    return value if isinstance(value, list) else [value]


def fragments(body, positions, hashes):
    """The same syntax and byte digest as an external dependency, scoped to one version."""
    spans, checksums = as_list(positions), as_list(hashes)
    require(spans and len(spans) == len(checksums), "引用位置和摘要需要逐一对应")
    texts = []
    last = 0
    for position, checksum in zip(spans, checksums):
        start, stop = body.bounds(position)
        require(last <= start, f"位置重叠或顺序错误 {position}")
        text = body.text[start:stop]
        require(digest(text) == checksum, f"原文与位置摘要不一致 {position}，请核对位置和原文")
        texts.append(text)
        last = stop
    return texts


def targets(event):
    """Never apply version-specific evidence indiscriminately to the whole document."""
    if "目标版本" in event:
        return [event["目标版本"]]
    versions = [event[k] for k in ("变更前版本", "变更后版本") if k in event]
    return versions or [event["目标文献"]]


def validate_event(event, source, paths, docs, load):
    require(isinstance(event, dict) and set(event) <= FIELDS and event.get("类型") in KINDS,
            "未知事件类型或字段")
    require(all(isinstance(v, str) and v.strip() for k, v in event.items()
                if k not in {"范围", "范围摘要", "依据位置", "依据摘要"}), "事件字段须为非空字符串")
    require(("目标文献" in event) != ("目标版本" in event), "须指定一个目标文献或目标版本")
    if "目标文献" in event:
        require(event["目标文献"] in docs, f"目标文献不存在 {event['目标文献']}")
    else:
        require(event["目标版本"] in paths, f"目标版本不存在 {event['目标版本']}")
    if "变更前版本" in event or "变更后版本" in event:
        require(event["类型"] in ("修正", "修订") and "目标文献" in event, "版本关联须指向被修正或修订的文献")
        for key in targets(event):
            require(key in paths and key.rsplit("@", 1)[0] == event["目标文献"], f"变更版本与文献不符 {key}")
        require(event.get("变更前版本") != event.get("变更后版本"), "变更前后版本相同")
    day = event.get("日期")
    if day is None and "日期规则" not in event:
        require(event["类型"] in {"修正", "修订", "废止", "施行", "实施"},
                "该事件须明示日期或日期规则，不能套用依据文献施行日期")
        day = source.meta.get("施行日期")
    require(day or event.get("日期规则"), "未给出日期、日期规则或依据文献的施行日期")
    if day:
        iso(day)
    if "截至日期" in event:
        require(day and day <= iso(event["截至日期"]), "事件日期区间无效")
    require("依据位置" in event and "依据摘要" in event, "缺少依据位置或摘要")
    quotes = fragments(source.body, event["依据位置"], event["依据摘要"])
    if "范围" in event or "范围摘要" in event:
        require("目标版本" in event and "范围" in event and "范围摘要" in event, "局部范围须指定目标版本、位置和摘要")
        target = load(event["目标版本"])
        target.require_official()
        fragments(target.body, event["范围"], event["范围摘要"])
    return quotes


def build(paths, authorities):
    """Lookup by authoring version, affected document, and affected version."""
    docs = {k.rsplit("@", 1)[0] for k in paths}
    links = defaultdict(list)

    @lru_cache(maxsize=128)
    def load(key):
        return Document.parse(paths[key].read_bytes(), key)

    for vid in sorted(authorities):
        require(vid in paths, f"依据版本缺失 {vid}")
        source = load(vid)
        source.require_official()
        events = source.meta.get("立法事件")
        require(isinstance(events, list) and events, f"{vid} 立法事件须为非空数组")
        seen = set()
        for n, event in enumerate(events, 1):
            number = f"{vid}#{n}"
            try:
                quotes = validate_event(event, source, paths, docs, load)
                fingerprint = json.dumps(event, sort_keys=True)
                require(fingerprint not in seen, "同一事件重复登记")
                seen.add(fingerprint)
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{number} {exc}") from exc
            record = dict(event, 事件引用=number, 依据版本=vid, 依据原文=quotes, 依据来源=source.meta["来源"])
            if "日期" not in event and "日期规则" not in event:
                record["依据文献施行日期"] = source.meta["施行日期"]
            for key in dict.fromkeys([vid, *targets(event)]):
                links[key].append(record)
    return links


def check(docs):
    paths = {m["版本编号"]: Path(path) for path, m in docs.items()}
    build(paths, [m["版本编号"] for m in docs.values() if "立法事件" in m])
    validate(json.loads(Path(ERRATA).read_text(), object_pairs_hook=unique))
