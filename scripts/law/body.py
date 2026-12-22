"""Parse an exact Git blob and resolve one-based, inclusive body coordinates."""
import json
import re
from bisect import bisect_right
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import urlsplit

NUMBER = r"[1-9][0-9]*"
LINES = re.compile(rf"\[({NUMBER})(?:, *({NUMBER}))?\]")
SPAN = re.compile(rf"\[({NUMBER}):({NUMBER}), *({NUMBER}):({NUMBER})\]")
MARK = "<!-- source -->"
SHA = re.compile("[0-9a-f]{64}")
COMMIT = re.compile("[0-9a-f]{40}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    return sha256(value if isinstance(value, bytes) else value.encode("utf-8")).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"重复字段 {key}")
        result[key] = value
    return result


def title_key(name):
    """Compare title variants without changing the source title or document ID."""
    folded = name.translate(str.maketrans("〈〉():", "《》（）："))
    folded = re.sub(r"[\s、\u200b\ufeff]+", "", folded)
    folded = re.sub(r"(?:（已?(?:失效|废止)）)+$", "", folded)
    return re.sub(r"[—―–]+|[-－]{2,}", "—", folded)


def fields(header):
    pairs = []
    for line in header.split("\n"):
        key, sep, raw = line.partition(": ")
        require(sep and re.fullmatch("[一-龥]+", key), f"元数据键无效 {key}")
        pairs.append((key, json.loads(raw, object_pairs_hook=unique)))
    return unique(pairs)


def coordinates(position):
    """Check the declaration even when the body has not been downloaded."""
    require(isinstance(position, str), "位置必须是字符串")
    lines = LINES.fullmatch(position)
    if lines:
        start, end = int(lines[1]), int(lines[2] or lines[1])
        require(start <= end, f"行号倒置 {position}")
        return start, None, end, None
    parts = SPAN.fullmatch(position)
    require(parts, f"无效位置 {position}")
    start, left, end, right = map(int, parts.groups())
    require((start, left) <= (end, right), f"位置倒置 {position}")
    return start, left, end, right


@dataclass(frozen=True)
class Body:
    text: str
    starts: tuple[int, ...]

    @classmethod
    def parse(cls, text):
        require(text.strip() and "\r" not in text and "\x00" not in text, "正文为空或换行格式异常")
        # A terminal LF closes the last line. It does not create another selectable line.
        starts = (0, *(m.end() for m in re.finditer("\n", text) if m.end() < len(text)))
        return cls(text, starts)

    def bounds(self, position):
        """Convert a public range to internal half-open Unicode offsets."""
        start, left, end, right = coordinates(position)
        require(end <= len(self.starts), f"行号越界 {position}")
        a = self.starts[start - 1]
        b = self.line_end(end)
        if left is not None:
            require(left <= self.line_end(start) - a and right <= b - self.starts[end - 1],
                    f"字符位置越界 {position}")
            a += left - 1
            b = self.starts[end - 1] + right
        require(a < b, f"引用为空或倒置 {position}")
        return a, b

    def line_end(self, line):
        return self.starts[line] - 1 if line < len(self.starts) else len(self.text.removesuffix("\n"))

    def select(self, position):
        a, b = self.bounds(position)
        return self.text[a:b]

    def position(self, a, b, *, whole_lines=True):
        first = bisect_right(self.starts, a)
        # When the final selected line is empty, b is both its start and its end.
        last = bisect_right(self.starts, b if self.text[b:b + 1] == "\n" else b - 1)
        if whole_lines and a == self.starts[first - 1] and b == self.line_end(last):
            return f"[{first}]" if first == last else f"[{first}, {last}]"
        return f"[{first}:{a - self.starts[first - 1] + 1}, {last}:{b - self.starts[last - 1]}]"

    def relocate(self, text, previous):
        """Only propose exact matches. Repeated text cannot establish a moved range."""
        try:
            if self.select(previous) == text:
                return previous
        except ValueError:
            pass
        start = self.text.find(text)
        if start < 0 or self.text.find(text, start + 1) >= 0:
            return None
        result = self.position(start, start + len(text), whole_lines=bool(LINES.fullmatch(previous)))
        if LINES.fullmatch(previous) and not LINES.fullmatch(result):
            # A one-line quote must not shrink to a matching prefix of a changed provision.
            return None
        try:
            return result if self.select(result) == text else None
        except ValueError:
            return None


@dataclass(frozen=True)
class Document:
    meta: dict
    body: Body
    file_sha256: str

    @classmethod
    def parse(cls, raw, expected=None):
        text = raw.decode("utf-8")
        header, sep, rest = text.partition("\n---\n")
        require(header.startswith("---\n") and sep and "\r" not in text, "版本文件头或换行异常")
        meta = fields(header[4:])
        key = meta["版本编号"]
        require(key == meta["文献编号"] + "@" + meta["版本"] and (expected is None or key == expected),
                f"版本编号不符 {key} / {expected}")
        prefix, sep, content = rest.partition(MARK + "\n\n")
        require(text.count(MARK) == 1 and sep and
                re.fullmatch(r"\n# [^\n]+\n\n> [^\n]+ ", prefix), f"{key} 正文来源标记缺失或歧义")
        require(prefix.startswith("\n# " + meta["名称"] + "\n"), f"{key} 标题不符")
        return cls(meta, Body.parse(content), digest(raw))

    def require_official(self):
        m = self.meta
        url = urlsplit(m["来源"])
        require(m["获取方式"] == "官方原文" and m["校对状态"] == "机器校验"
                and url.scheme in ("http", "https") and url.hostname,
                f'{m["版本编号"]} 需要官方原文且通过机器校验')
