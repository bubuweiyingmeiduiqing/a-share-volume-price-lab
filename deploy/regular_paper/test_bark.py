"""Offline only. Never contact a real device."""
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bark_notify as bn
import beta


class BarkTest(unittest.TestCase):
    def setUp(self):
        self.day = datetime.now(bn.CN).strftime("%Y%m%d")
        self.row = dict(code="000001", name="示例", passed=True, metrics="J回升", status="额度不足")
        self.book = dict(date=self.day, research=dict(B1=[self.row], B2=[]),
                         account=dict(positions=[], equity_history=[]), plan=dict(buys=[]))

    def test_confirm_and_upgrade(self):
        self.assertEqual(len(list(bn.alerts(self.book))), 1)
        self.assertFalse(list(bn.alerts(self.book, self.book)))
        self.book["plan"]["buys"].append(dict(self.row, lane="B1", signal="超卖回升"))
        events = list(bn.alerts(self.book, self.book))
        self.assertEqual(len(events), 1)
        self.assertIn("未成交", events[0][2])
        self.book["plan"]["buys"].clear()
        self.row["passed"] = False
        self.assertFalse(list(bn.alerts(self.book)))

    def test_exit(self):
        self.row["passed"] = False
        x = dict(date=self.day, reason="趋势走坏-跌破MA60")
        self.book["account"]["positions"].append(dict(self.row, lane="B2", exit=x))
        self.assertEqual(list(bn.alerts(self.book))[0][-1], "timeSensitive")
        x["reason"] = "移动止盈"
        self.assertFalse(list(bn.alerts(self.book)))
        x.update(reason="止损", date="20000101")
        self.assertFalse(list(bn.alerts(self.book)))

    def test_group_and_replay(self):
        self.book["research"]["B1"].append(dict(self.row, code="000002"))
        with patch.object(beta, "read", return_value=self.book), patch.object(bn, "send") as send:
            bn.notify_close(".", self.day)
            send.assert_called_once()
            self.assertIn("2 只", send.call_args.args[1])
            self.assertIn("000002", send.call_args.args[2])
            self.book["date"] = "20000101"
            bn.notify_close(".", "20000101")
            send.assert_called_once()

    def test_receipt(self):
        with patch.object(bn.http.client, "HTTPSConnection") as conn:
            resp = conn.return_value.getresponse.return_value
            resp.status = 200
            resp.read.return_value = b'{"code":400}'
            self.assertFalse(bn.post("fake", "title", "text", "group", "active"))
            self.assertEqual(conn.return_value.request.call_args.args[:2], ("POST", "/push"))

    def test_retry_dedup(self):
        with tempfile.TemporaryDirectory() as root, patch.object(bn, "STATE", Path(root)), \
                patch.dict(bn.os.environ, BARK_KEY="fake"), \
                patch.object(bn, "post", side_effect=[TimeoutError(), False, True, True]) as post:
            for _ in range(4):
                bn.deployment("update", "a"*40, "regular")
            bn.deployment("success", "a"*40, "regular")
            self.assertEqual(post.call_count, 4)

    def test_no_key(self):
        with tempfile.TemporaryDirectory() as root, patch.object(bn, "KEY", Path(root)/"missing"), \
                patch.dict(bn.os.environ, BARK_KEY=""), patch.object(bn, "post") as post:
            bn.deployment("update", "a"*40, "regular")
            post.assert_not_called()
