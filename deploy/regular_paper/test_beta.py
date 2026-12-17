"""Offline regression tests for the parallel book."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import beta
import config
import data
import portfolio as pf
import regime
import synthetic


def flow_fixture(date):
    return dict(date=date, historical=False,
                sectors_all=[dict(f1=1, f5=3, chg=1, chg5=3)],
                leaders_all=[dict(code=code, industry="F51", f1=1., f5=2.)
                             for code in ("600002", "600003", "600004")])


class BetaTest(unittest.TestCase):
    def setUp(self):
        self.p = config.load_params(profile="balanced")
        self.m = synthetic.demo_market(self.p)
        self.r = regime.evaluate(self.m, self.p, None, 0)
        self.board = flow_fixture(self.m.date)
        self.book = beta.step(None, self.m, self.r, self.p, "20261109", board=self.board)
        self.a = self.book["account"]
        self.plan = self.book["plan"]
        self.order = self.plan["buys"][0]
        self.code = self.order["code"]
        cal = patch.object(data, "_CAL", ["20261106","20261109","20261110","20261111"])
        cal.start()
        self.addCleanup(cal.stop)

    def bar(self, date, price, low=None):
        self.m.date = date
        df = self.m.bars[self.code]
        row = dict(df.iloc[-1], date=date, open=price, high=price, low=low or price, close=price)
        self.m.bars[self.code] = pd.concat([df, pd.DataFrame([row])], ignore_index=True)

    def buy(self):
        self.bar("20261109", self.order["limit"] - .01)
        beta.execute(self.a, self.plan, self.m, self.p)
        return self.a["positions"][0]

    def test_beta2_missing_flow_is_observation_only(self):
        for board in (None, {}, dict(self.board, historical=True),
                      dict(self.board, date="20261105"), dict(self.board, leader_error="timeout"),
                      dict(self.board, sectors_all=[dict(f1=0, f5=3, chg=1, chg5=3)])):
            with self.subTest(board=board):
                b = beta.step(None, self.m, self.r, self.p, "20261109", board=board)
                self.assertFalse(b["plan"]["buys"])
                self.assertTrue(b["plan"]["filters"]["blocked"])
                self.assertEqual(beta.counts(b["research"]["B1"]), [1, 1, 0, 0])

    def test_beta2_excludes_self_and_other_industries(self):
        leaders = self.board["leaders_all"]
        for row in (dict(leaders[1], industry="A01"), dict(leaders[1], f5=-3),
                    dict(leaders[1], f1=float("nan")), leaders[2]):
            board = dict(self.board, leaders_all=[leaders[0], row, leaders[2]])
            b = beta.step(None, self.m, self.r, self.p, "20261109", board=board)
            self.assertFalse(b["plan"]["buys"])
            self.assertIn("同业", b["research"]["B1"][0]["status"])

    def test_beta2_market_and_budget(self):
        for state in ("COLD", "HOT", "CRASH", "UNKNOWN"):
            with patch.object(self.r, "state", state):
                self.assertTrue(beta.v2.context(self.m.date, self.r, self.board)[0]["blocked"])
        with patch.dict(self.r.metrics, above_ma20=.49):
            self.assertTrue(beta.v2.context(self.m.date, self.r, self.board)[0]["blocked"])
        with patch.object(self.r, "state", "REPAIR"):
            b = beta.step(None, self.m, self.r, self.p, "20261109", board=self.board)
            self.assertEqual(b["plan"]["mult"], .5)
            self.assertLessEqual(b["plan"]["buys"][0]["risk_budget"], self.a["initial"]*.0025)
            self.assertIn("仅趋势", beta.v2.entry(dict(self.order, lane="B2"), None,
                                                  b["plan"]["filters"], {}))

    def test_beta2_atr_gap_and_order(self):
        d = self.m.bars[self.code].copy()
        self.assertAlmostEqual(self.order["atr14"], beta.ind.atr(d))
        self.assertLessEqual(self.order["limit"], self.order["close"]+.25*self.order["atr14"])
        info, flows = beta.v2.context(self.m.date, self.r, self.board)
        c = dict(self.order, stop=12.)
        self.assertFalse(beta.v2.entry(c, d, info, flows))
        self.assertAlmostEqual(c["close"]-c["stop"], 1.5*c["atr14"], delta=.011)
        for value in (float("nan"), 1000):
            broken = d.copy()
            broken.loc[d.index[-1], "high"] = value
            self.assertIn("ATR", beta.v2.entry(c, broken, info, flows))
        d.loc[d.index[-2], "high"] = c["close"]
        self.assertIn("昨日高点", beta.v2.entry(self.order.copy(), d, info, flows))

    def test_beta2_b2_flow_and_distance(self):
        info, flows = beta.v2.context(self.m.date, self.r, self.board)
        d = self.m.bars[self.code].copy()
        c = dict(self.order, lane="B2")
        self.assertFalse(beta.v2.entry(c.copy(), d, info, flows))
        self.assertIn("MA5", beta.v2.entry(dict(c, close=17.), d, info, flows))
        flows[self.code] = ("F51", 1, -1)
        self.assertIn("个股", beta.v2.entry(c, d, info, flows))

    def test_beta2_star_observation(self):
        d = pd.DataFrame(dict(close=[10.]*60+[15.]*7+[14.,13.,12.], volume=[100.]*69+[50.]))
        d["open"], d["high"], d["low"] = d.close, d.close+.1, d.close-.1
        self.assertIn("B1A", [x[0] for x in beta.watch_signals(d, 10)])
        d.loc[69, "volume"] = 100.
        self.assertNotIn("B1A", [x[0] for x in beta.watch_signals(d, 10)])

    def test_beta2_legacy_fill(self):
        del self.order["beta_version"]
        del self.order["atr14"]
        p = self.buy()
        self.assertEqual(p["beta_version"], "1")
        self.assertIsNone(p["atr14"])

    def test_b1_precommitted_risk(self):
        self.assertEqual(self.order["lane"], "B1")
        p = self.buy()
        self.assertEqual(p["shares"], self.order["shares"])
        self.assertLessEqual(p["entry_price"], self.order["limit"])
        self.assertLessEqual(p["risk_amount"], self.a["initial"]*.005)
        beta.check(self.a)

    def test_no_retroactive_gap_filter(self):
        self.bar("20261109", 14.4)
        b = beta.step(self.book, self.m, self.r, self.p, "20261110")
        self.assertEqual(len(self.a["positions"]), 1)
        self.assertIn("exit", self.a["positions"][0])
        self.assertFalse(self.a["trades"])
        self.bar("20261110", 14.)
        beta.execute(self.a, b["plan"], self.m, self.p)
        self.assertEqual(self.a["trades"][0]["date"], "20261110")
        beta.check(self.a)

    def test_unfilled_limit(self):
        self.bar("20261109", self.order["limit"])
        beta.execute(self.a, self.plan, self.m, self.p)
        self.assertFalse(self.a["positions"])

    def test_close_signal_waits_and_limit_down_rolls(self):
        p = self.buy()
        self.bar("20261110", 14.5)
        pf.settle(self.a, self.m.date, self.m, self.r, self.p, on_exit=beta.defer)
        self.assertIn("exit", p)
        self.assertFalse(self.a["trades"])
        self.bar("20261111", 13.05)
        beta.execute(self.a, {}, self.m, self.p)
        self.assertFalse(self.a["trades"])
        self.bar("20261112", 13.5)
        beta.execute(self.a, {}, self.m, self.p)
        self.assertEqual(self.a["trades"][0]["date"], "20261112")
        beta.check(self.a)

    def test_b2_first_touch(self):
        d = pd.DataFrame({"close":[10+i*.02 for i in range(80)], "volume":[100.]*80})
        d["high"], d["low"] = d.close + .01, d.close - .01
        d.loc[78, ["close","high","volume"]] = [12.,12.1,180.]
        d.loc[79, ["low","close","volume"]] = [11.6,11.8,70.]
        c = dict(code="x", setup="PLATFORM")
        self.assertTrue(beta.confirm(c,d,{"x":90}))
        self.assertEqual(c["lane"],"B2")
        self.assertFalse(beta.confirm(c,d,{"x":50}))
        d.loc[80] = d.loc[79]
        self.assertFalse(beta.confirm(c,d,{"x":90}))

    def test_watch_first_touch(self):
        d = pd.DataFrame({"close":[10+i*.02 for i in range(80)], "volume":[100.]*80})
        d["high"], d["low"] = d.close + .01, d.close - .01
        d.loc[78, ["close","high","volume"]] = [12.,12.1,180.]
        d.loc[79, ["low","close","volume"]] = [11.6,11.8,70.]
        self.assertEqual([g for lane, _, g in beta.watch_signals(d,90) if lane=="B2"], [[]])
        d.loc[80] = d.loc[79]
        self.assertFalse(any(lane=="B2" for lane, _, _ in beta.watch_signals(d,90)))

    def test_watch_and_cycle(self):
        r = self.book["research"]
        self.assertEqual(beta.counts(r["B1"]), [1,1,1,1])
        self.assertIn("待首次回踩", r["B2"][0]["gaps"])
        self.assertNotIn(r["B2"][0]["code"], [x["code"] for x in self.plan["buys"]])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            history = []
            for i in range(2):
                b = dict(self.book, date=str(i))
                history.append({"date": str(i)})
                digest = beta.hashlib.sha256(beta.encode(b)).hexdigest()
                (root / (str(i)+".snapshot")).write_bytes(beta.encode(dict(book=b, sha256=digest)))
            out = beta.cycle_research(root, history + [{"date":"missing"}]*3)
            self.assertIn("2/5", out[0])
            self.assertIn("观察 1 只", out[1])
        legacy = dict(self.book)
        legacy.pop("research")
        self.assertEqual(beta.research_lines(legacy), [])

    def test_closed_market_still_observes(self):
        with patch.object(self.r, "allow_new", False):
            b = beta.step(None, self.m, self.r, self.p, "20261109", board=self.board)
        self.assertFalse(b["plan"]["buys"])
        self.assertEqual(beta.counts(b["research"]["B1"]), [1,0,0,0])
        self.assertIn("市场禁开仓", "\\n".join(beta.lines(b)))

    def test_research_failure_cannot_change_buys(self):
        with patch.object(beta, "research", side_effect=ValueError("test")):
            b = beta.step(None, self.m, self.r, self.p, "20261109", board=self.board)
        self.assertEqual(b["plan"], self.plan)
        self.assertIsNone(b["research"])

    def test_cash_and_partial(self):
        p = self.buy()
        pf.sell(self.a,p,17.,"20261110","partial",self.p,100)
        self.assertEqual(pf.stats(self.a)["n_trades"],0)
        pf.sell(self.a,p,18.,"20261111","rest",self.p)
        beta.check(self.a)
        self.assertEqual(pf.stats(self.a)["n_trades"],1)
        self.assertEqual(pf.stats(self.a)["profit_factor"],float("inf"))
        self.a["cash"] += 10
        with self.assertRaises(ValueError):
            beta.check(self.a)

    def test_cooldown(self):
        self.a["cash"] *= .87
        self.a["equity_history"] = [dict(equity=self.a["cash"],ret=0.)]
        self.assertAlmostEqual(pf.stats(self.a)["max_dd"],.13)
        self.assertEqual([beta.throttle(self.a,self.p) for _ in range(6)], [0]*5+[.25])

    def test_book_isolation_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def close():
                return beta.close(root,root/"reports",self.m,self.r,self.p,"20261109", board=self.board)
            legacy = root/"beta"/"book.json"
            legacy.parent.mkdir()
            legacy.write_text("old version must never be read or overwritten")
            self.assertNotIn(self.code, beta.preview(root,"20261109"))
            self.assertEqual(close(),close())
            self.assertEqual(legacy.read_text(), "old version must never be read or overwritten")
            fresh = beta.read(root/"beta2")
            self.assertFalse(fresh["account"]["positions"])
            self.assertEqual(len(fresh["account"]["equity_history"]), 1)
            self.assertIn("筛选回看",beta.preview(root,"20261109"))
            self.assertIn("待首次回踩",(root/"reports"/"beta2"/(self.m.date+".md")).read_text())
            self.assertIn("B1",beta.preview(root,"20261109"))
            self.assertNotIn(self.code,beta.preview(root,"20261110"))
            self.assertFalse((root/"account.json").exists())
            self.assertTrue((root/"reports"/"beta2"/(self.m.date+".md")).exists())
            path = root/"beta2"/"book.json"
            obj = json.loads(path.read_bytes())
            obj["book"]["account"]["cash"] += 1
            path.write_text(json.dumps(obj))
            with self.assertRaises(ValueError):
                close()
            path.unlink()
            with self.assertRaises(ValueError):
                close()
            path.write_text("{")
            with self.assertRaises(ValueError):
                pf.load(self.p,path)
