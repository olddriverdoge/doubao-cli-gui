# -*- coding: utf-8 -*-
"""0.1.88：大文件走对象存储短链（```fetch），外加三处收口。

0.1.85 解决「读」、0.1.86 解决「写」，但「写」只能搬文本：正文不能含代码围栏、
不能是二进制、几 MB 的内容会把消息撑爆。0.1.88 给云端→本机补一条对象存储通道：
消息里只留短链，桥接按链取回、边下边算 sha1、先落临时文件再原子替换。

同一版收口的三处毛刺：
① ```write 正文补齐收尾换行，lines 与 wc -l 对齐；
② 协议里的 NONCE 示例换掉 $RANDOM（Termux 的 sh 下为空）；
③ 中间文件统一 .relaytmp 后缀，并在会话首轮回灌时清掉旧残渣。
"""
import hashlib
import http.server
import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


def make_session(**kwargs):
    config = dict(core.DEFAULT_CONFIG)
    config.update({"bin": sys.executable, "binArgs": ["tests/mock_doubao.py"],
                   "workspace": os.getcwd(), "timeout": 600, "profile": ""})
    config.update(kwargs)
    return core.Session(config, lambda event: None)


class FetchServer:
    """本地假 CDN：/ok 返回正文，/big 返回超限内容，其它 404。"""

    def __init__(self, body=b"payload\n", big=b""):
        self.body = body
        self.big = big
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if self.path.startswith("/ok"):
                    data = outer.body
                elif self.path.startswith("/big"):
                    data = outer.big
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass    # 客户端主动掐断（超限用例）不算测试失败

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def url(self, path="/ok"):
        return "http://127.0.0.1:%d%s" % (self.port, path)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class ExtractFetchCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_url_path_sha1(self):
        text = "```fetch\nhttps://aka.doubaocdn.com/s/abc  sub/a.bin  sha1=deadbeef\n```"
        out = core.extract_fetch_items(text, self.dir)
        self.assertEqual(out, [("https://aka.doubaocdn.com/s/abc".replace("abc", "abc"),
                                os.path.join(self.dir, "sub", "a.bin"), "deadbeef")])

    def test_bare_sha1_token(self):
        digest = "a" * 40
        text = "```fetch\nhttps://x/y.bin out.bin %s\n```" % digest
        out = core.extract_fetch_items(text, self.dir)
        self.assertEqual(out[0][2], digest)

    def test_default_name_from_url(self):
        out = core.extract_fetch_items("```fetch\nhttps://x/a/pkg-1.2.tar.gz\n```", self.dir)
        self.assertEqual(out[0][1], os.path.join(self.dir, "pkg-1.2.tar.gz"))

    def test_quoted_path_with_space(self):
        text = '```fetch\nhttps://x/f "docs/new file.md"\n```'
        out = core.extract_fetch_items(text, self.dir)
        self.assertEqual(out[0][1], os.path.join(self.dir, "docs", "new file.md"))

    def test_non_http_ignored_and_dedup(self):
        text = ("```fetch\nfile:///etc/passwd x\nhttps://x/a a.bin\nhttps://x/a b.bin\n```")
        out = core.extract_fetch_items(text, self.dir)
        self.assertEqual([item[0] for item in out], ["https://x/a"])
        self.assertEqual(out[0][1], os.path.join(self.dir, "a.bin"))

    def test_limit(self):
        text = "".join("```fetch\nhttps://x/%d f%d\n```\n" % (i, i) for i in range(12))
        self.assertEqual(len(core.extract_fetch_items(text, self.dir, limit=3)), 3)


class FetchFilesCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.body = b"line1\nline2\n" + bytes(range(32))
        self.server = FetchServer(body=self.body, big=b"x" * (2 * 1024 * 1024))

    def tearDown(self):
        self.server.close()
        self.tmp.cleanup()

    def test_download_writes_and_reports_sha1(self):
        dest = os.path.join(self.dir, "got.bin")
        summary = core.fetch_files(self.dir, [(self.server.url("/ok"), dest, "")])
        self.assertIn("取回", summary)
        self.assertIn(hashlib.sha1(self.body).hexdigest(), summary)
        self.assertIn("bytes=%d" % len(self.body), summary)
        with open(dest, "rb") as handle:
            self.assertEqual(handle.read(), self.body)
        self.assertFalse(os.path.exists(dest + core.RELAY_TMP_SUFFIX))

    def test_sha1_mismatch_keeps_target_clean(self):
        dest = os.path.join(self.dir, "got.bin")
        summary = core.fetch_files(self.dir, [(self.server.url("/ok"), dest, "0" * 40)])
        self.assertIn("sha1 不匹配", summary)
        self.assertFalse(os.path.exists(dest))
        self.assertFalse(os.path.exists(dest + core.RELAY_TMP_SUFFIX))

    def test_sha1_match_passes(self):
        dest = os.path.join(self.dir, "ok.bin")
        digest = hashlib.sha1(self.body).hexdigest()
        summary = core.fetch_files(self.dir, [(self.server.url("/ok"), dest, digest)])
        self.assertIn("取回", summary)
        self.assertTrue(os.path.isfile(dest))

    def test_oversize_rejected_without_partial_file(self):
        dest = os.path.join(self.dir, "big.bin")
        summary = core.fetch_files(self.dir, [(self.server.url("/big"), dest, "")],
                                   limit=1024)
        self.assertIn("取回失败", summary)
        self.assertFalse(os.path.exists(dest))
        self.assertFalse(os.path.exists(dest + core.RELAY_TMP_SUFFIX))

    def test_missing_url_fails_cleanly(self):
        dest = os.path.join(self.dir, "none.bin")
        summary = core.fetch_files(self.dir, [(self.server.url("/nope"), dest, "")])
        self.assertIn("取回失败", summary)
        self.assertFalse(os.path.exists(dest))


class WriteNewlineCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_trailing_newline_added_by_default(self):
        path = os.path.join(self.dir, "a.py")
        summary = core.write_files(self.dir, [(path, "x = 1")])
        with open(path, "rb") as handle:
            raw = handle.read()
        self.assertEqual(raw, b"x = 1\n")
        self.assertIn("lines=1", summary)
        self.assertIn("bytes=6", summary)
        self.assertIn("newline=已补齐", summary)
        self.assertIn(hashlib.sha1(raw).hexdigest(), summary)

    def test_lines_matches_wc_l(self):
        path = os.path.join(self.dir, "many.txt")
        body = "\n".join("line %d" % i for i in range(1, 301))
        summary = core.write_files(self.dir, [(path, body)])
        with open(path, "rb") as handle:
            raw = handle.read()
        self.assertEqual(raw.count(b"\n"), 300)
        self.assertIn("lines=300", summary)

    def test_existing_newline_untouched(self):
        path = os.path.join(self.dir, "b.txt")
        core.write_files(self.dir, [(path, "hi\n")])
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), b"hi\n")

    def test_switch_off_keeps_bytes_exact(self):
        path = os.path.join(self.dir, "c.txt")
        core.write_files(self.dir, [(path, "no newline")], trailing_newline=False)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), b"no newline")

    def test_no_tmp_residue(self):
        path = os.path.join(self.dir, "d.txt")
        core.write_files(self.dir, [(path, "ok")])
        self.assertFalse(os.path.exists(path + core.RELAY_TMP_SUFFIX))


class PruneCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_old_relaytmp_removed_fresh_kept(self):
        old = os.path.join(self.dir, "a.txt" + core.RELAY_TMP_SUFFIX)
        fresh = os.path.join(self.dir, "b.txt" + core.RELAY_TMP_SUFFIX)
        other = os.path.join(self.dir, "user.tmp")
        for path in (old, fresh, other):
            with open(path, "wb") as handle:
                handle.write(b"x")
        past = os.path.getmtime(old) - core.RELAY_TMP_MAX_AGE - 60
        os.utime(old, (past, past))
        self.assertEqual(core.prune_stale_tmp(self.dir), 1)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(fresh))
        self.assertTrue(os.path.exists(other))


class RelayFetchCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.body = b"#!/bin/sh\necho ok\n"
        self.server = FetchServer(body=self.body)

    def tearDown(self):
        self.server.close()
        self.tmp.cleanup()

    def test_fetch_alone_triggers_relay(self):
        session = make_session(exec_relay=True, workspace=self.dir)
        session.conversation_id = "38458603496005378"
        session._relay_after("```fetch\n%s x.sh\n```" % self.server.url("/ok"))
        self.assertIn("1 个下载", session.messages[-1]["text"])

    def test_order_write_fetch_run_read(self):
        session = make_session(exec_relay=True, workspace=self.dir)
        session.conversation_id = "38458603496005378"
        calls = []
        session.send = lambda text, relay=False: calls.append(
            (text, relay, list(session.config.get("attach") or []))) or {"ok": True}
        script = os.path.join(self.dir, "run.sh")
        readback = os.path.join(self.dir, "log.txt")
        with open(readback, "w") as handle:
            handle.write("hi\n")
        session._relay_worker(["echo done"], [readback], [(script, "echo wrote")],
                              [(self.server.url("/ok"), os.path.join(self.dir, "x.sh"), "")])
        text = calls[0][0]
        self.assertLess(text.index("写入结果"), text.index("下载结果"))
        self.assertLess(text.index("下载结果"), text.index("本机执行结果"))
        self.assertLess(text.index("本机执行结果"), text.index("已附上"))
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "x.sh")))
        self.assertEqual(calls[0][2], [readback])


class ProtocolV88Case(unittest.TestCase):
    def test_fetch_block_documented(self):
        self.assertIn("```fetch", core.EXEC_RELAY_PROTOCOL)
        self.assertIn("写 → 取 → 改 → 执行 → 读", core.EXEC_RELAY_PROTOCOL)

    def test_nonce_example_avoids_random(self):
        self.assertNotIn("$RANDOM", core.EXEC_RELAY_PROTOCOL)
        self.assertIn("$$-$(date +%s)", core.EXEC_RELAY_PROTOCOL)


if __name__ == "__main__":
    unittest.main()
