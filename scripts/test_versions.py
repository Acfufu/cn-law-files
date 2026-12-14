from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import versions
from versions import folder_name, navigation


class Navigation(unittest.TestCase):
    def test_portable_folder(self):
        self.assertEqual(folder_name("示例法"), "示例法")
        prefix = "示例" * 60
        self.assertLessEqual(len(folder_name(prefix).encode()), 255)
        self.assertNotEqual(folder_name(prefix + "甲"), folder_name(prefix + "乙"))
        self.assertNotIn("/", folder_name("示/例"))

    def test_pages(self):
        with tempfile.TemporaryDirectory() as tmp, patch("versions.ROOT", Path(tmp)):
            root = Path(tmp)
            entries = [(root / "法律" / t, t, "机关", 1) for t in ("甲", "乙")]
            navigation({"法律": entries}, 2, 2, True, size=1)
            page = root / "索引/法律/2/README.md"
            self.assertIn("[乙](../../../", page.read_text())
            self.assertIn("2/README.md", (root / "INDEX.md").read_text())
            navigation({"法律": entries}, 2, 2, True)
            self.assertFalse(page.exists())
            navigation({"法律": entries}, 2, 2, False)


class TitleVariants(unittest.TestCase):
    def record(self, name, authority="甲", distinct=False, aliases=()):
        code = versions.doc_id("司法解释", name, authority if distinct else None)
        meta = {"类别": "司法解释", "文献编号": code, "名称": name, "首次正式名称": name,
                "历史名称": list(aliases), "制定机关": authority, "同名区分": distinct}
        versions.check_registry(meta)
        return meta

    def test_conflicting_titles(self):
        for left, right in [("关于《法律》", "关于〈法律〉"), ("解释(八)", "解释（八）"),
                            ("甲、乙解释", "甲乙解释"), ("标题:说明", "标题：说明"),
                            ("甲 —— 乙", "甲—乙"), ("甲　乙", "甲乙")]:
            with self.subTest(left=left), self.assertRaisesRegex(ValueError, "名称或历史名称冲突"):
                versions.check_names([self.record(left), self.record(right)])

    def test_alias_across_documents(self):
        with self.assertRaisesRegex(ValueError, "合并同一文献"):
            versions.check_names([self.record("新题名", aliases=["原题名（一）"]), self.record("原题名(一)")])

    def test_distinct_authorities(self):
        one = self.record("规定（一）", "甲", True)
        versions.check_names([one, self.record("规定(一)", "乙", True)])
        with self.assertRaisesRegex(ValueError, "同名文献须追加制定机关"):
            versions.check_names([one, self.record("规定(一)", "乙")])

    def test_nested_and_same_document_aliases(self):
        title = "最高人民法院《关于适用〈中华人民共和国保险法〉若干问题的解释（三）》"
        meta = self.record(title, aliases=[title.replace("（三）", "(三)")])
        versions.check_names([meta, self.record("关于修改" + title + "的决定")])
        self.assertEqual(meta["名称"], title)
        self.assertEqual(meta["文献编号"], "CN-SFJS-" + title)

    def test_lookup(self):
        import json
        with tempfile.TemporaryDirectory() as tmp, patch("versions.ROOT", Path(tmp)):
            meta = self.record("新名称", aliases=["早期规定（一）"])
            file = Path(tmp) / "metadata.yaml"
            file.write_text("".join(f"{k}: {json.dumps(v)}\n" for k, v in meta.items()))
            self.assertEqual(list(versions.lookup("早期规定(一)")), [(meta["文献编号"], "甲", file)])
            self.assertEqual(list(versions.lookup("早期规定(一)", "法律")), [])

    def test_status_suffixes(self):
        for suffix in ("（失效）", "(已失效)", "（废止）", " ( 已废止 )"):
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, "名称或历史名称冲突"):
                versions.check_names([self.record("示例规定"), self.record("示例规定" + suffix)])
        for name in ("关于废止示例规定的决定", "示例规定（2018）", "示例规定（一）", "示例规定（失效）说明"):
            self.assertEqual(versions.title_key(name), name)
