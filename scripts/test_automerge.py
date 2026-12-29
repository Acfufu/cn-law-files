import io
import json
import os
import subprocess
import unittest
from unittest.mock import patch

import automerge as auto
import board


class Official(unittest.TestCase):
    path = "corpus/法律/示例/versions/2020-01-01.md"
    text = """---
名称: "示例"
获取方式: "官方原文"
校对状态: "机器校验"
来源: "https://www.gov.cn/example.html"
---
# 示例
第一条 正文
"""

    def setUp(self):
        # Actions runner 恒定带 `GITHUB_ACTIONS=true`，身份闸在该语境整体跳过；
        # 不钉住它，本地绿、CI 红（调用序号与放行结果都会错位）。
        patcher = patch.dict(os.environ, {"GITHUB_ACTIONS": ""})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_progress(self):
        for text in ("待拆目", "全文 1/2", "全文 1/1 · 独立文件 0/1"):
            self.assertFalse(board.complete(text))
        self.assertTrue(board.complete("全文 1/1 · 独立文件 2/2"))
        self.assertTrue(board.complete("504/504 · 官方 504 · OCR 0"))

    @patch.object(auto, "download", return_value="<title>示例</title><p>第一条　正文</p>".encode())
    def test_source(self, download):
        auto.eligible({self.path: "A"}, None, lambda _: self.text)
        for old, new in [("官方原文", "OCR"), ("正文", "待核"), ("正文", "错字"),
                         ("www.gov.cn", "www.gov.cn.example.org")]:
            with self.assertRaises(ValueError):
                auto.verify(self.text.replace(old, new))
        self.assertEqual(download.call_count, 2)

    def test_mixed(self):
        for changes in [{self.path: "M"}, {self.path: "A", "scripts/check.py": "M"},
                        {self.path: "A", "README.md": "M"}, {self.path: "A", "extra": "D"}]:
            with self.assertRaises(ValueError):
                auto.eligible(changes, lambda _: "原说明", lambda _: "新说明")

    def test_generated_dist_allowed(self):
        with patch.object(auto, "download",
                          return_value="<title>示例</title><p>第一条　正文</p>".encode()):
            auto.eligible({self.path: "A", "dist/article_index.jsonl": "A",
                           "dist/summary.json": "M",
                           "dist/corpus/示例法/第001条.md": "A"},
                          None, lambda _: self.text)

    @patch.object(auto, "run")
    def test_skip(self, run):
        for draft, base in [(True, "main"), (False, "work/B001/01")]:
            run.return_value = json.dumps(dict(draft=draft, state="open", base=dict(ref=base)))
            self.assertFalse(auto.merge(1))
        self.assertEqual(run.call_count, 2)

    @patch.object(auto, "run")
    def test_skip_stale_workflow(self, run):
        run.return_value = json.dumps(dict(draft=False, state="open", base=dict(ref="main"),
                                           head=dict(sha="new")))
        self.assertFalse(auto.merge(1, "old"))
        run.assert_called_once()

    @patch.object(auto, "eligible")
    @patch.object(auto, "run")
    def test_merge_only_checked_commit(self, run, eligible):
        pr = dict(draft=False, state="open", base=dict(ref="main", sha="a"),
                  head=dict(sha="b"), changed_files=1, mergeable_state="clean",
                  user=dict(login="laazy"))
        for result, head in [("failure", "b"), ("success", "c"), ("success", "b")]:
            checks = dict(check_runs=[dict(app=dict(id=15368), name="check",
                                           status="completed", conclusion=result)])
            run.side_effect = [json.dumps(pr), json.dumps(dict(login="Acfufu")), "", "a",
                               f":000000 100644 000 bbb A\0{self.path}\0",
                               json.dumps(checks), json.dumps(dict(pr, head=dict(sha=head))), ""]
            if result == "success" and head == "b":
                self.assertTrue(auto.merge(1))
                self.assertEqual(run.call_args.args[-2:], ("--match-head-commit", "b"))
            else:
                with self.assertRaises(ValueError):
                    auto.merge(1)
                self.assertNotIn("merge", run.call_args.args)

    @patch.object(auto, "eligible")
    @patch.object(auto, "run")
    def test_merge_skips_pr_without_version_files(self, run, eligible):
        pr = dict(draft=False, state="open", base=dict(ref="main", sha="a"),
                  head=dict(sha="b"), changed_files=2, mergeable_state="clean",
                  user=dict(login="laazy"))
        run.side_effect = [json.dumps(pr), json.dumps(dict(login="Acfufu")), "", "a",
                           ":000000 100644 000 bbb M\0scripts/check.py\0"
                           ":000000 100644 000 bbb M\0README.md\0"]
        self.assertFalse(auto.merge(1))
        eligible.assert_not_called()
        self.assertEqual(run.call_count, 5)

    def pr_fixture(self, author="Acfufu"):
        return dict(draft=False, state="open", base=dict(ref="main", sha="a"),
                    head=dict(sha="b"), changed_files=1, mergeable_state="clean",
                    user=dict(login=author))

    def merge_calls(self, actor, author="Acfufu", with_actor=True):
        """从取 PR 到落合并命令的完整桩数据；with_actor=False 用于 CI 语境。"""
        pr = self.pr_fixture(author)
        checks = dict(check_runs=[dict(app=dict(id=15368), name="check",
                                       status="completed", conclusion="success")])
        out = [json.dumps(pr)]
        if with_actor:
            out.append(json.dumps(dict(login=actor)))
        out += ["", "a", f":000000 100644 000 bbb A\0{self.path}\0",
                json.dumps(checks), json.dumps(pr), ""]
        return out

    @patch.object(auto, "eligible")
    @patch.object(auto, "run")
    def test_author_cannot_merge_own_pr(self, run, eligible):
        run.side_effect = [json.dumps(self.pr_fixture()), json.dumps(dict(login="Acfufu"))]
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "自开自合"):
                auto.merge(1)
        self.assertEqual(run.call_count, 2)  # 身份不符就早退，不付 git fetch 与逐份复核
        eligible.assert_not_called()

    @patch.object(auto, "eligible")
    @patch.object(auto, "run")
    def test_login_case_insensitive_self_merge_still_refused(self, run, eligible):
        run.side_effect = [json.dumps(self.pr_fixture("Acfufu")), json.dumps(dict(login="acfufu"))]
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "自开自合"):
                auto.merge(1)

    @patch.object(auto, "eligible")
    @patch.object(auto, "run")
    def test_other_account_may_merge(self, run, eligible):
        run.side_effect = self.merge_calls("laazy", author="Acfufu")
        with patch.dict(os.environ, {}, clear=True):
            self.assertTrue(auto.merge(1))
        self.assertIn("merge", run.call_args.args)

    @patch.object(auto, "eligible")
    @patch.object(auto, "run")
    def test_self_merge_escape_is_recorded(self, run, eligible):
        run.side_effect = self.merge_calls("Acfufu", author="Acfufu")
        with patch.dict(os.environ, {auto.ALLOW_SELF_MERGE: "1"}), \
                patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertTrue(auto.merge(1))
        self.assertIn("放行作者本人合并", out.getvalue())

    @patch.object(auto, "eligible")
    @patch.object(auto, "run")
    def test_actions_context_skips_identity_lookup(self, run, eligible):
        """CI 凭据是 workflow bot，不是作者本人；取身份失败也不该停摆自动合并。"""
        run.side_effect = self.merge_calls("github-actions", author="Acfufu", with_actor=False)
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            self.assertTrue(auto.merge(1))
        for call in run.call_args_list:
            self.assertNotIn("user", call.args)

    @patch.object(auto, "eligible")
    @patch.object(auto, "run")
    def test_unresolved_actor_blocks_local_merge(self, run, eligible):
        run.side_effect = [json.dumps(self.pr_fixture()),
                           subprocess.CalledProcessError(1, "gh")]
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(subprocess.CalledProcessError):
                auto.merge(1)
        eligible.assert_not_called()

    @patch.object(auto, "merge", side_effect=[True, ValueError("路径不在白名单"), False])
    @patch.object(auto, "pull_requests", return_value=[7, 8, 9])
    def test_batch_records_each_pr_instead_of_aborting(self, pulls, merge):
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(auto.batch("0" * 40), [8])
        log = out.getvalue()
        self.assertEqual(merge.call_count, 3)
        for marker in ("#7 已合并", "#8 拒：ValueError: 路径不在白名单", "#9 跳过"):
            self.assertIn(marker, log)

    @patch.object(auto, "merge",
                  side_effect=[subprocess.CalledProcessError(1, "gh"), False])
    @patch.object(auto, "pull_requests", return_value=[7, 8])
    def test_batch_accounts_a_subprocess_failure(self, pulls, merge):
        """CalledProcessError 不是 OSError：窄捕获会让整批在此处中断。"""
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(auto.batch("0" * 40), [7])
        self.assertIn("CalledProcessError", out.getvalue())
        self.assertEqual(merge.call_count, 2)

    @patch.object(auto, "run")
    def test_pull_requests_filters_stale_and_non_main(self, run):
        """commits/<sha>/pulls 对 Fork 提交返回空，须从开启 PR 列表按 head.sha 过滤。"""
        def pr(number, **over):
            out = dict(number=number, state="open", base=dict(ref="main"), head=dict(sha="b"))
            out.update(over)
            return out
        run.return_value = "\n".join(json.dumps(x) for x in [
            pr(1), pr(2, state="closed"), pr(3, base=dict(ref="dev")), pr(4, head=dict(sha="a"))])
        self.assertEqual(auto.pull_requests("b"), [1])
        self.assertIn("pulls?state=open&base=main", run.call_args[0][-1])
        self.assertIn("--paginate", run.call_args[0])

    def test_cli_batch_exits_red_only_for_rejections(self):
        with patch.object(auto, "batch", return_value=[]), patch("sys.stdout", new_callable=io.StringIO):
            self.assertIsNone(auto.main(["--batch", "0" * 40]))
        with patch.object(auto, "batch", return_value=[7, 9]), self.assertRaises(SystemExit) as caught:
            auto.main(["--batch", "0" * 40])
        self.assertIn("2 份被拒 7 9", str(caught.exception))

    def test_cli_requires_exactly_one_target(self):
        for argv in ([], ["7", "--batch", "0" * 40]):
            with patch("sys.stderr", new_callable=io.StringIO):
                with self.assertRaises(SystemExit) as caught:
                    auto.main(argv)
            self.assertEqual(caught.exception.code, 2)

    @patch.object(auto, "merge", side_effect=ValueError("路径不在白名单"))
    def test_cli_single_pr_reports_rejection(self, merge):
        with self.assertRaises(SystemExit) as caught:
            auto.main(["7", "--sha", "b"])
        self.assertIn("路径不在白名单", str(caught.exception))

    def test_official_replacement(self):
        url = "https://flk.npc.gov.cn/detail?id=ab12"
        old = f'---\n名称: "示例"\n版本: "2020-01-01"\n官网链接: "{url}"\n来源: "旧稿"\n获取方式: "文本提取"\n校对状态: "待核验"\n---\n# 示例\n旧内容'
        new = old.replace('来源: "旧稿"', f'原来源: "旧稿"\n来源: "{url}"\n获取日期: "2026-12-14"')
        new = new.replace("文本提取", "官方原文").replace("待核验", "机器校验").replace("旧内容", "2020年1月1日通过\n第一条 正文")

        def source(text):
            rest = text.split("\n---\n", 1)[1].strip().split("\n", 1)[1]
            return "示例 " + auto.compact(rest)

        def check(text, fetched=None):
            with patch.object(auto, "npc_text", return_value=fetched or source(text)):
                auto.eligible({self.path: "M"}, lambda _: old, lambda _: text)
        check(new)
        for x, y in [("2020年", "2019年"), ("旧稿", "无出处"),
                     ("ab12", "abcd"), ("通过", "通过2024年1月1日修订")]:
            with self.assertRaises(ValueError):
                check(new.replace(x, y))
        with self.assertRaises(ValueError):
            check(new.replace("正文", "片段"), fetched=source(new))
        with self.assertRaises(ValueError):
            auto.replacement(new, new)

    def test_replacement_caption_dates(self):
        url = "https://flk.npc.gov.cn/detail?id=ab12"
        old = f'---\n名称: "示例"\n版本: "2008-12-27"\n官网链接: "{url}"\n来源: "旧稿"\n获取方式: "文本提取"\n校对状态: "待核验"\n---\n# 示例\n旧内容'
        new = old.replace('来源: "旧稿"', f'原来源: "旧稿"\n来源: "{url}"\n获取日期: "2026-12-22"')
        new = new.replace("文本提取", "官方原文").replace("待核验", "机器校验")
        caption = "1984年3月12日通过 根据2008年12月27日决定第三次修正"
        multi = new.replace("旧内容", caption + "\n第一条 正文")
        auto.replacement(old, multi)

        def broken(x, y):
            return multi.replace(x, y)
        for x, y in [("2008年12月27日决定第三次修正", "2008年11月27日决定第三次修正"),
                     (caption, "2020年6月20日通过"),
                     (caption, "无日期题注")]:
            with self.assertRaises(ValueError):
                auto.replacement(old, broken(x, y))

    def test_replacement_caption_decision_rejected(self):
        url = "https://flk.npc.gov.cn/detail?id=ab12"
        old = f'---\n名称: "示例"\n版本: "2020-06-20"\n官网链接: "{url}"\n来源: "旧稿"\n获取方式: "文本提取"\n校对状态: "待核验"\n---\n# 示例\n旧内容'
        new = old.replace('来源: "旧稿"', f'原来源: "旧稿"\n来源: "{url}"\n获取日期: "2026-12-22"')
        new = new.replace("文本提取", "官方原文").replace("待核验", "机器校验")
        new = new.replace("旧内容", "2020年6月20日通过 2020年6月28日公布\n第一条 正文")
        with self.assertRaises(ValueError):
            auto.replacement(old, new)

    def test_docx_preview(self):
        import official
        meta = {"名称": "示例", "获取方式": "文本提取", "官网链接": "https://flk.npc.gov.cn/detail?id=ab12"}
        for tag in ("", "<w:tbl/>", "<w:drawing/>"):
            data = auto.BytesIO()
            with auto.ZipFile(data, "w") as z:
                z.writestr("word/document.xml", f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:t>示例</w:t></w:p>{tag}<w:p><w:t>全文</w:t></w:p></w:document>')
            with patch.object(auto, "download", side_effect=[b'{"data":{"url":"https://flkoss.obs-bj2.cucloud.cn/a"}}', data.getvalue()]):
                if tag:
                    with self.assertRaises(ValueError):
                        official.preview(meta)
                else:
                    self.assertEqual(official.preview(meta), "示例\n\n全文")

    def test_docx_non_zip(self):
        # 带 OLE2 魔数但只有 8 字节：走旧版 Word 回退后仍须拒（头部不完整），不得吐半截文本
        with patch.object(auto, "download", side_effect=[
                b'{"data":{"url":"https://flkoss.obs-bj2.cucloud.cn/a"}}',
                b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"]):
            with self.assertRaises(ValueError) as caught:
                auto.npc_text("ab12")
        self.assertIn("旧版 Word 头部不完整", str(caught.exception))

    def test_non_zip_non_ole2_still_rejected(self):
        # 既不是 zip 也不是 D0CF11E0：照旧报 zip 形态错误，不进旧版回退
        with patch.object(auto, "download", side_effect=[
                b'{"data":{"url":"https://flkoss.obs-bj2.cucloud.cn/a"}}',
                b"plain garbage, neither zip nor OLE2"]):
            with self.assertRaises(ValueError) as caught:
                auto.npc_text("ab12")
        self.assertIn("不是可解压的完整 zip", str(caught.exception))

    def docx(self, body, corrupt=False):
        data = auto.BytesIO()
        with auto.ZipFile(data, "w") as z:
            z.writestr("word/document.xml", body)
        raw = bytearray(data.getvalue())
        if corrupt:
            raw[raw.find(b"abc") + 1] ^= 0xFF
        return bytes(raw)

    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'

    def test_docx_soft_break_keeps_line_heads(self):
        """软换行 w:br / w:cr 必须成段：海南产品质量条例 51 个行首条号塌成 6 个就是这么来的。"""
        body = (f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f'<w:p><w:r><w:t>第一条　甲</w:t></w:r><w:r><w:br/><w:t>第二条　乙</w:t></w:r>'
                f'<w:r><w:cr/><w:t>第三条　丙</w:t></w:r></w:p></w:document>')
        with patch.object(auto, "download", side_effect=[
                b'{"data":{"url":"https://flkoss.obs-bj2.cucloud.cn/a"}}', self.docx(body)]):
            self.assertEqual(auto.npc_text("ab12"), "第一条　甲\n\n第二条　乙\n\n第三条　丙")

    def test_docx_soft_break_is_whitespace_only(self):
        """换行只能是空白级差异：CI 的 verify() 比的是 compact()，改了断段也不能动判定。"""
        joined = self.docx(f'<w:document {self.W}><w:p><w:r><w:t>第一条　甲</w:t></w:r>'
                           f'<w:r><w:t>乙</w:t></w:r></w:p></w:document>')
        broken = self.docx(f'<w:document {self.W}><w:p><w:r><w:t>第一条　甲</w:t></w:r>'
                           f'<w:r><w:br/><w:t>乙</w:t></w:r></w:p></w:document>')
        with patch.object(auto, "download", side_effect=[
                b'{"data":{"url":"https://flkoss.obs-bj2.cucloud.cn/a"}}', joined]):
            a = auto.npc_text("ab12")
        with patch.object(auto, "download", side_effect=[
                b'{"data":{"url":"https://flkoss.obs-bj2.cucloud.cn/a"}}', broken]):
            b = auto.npc_text("ab12")
        self.assertEqual(auto.compact(a), auto.compact(b))
        self.assertNotEqual(a, b, "断段没生效")

    def test_docx_bad_crc(self):
        body = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:p><w:t>abc</w:t></w:p></w:document>')
        with patch.object(auto, "download", side_effect=[
                b'{"data":{"url":"https://flkoss.obs-bj2.cucloud.cn/a"}}', self.docx(body, True)]):
            with self.assertRaises(ValueError) as caught:
                auto.npc_text("ab12")
        self.assertIn("不是可解压的完整 zip", str(caught.exception))

    def test_docx_bad_xml(self):
        with patch.object(auto, "download", side_effect=[
                b'{"data":{"url":"https://flkoss.obs-bj2.cucloud.cn/a"}}',
                self.docx(b'<w:document xmlns:w="http://schemas.openxmlformats.org/'
                          b'wordprocessingml/2006/main"><w:p><w:t>')]):
            with self.assertRaises(ValueError) as caught:
                auto.npc_text("ab12")
        self.assertIn("不是合法 XML", str(caught.exception))

    def test_docx_deflate_stream_error(self):
        import zlib
        import zipfile
        body = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:p><w:t>' + "lorem ipsum dolor " * 200 + "</w:t></w:p></w:document>").encode()
        data = auto.BytesIO()
        with auto.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", body)
        raw = bytearray(data.getvalue())
        info = auto.ZipFile(auto.BytesIO(bytes(raw))).getinfo("word/document.xml")
        start = 30 + len("word/document.xml") + len(info.extra)
        for offset in range(start + 1, start + 40, 13):
            broken = bytearray(raw)
            broken[offset] ^= 0xFF
            with patch.object(auto, "download", side_effect=[
                    b'{"data":{"url":"https://flkoss.obs-bj2.cucloud.cn/a"}}', bytes(broken)]):
                with self.assertRaises(ValueError) as caught:
                    auto.npc_text("ab12")
            self.assertIsInstance(caught.exception.__cause__, (zlib.error, auto.BadZipFile))

    def tampered(self, **fields):
        """One deflated entry whose header fields are rewritten in both records."""
        import struct
        import zipfile
        body = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:p><w:t>abc</w:t></w:p></w:document>')
        data = auto.BytesIO()
        with auto.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", body)
        raw = bytearray(data.getvalue())
        head = auto.ZipFile(auto.BytesIO(bytes(raw))).getinfo("word/document.xml").header_offset
        cent = bytes(raw).rfind(b"PK\x01\x02")
        for base, layout in ((head, {"comp": 8, "flag": 6, "extract": 4}),
                             (cent, {"comp": 10, "flag": 8, "extract": 6})):
            for name, offset in layout.items():
                if name in fields:
                    struct.pack_into("<H", raw, base + offset, fields[name])
        return bytes(raw)

    def assertUnsupported(self, blob, cause):
        with patch.object(auto, "download", side_effect=[
                b'{"data":{"url":"https://flkoss.obs-bj2.cucloud.cn/a"}}', blob]):
            with self.assertRaises(ValueError) as caught:
                auto.npc_text("ab12")
        self.assertIn("zip 形态无法读取", str(caught.exception))
        self.assertIsInstance(caught.exception.__cause__, cause)

    def test_docx_aes_entry(self):
        self.assertUnsupported(self.tampered(comp=99), NotImplementedError)

    def test_docx_encrypted_entry(self):
        self.assertUnsupported(self.tampered(flag=1), RuntimeError)

    def test_docx_strong_encryption(self):
        self.assertUnsupported(self.tampered(flag=0x40), NotImplementedError)

    def test_docx_unknown_version(self):
        self.assertUnsupported(self.tampered(extract=99), NotImplementedError)


def _u32(value):
    return value.to_bytes(4, "little")


def ole2_doc_streams(paragraphs, compressed=False, table_name="1Table", pad_table=True):
    """合成 Word97 的 WordDocument / Table 两条流：单片表、正文放在 0x800 起。

    pad_table=False 时 Table 流不足 4096 字节，会被容器按 mini 流存放，顺带覆盖 miniFAT 路径。
    """
    text = "".join(p + "\r" for p in paragraphs)
    if compressed:
        blob = text.encode("cp1252")
        fc = 0x40000000
    else:
        blob = text.encode("utf-16-le")
        fc = 0
    doc = bytearray(0x800)
    doc[0x0A:0x0C] = (0x0200 if table_name == "1Table" else 0x0000).to_bytes(2, "little")
    doc += blob
    doc += b"\x00" * 4096  # 撑过 mini 阈值，让 WordDocument 走普通扇区
    # Clx：0x02 + lcb + PlcPcd（n=1：CP 两个 u32，PCD 一个 8 字节，fc 在 pcd 偏移 2）
    plc = _u32(0) + _u32(len(text)) + b"\x02\x00" + (fc + 0x800).to_bytes(4, "little") + b"\x00" * 2
    clx = b"\x02" + _u32(len(plc)) + plc
    doc[0x1A2:0x1A6] = _u32(0)
    doc[0x1A6:0x1AA] = _u32(len(clx))
    table = bytearray(clx)
    if pad_table:
        table += b"\x00" * (4096 - len(table))
    return bytes(doc), bytes(table)


def ole2_container(streams, sector=4096, mini=64, cutoff=4096):
    """组装最小合法 OLE2：头 + 单扇区 FAT + 单扇区目录 + 普通流 + mini 容器 + miniFAT。

    扇区 n 的内容位于文件 512 + n*sector 处；目录平铺 128 字节项，不走红黑树指针。
    """
    normal = {k: v for k, v in streams.items() if len(v) >= cutoff}
    small = {k: v for k, v in streams.items() if 0 < len(v) < cutoff}
    packed = bytearray()
    units, starts = {}, {}
    for name, v in small.items():
        starts[name] = len(packed) // mini
        packed += v + b"\x00" * (-len(v) % mini)
    sector_bytes = {}  # sid -> 内容
    fat = {}  # sid -> 下一 sid
    sector_bytes[0] = None  # FAT 自身，稍后回填
    sector_bytes[1] = None  # 目录
    sid = 2
    entries = {}
    for name, v in normal.items():
        starts[name] = sid
        blocks = [v[i:i + sector] for i in range(0, max(len(v), 1), sector)]
        for i, block in enumerate(blocks):
            sector_bytes[sid + i] = block.ljust(sector, b"\x00")
            fat[sid + i] = sid + i + 1 if i + 1 < len(blocks) else auto.END_OF_CHAIN
        sid += len(blocks)
    container_start = auto.END_OF_CHAIN
    if packed:
        container_start = sid
        blocks = [packed[i:i + sector] for i in range(0, len(packed), sector)]
        for i, block in enumerate(blocks):
            sector_bytes[sid + i] = block.ljust(sector, b"\x00")
            fat[sid + i] = sid + i + 1 if i + 1 < len(blocks) else auto.END_OF_CHAIN
        sid += len(blocks)
    minifat_start = auto.END_OF_CHAIN
    if small:
        minifat_start = sid
        mf = bytearray()
        for name, v in small.items():
            count = -(-len(v) // mini)
            for i in range(count):
                mf += _u32(starts[name] + i + 1 if i + 1 < count else auto.END_OF_CHAIN)
        sector_bytes[sid] = bytes(mf).ljust(sector, b"\xff")[:sector]
        fat[sid] = auto.END_OF_CHAIN
        sid += 1

    def dir_entry(name, typ, start, size):
        encoded = name.encode("utf-16-le")
        e = bytearray(128)
        e[:len(encoded)] = encoded
        e[0x40:0x42] = (len(encoded) + 2).to_bytes(2, "little")
        e[0x42] = typ
        e[0x43] = 1
        e[0x44:0x50] = b"\xff" * 12  # 左右子与孩子指针全部置空
        e[0x74:0x78] = _u32(start)
        e[0x78:0x7C] = _u32(size & 0xFFFFFFFF)
        e[0x7C:0x80] = _u32(size >> 32)
        return bytes(e)

    d = bytearray()
    d += dir_entry("Root Entry", 5, container_start, len(packed))
    for name, v in streams.items():
        d += dir_entry(name, 2, starts[name], len(v))
    d += b"\x00" * (sector - len(d))
    sector_bytes[1] = bytes(d)
    fat[1] = auto.END_OF_CHAIN
    f = bytearray(sector)
    f[0:4] = _u32(0xFFFFFFFD)  # FATSECT
    for k in range(sector // 4):
        v = fat.get(k, auto.END_OF_CHAIN if k in sector_bytes else 0xFFFFFFFF)
        f[4 * k:4 * k + 4] = _u32(v)
    sector_bytes[0] = bytes(f)

    header = bytearray(512)
    header[0:8] = auto.OLE2_MAGIC
    header[0x18:0x1A] = b">\x00"
    header[0x1A:0x1C] = b"\x03\x00"
    header[0x1E:0x20] = {512: 9, 4096: 12}[sector].to_bytes(2, "little")
    header[0x20:0x22] = {64: 6, 128: 7}[mini].to_bytes(2, "little")
    header[0x2C:0x30] = _u32(1)  # numFatSects
    header[0x30:0x34] = _u32(1)  # firstDirSector
    header[0x38:0x3C] = _u32(cutoff)
    header[0x3C:0x40] = _u32(minifat_start)
    header[0x40:0x44] = _u32(1 if small else 0)
    header[0x44:0x48] = _u32(auto.END_OF_CHAIN)  # 无 DIFAT 链
    header[0x48:0x4C] = _u32(0)
    header[0x4C:0x50] = _u32(0)
    for k in range(1, 109):
        header[0x4C + 4 * k:0x50 + 4 * k] = b"\xff\xff\xff\xff"  # FREESECT
    body = b"".join(sector_bytes[k] for k in sorted(sector_bytes))
    return bytes(header) + body


class Ole2Doc(unittest.TestCase):
    """flk 忽略 format=docx 直接回 .doc 时的 Word97 回退：合成容器，不入库二进制。"""

    paras = ["示例条例", "（2020年1月1日会议通过 根据2021年6月1日决定修正）",
             "第一条　为了示例。", "第二条　正文​示例。"]
    cleaned = ["示例条例", "（2020年1月1日会议通过 根据2021年6月1日决定修正）",
               "第一条　为了示例。", "第二条　正文示例。"]

    def npc(self, blob):
        with patch.object(auto, "download", side_effect=[
                b'{"data":{"url":"https://flkoss.obs-bj2.cucloud.cn/a.doc"}}', blob]):
            return auto.npc_text("ab12")

    def test_ole2_uncompressed_piece(self):
        doc, table = ole2_doc_streams(self.paras)
        blob = ole2_container({"WordDocument": doc, "1Table": table})
        self.assertEqual(auto.ole2_text(blob), self.cleaned)
        # 零宽在 ole2_text 已剔除；npc_text 出口保持与 docx 路径同形：段落以空行分隔
        self.assertEqual(self.npc(blob), "\n\n".join(self.cleaned))

    def test_ole2_compressed_piece(self):
        doc, table = ole2_doc_streams(["Article One sample text.", "End."], compressed=True)
        blob = ole2_container({"WordDocument": doc, "1Table": table})
        self.assertEqual(auto.ole2_text(blob), ["Article One sample text.", "End."])

    def test_ole2_soft_break_splits_line(self):
        # \x0b 是 Word 软换行：塌行会复刻 docx 路径修过的行首条号塌陷，必须独立成行
        doc, table = ole2_doc_streams(["第二条　上句\x0b下句行首"])
        blob = ole2_container({"WordDocument": doc, "1Table": table})
        self.assertEqual(auto.ole2_text(blob), ["第二条　上句", "下句行首"])

    def test_ole2_mini_stream_table(self):
        doc, table = ole2_doc_streams(self.paras, pad_table=False)
        blob = ole2_container({"WordDocument": doc, "1Table": table})
        self.assertLess(len(table), 4096)  # 确认走的是 miniFAT 路径
        self.assertEqual(auto.ole2_text(blob), self.cleaned)

    def test_ole2_mini_container_root_size_zero(self):
        # WPS 真实回源文件形态：根条目大小写成 0，mini 容器链照旧承载数据，须按链读
        doc, table = ole2_doc_streams(self.paras, pad_table=False)
        blob = bytearray(ole2_container({"WordDocument": doc, "1Table": table}))
        blob[512 + 4096 + 0x78:512 + 4096 + 0x80] = b"\x00" * 8  # 根条目声明大小清零，起始扇区不动
        self.assertEqual(auto.ole2_text(bytes(blob)), self.cleaned)

    def test_ole2_table_gate(self):
        doc, table = ole2_doc_streams(["表格​\x07\x07\x07\x07行"])
        blob = ole2_container({"WordDocument": doc, "1Table": table})
        with self.assertRaises(ValueError) as caught:
            auto.ole2_text(blob)
        self.assertIn("含表格或嵌入对象", str(caught.exception))
        doc, table = ole2_doc_streams(["域尾\x05标记"])
        blob = ole2_container({"WordDocument": doc, "1Table": table})
        with self.assertRaises(ValueError):
            auto.ole2_text(blob)

    def test_ole2_truncated_or_bad_fat_raises(self):
        doc, table = ole2_doc_streams(self.paras)
        blob = ole2_container({"WordDocument": doc, "1Table": table})
        # 截掉后半：WordDocument 链走到文件外，必须抛，不得部分返回
        for cut in (len(blob) - 4096, len(blob) // 2, 512 + 4096):
            with self.assertRaises(ValueError):
                auto.ole2_text(blob[:cut])
        # 乱 FAT：把流起始扇区的后继改成越界编号
        raw = bytearray(blob)
        raw[512 + 4 * 3:512 + 4 * 3 + 4] = _u32(0x00FFFFFF)
        with self.assertRaises(ValueError):
            auto.ole2_text(bytes(raw))

    def test_docx_zero_width_stripped(self):
        body = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:p><w:t>示例​条‌例﻿</w:t></w:p>'
                '<w:p><w:t>第一条­　正文</w:t></w:p></w:document>')
        self.assertEqual(self.npc(self.docx_bytes(body)), "示例条例\n\n第一条　正文")

    @staticmethod
    def docx_bytes(body):
        data = auto.BytesIO()
        with auto.ZipFile(data, "w") as z:
            z.writestr("word/document.xml", body)
        return data.getvalue()


class MergeGate(unittest.TestCase):
    """最终闸三态：只有确认 clean 才允许 merge；unknown/null 有界重询且报错可区分原因。"""

    path = "corpus/法律/示例/versions/2020-01-01.md"

    def setUp(self):
        self.pr = dict(draft=False, state="open", base=dict(ref="main", sha="a"),
                       head=dict(sha="b"), changed_files=1, user=dict(login="contributor"))
        self.checks = json.dumps(dict(check_runs=[dict(app=dict(id=15368), name="check",
                                                        status="completed", conclusion="success")]))
        self.endpoint = f"repos/{board.REPO}/pulls/1"

    def make_run(self, finals):
        """finals：最终闸各次 `gh api pulls/1` 重询返回的 PR dict（耗尽后重复最后一个）。"""
        state = dict(pull_calls=0, finals=list(finals))

        def fake_run(*args):
            if args[:3] == ("gh", "pr", "merge"):
                state["merged"] = True
                return ""
            if args[:3] == ("gh", "api", "user"):
                # 身份闸：运行者是维护者而非作者，合并性用例走的是放行分支
                state["actor_calls"] = state.get("actor_calls", 0) + 1
                return json.dumps(dict(login="maintainer"))
            if args[:3] == ("gh", "api", self.endpoint):
                state["pull_calls"] += 1
                if state["pull_calls"] == 1:
                    return json.dumps(self.pr)
                finals = state["finals"]
                return json.dumps(finals[min(len(finals) - 1, state["pull_calls"] - 2)])
            if args[:2] == ("gh", "api") and args[2].endswith("check-runs"):
                return self.checks
            if args[0] == "git":
                if args[1] == "fetch":
                    return ""
                if args[1] == "merge-base":
                    return "a"
                return f":000000 100644 000 bbb A\0{self.path}\0"
            raise AssertionError(f"未预期调用 {args}")
        return fake_run, state

    def call_merge(self, finals):
        fake_run, state = self.make_run(finals)
        with patch.object(auto, "run", side_effect=fake_run), \
                patch.object(auto, "eligible"), \
                patch.dict(os.environ, {"GITHUB_ACTIONS": ""}), \
                patch.object(auto.time, "sleep") as sleep:
            try:
                result = auto.merge(1)
            except ValueError as exc:
                return exc, state, sleep
            return result, state, sleep

    def test_pending_then_clean_merges_after_bounded_retry(self):
        pending = dict(self.pr, mergeable=None, mergeable_state="unknown")
        clean = dict(self.pr, mergeable=True, mergeable_state="clean")
        result, state, sleep = self.call_merge([pending, clean])
        self.assertIs(result, True)
        self.assertTrue(state.get("merged"))
        self.assertEqual(sleep.call_count, 1)
        self.assertEqual(state["pull_calls"], 3)  # 首查 + 2 次终查

    def test_still_pending_times_out_with_dedicated_message(self):
        pending = dict(self.pr, mergeable=None, mergeable_state=None)
        exc, state, sleep = self.call_merge([pending])
        self.assertIsInstance(exc, ValueError)
        self.assertIn("合并性计算中超时", str(exc))
        self.assertNotIn("状态有变", str(exc))
        self.assertFalse(state.get("merged"))
        # 有界重询：首查 + MERGEABILITY_RETRIES 次终查；末次判定后不再空等
        self.assertEqual(state["pull_calls"], auto.MERGEABILITY_RETRIES + 1)
        self.assertEqual(sleep.call_count, auto.MERGEABILITY_RETRIES - 1)

    def test_conflict_raises_without_retry(self):
        dirty = dict(self.pr, mergeable=False, mergeable_state="dirty")
        exc, state, sleep = self.call_merge([dirty])
        self.assertIsInstance(exc, ValueError)
        self.assertIn("冲突", str(exc))
        self.assertFalse(state.get("merged"))
        self.assertEqual(sleep.call_count, 0)

    def test_head_change_raises_without_retry(self):
        moved = dict(self.pr, head=dict(sha="c"), mergeable=True, mergeable_state="clean")
        exc, state, sleep = self.call_merge([moved])
        self.assertIsInstance(exc, ValueError)
        self.assertIn("状态有变", str(exc))
        self.assertFalse(state.get("merged"))
        self.assertEqual(sleep.call_count, 0)

    def test_computed_but_not_clean_raises_without_retry(self):
        blocked = dict(self.pr, mergeable=True, mergeable_state="blocked")
        exc, state, sleep = self.call_merge([blocked])
        self.assertIsInstance(exc, ValueError)
        self.assertIn("blocked", str(exc))
        self.assertFalse(state.get("merged"))
        self.assertEqual(sleep.call_count, 0)

    def test_clean_merges_immediately_without_sleep(self):
        clean = dict(self.pr, mergeable=True, mergeable_state="clean")
        result, state, sleep = self.call_merge([clean])
        self.assertIs(result, True)
        self.assertEqual(sleep.call_count, 0)

