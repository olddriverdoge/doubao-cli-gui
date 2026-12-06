# -*- coding: utf-8 -*-
"""0.1.81：新一轮 send 必须清掉上一轮遗留的 runId。

上一轮收尾后 self.run_id 会停在旧值，若不重置，新一轮 _poll_live()/stop()
会拿旧 runId 问云端，得到「not in available conversation history」，页面永远
看不到实时进度、停止也停不对 run。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core  # noqa: E402


def make_config(**kwargs):
    config = dict(core.DEFAULT_CONFIG)
    config.update({
        "bin": sys.executable,
        "binArgs": ["tests/mock_doubao.py"],
        "workspace": os.getcwd(),
        "permission": "ask_risky",
        "timeout": 150,
        "profile": "termux",
        "model": "",
    })
    config.update(kwargs)
    return config


class RunIdResetCase(unittest.TestCase):
    def test_send_clears_stale_run_id(self):
        tmp = tempfile.mkdtemp(prefix="v81-")
        core.CONFIG_DIR = tmp
        session = core.Session(make_config(), lambda e: None)
        session.conversation_id = "38458603496005378"
        session.run_id = "63896985942760194"  # 上一轮留下的旧 runId
        session.supersede_if_stuck = lambda supersede=False, force=False: None
        session._add_message = lambda role, text: None
        session._act = lambda kind: None
        session.runner.build_send = lambda cid, text: ["send", cid, text]
        session.runner.start = lambda argv, label: object()
        result = session.send("重试测试")
        self.assertTrue(result.get("ok"))
        self.assertEqual(
            session.run_id, "",
            "新一轮开始必须清掉上一轮的 runId，否则 live/stop 会拿旧 runId 查云端",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
