"""Offline tests. No credentials, cron changes or network required."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

if __package__:
    from . import runtime_feedback as rt
    from .regular_paper import deploy_check
else:
    import runtime_feedback as rt
    from regular_paper import deploy_check

DAY = "20261217"
SHA = "a"*40
NOW = rt.datetime(2026, 12, 17, 17, 35, tzinfo=rt.CN)


class Fake(rt.GitHub):
    def __init__(self):
        super().__init__(dict(repo="test/paper", token="github_pat_FAKE"))
        self.meta = dict(private=True, visibility="private", full_name=self.repo,
                         default_branch="main", size=1, id=2)
        self.head = None
        self.writes = []
        self.commits = {}

    def api(self, method, suffix, data=None, missing=False):
        if method == "GET":
            if not suffix:
                return self.meta
            if suffix == "/commits/HEAD":
                return dict(sha=SHA)
            if suffix == "/git/ref/heads/vps-runtime":
                return dict(object=dict(sha=self.head)) if self.head else None
            return self.commits[suffix.split("/")[-1]]
        self.writes.append((method, suffix, data))
        if suffix == "/git/trees":
            self.tree = data
            return dict(sha=SHA)
        if suffix == "/git/commits":
            sha = str(len(self.commits)+1)*40
            self.commits[sha] = dict(message=data["message"], tree=dict(sha=SHA))
            return dict(sha=sha)
        if suffix.startswith("/git/refs"):
            self.head = data["sha"]
        elif suffix != "/statuses/"+self.head:
            raise AssertionError(suffix)


class TestFeedback(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_dir = Path(temp.name)
        self.state = self.run_dir/"state"
        self.snap = dict(captured_at=NOW.isoformat(timespec="minutes"), issues=[],
                         deployment=dict(verified=True,commit=SHA), fetched_main=SHA)
        self.gh = Fake()

    def collect(self):
        with patch.dict(sys.modules, {"deploy_check":deploy_check}), patch.object(
                rt.subprocess, "check_output", return_value=SHA):
            return rt.collect(self.run_dir, NOW)

    def fixture(self):
        lot = dict(code="000700", name="SENSITIVE", lane="B1", entry_date="20261215",
                   entry_price=12, last_close=11, stop=10, shares=98765)
        acct = dict(initial=1000, equity_history=[dict(date=DAY, equity=900, ret=-.1)],
                    positions=[lot], trades=[dict(lot, date=DAY, exit_price=11, ret=-.09, pnl=-20)])
        book = dict(account=acct, date=DAY, notes=["SENSITIVE"],
                    plan=dict(for_date="20261218", buys=[dict(lot, atr14=.4, limit=11)],
                              filters=dict(version="2.0", state="TREND", blocked="", strong=3)),
                    research=dict(valid=1,pool=2,errors=0,B1=[dict(lot,passed=True,ordered=True)],
                                  B2=[], B1A=[lot]))
        rt.atomic(self.state/"account.json", rt.encode(acct))
        rt.atomic(self.state/"beta2/book.json", rt.encode(dict(
            book=book, sha256=hashlib.sha256(rt.encode(book)).hexdigest())))
        rt.atomic(self.run_dir/"logs/cron.log", b"Error SENSITIVE")
        digest = hashlib.sha256(b"").hexdigest()
        for f in ("job.py","config.yaml"):
            (self.run_dir/f).touch()
        rt.atomic(self.state/"deploy_manifest.json",rt.encode(dict(files={"job.py":digest},
            config_files={"config.yaml":digest},commit=SHA,deployed_at=NOW.isoformat())))
        db = sqlite3.connect(self.state/"operations.sqlite3")
        with db:
            db.execute("CREATE TABLE runs(day,job,stamp,ok)")
            db.execute("INSERT INTO runs VALUES(?,?,?,?)",(DAY,"close","2026-12-17 16:20",1))
        db.close()

    def test_projection(self):
        self.fixture()
        s = self.collect()
        self.assertEqual(s["issues"], [])
        self.assertEqual(s["beta2"]["signals"]["B1"]["ordered"],1)
        self.assertEqual(s["regular"]["max_drawdown"], .1)
        self.assertEqual(s["logs"]["close"]["counts"]["error"],1)
        for key in ("SENSITIVE","98765","shares","initial_capital","cash"):
            self.assertNotIn(key, json.dumps(s))

    def test_corruption_isolated(self):
        self.fixture()
        rt.atomic(self.state/"beta2/book.json",b'{"book": {}, "sha256": "bad"}')
        (self.run_dir/"job.py").write_text("changed")
        s = self.collect()
        self.assertIn("beta2.invalid", s["issues"])
        self.assertIn("deploy.unverified", s["issues"])
        self.assertEqual(s["regular"]["nav"], .9)

    def test_reject_public_or_replaced(self):
        for changes in (dict(private=False),dict(visibility="public"),dict(id=7),dict(archived=True)):
            g = Fake()
            g.repo_id = 2
            g.meta.update(changes)
            with self.assertRaises(rt.Stop):
                g.publish(self.snap)
            self.assertFalse(g.writes)

    def test_root_duplicate_and_update(self):
        g = self.gh
        first = g.publish(self.snap)
        self.assertEqual(g.writes[1][2]["parents"], [])
        self.assertEqual(g.writes[-1][2]["state"],"success")
        self.assertEqual([x["path"] for x in g.tree["tree"]],["latest.json","daily/2026-12-17.json"])
        self.assertEqual(first,g.publish(self.snap))
        self.assertEqual(len(g.commits),1)
        g.publish(dict(self.snap,fetched_main="b"*40))
        self.assertEqual(g.tree["base_tree"], SHA)
        self.assertEqual(g.writes[-2],("PATCH","/git/refs/heads/vps-runtime",dict(sha=g.head,force=False)))
        self.assertEqual(g.writes[-1][2]["state"],"failure")

    def test_refuse_stale_or_foreign(self):
        g = self.gh
        sha = g.publish(self.snap)
        with self.assertRaises(rt.Stop):
            g.publish(dict(self.snap,captured_at="2026-12-16T17:35+08:00"))
        g.commits[sha]["message"] = "not managed"
        with self.assertRaises(rt.Stop):
            g.publish(self.snap)

    def test_cron(self):
        original = "0 9 * * * existing-job\n"
        lines = [original]
        def fake(cmd, **kwargs):
            if cmd[-1] == "-":
                lines.append(kwargs["input"])
            return SimpleNamespace(returncode=0, stdout=lines[-1])
        with patch.object(rt,"LOCAL",self.run_dir), patch.object(rt.subprocess,"run",fake):
            rt.cron(True)
            rt.cron(True)
            self.assertEqual(len(lines),2)
            self.assertEqual(lines[-1].count("# kai-private-feedback-v1"),4)
            rt.cron(False)
            self.assertEqual(lines[-1],original)
            self.assertEqual((self.run_dir/"crontab.before").stat().st_mode & 0o777,0o600)
