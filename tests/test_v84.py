# -*- coding: utf-8 -*-
"""0.1.84：回灌护栏与收尾残留。

两件真机看到的事：
1) 回灌时如果还没有会话号，CLI 会顺手新开一个会话，结果落到别处（「新会话待回填」）；
2) 服务重启那一瞬，前端会挂着一张点不动的审批卡、页脚永远停在「执行中」。
"""
import os
import sys
import tempfile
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


class RelayGuardCase(unittest.TestCase):
    def test_no_cid_no_relay(self):
        session = make_session(exec_relay=True)
        calls = []
        session.send = lambda *a, **k: calls.append(a) or {"ok": True}
        session._relay_after("```run\necho hi\n```")
        self.assertEqual(calls, [])

    def test_with_cid_relays(self):
        session = make_session(exec_relay=True)
        session.conversation_id = "38458603496005378"
        calls = []
        session.send = lambda *a, **k: calls.append(a) or {"ok": True}
        session._relay_after("```run\necho hi\n```")
        # 回灌在后台线程里做，等它把 send 调起来
        for _ in range(30):
            if calls:
                break
            import time
            time.sleep(0.1)
        self.assertEqual(len(calls), 1)


class FinishClearsApprovalCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._session_dir = core.SESSION_DIR
        self._save_config = core.save_config
        core.SESSION_DIR = self.tmp.name
        core.save_config = lambda config: None

    def tearDown(self):
        core.SESSION_DIR = self._session_dir
        core.save_config = self._save_config
        self.tmp.cleanup()

    def test_approval_cleared_after_turn(self):
        session = make_session()
        session.conversation_id = "38458603496005378"
        session.approval = {"tool": "local.workspace.apply", "operation": "write_file (x)"}
        turn = core.Turn(argv=[], label="t")
        turn.result = {"status": "completed", "reply": {"text": "done"}}
        turn.run_id = "63900000000000001"
        turn.conversation_id = "38458603496005378"
        turn.finished = True
        turn.exit_code = 0
        turn.tail = []
        session._finish(turn)
        self.assertIsNone(session.approval)
        self.assertEqual(session.status, "done")


if __name__ == "__main__":
    unittest.main()
