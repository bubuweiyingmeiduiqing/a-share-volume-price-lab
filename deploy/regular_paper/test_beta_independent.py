"""Offline lane regression tests for the 2.1 paper book."""
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import beta
import config
import portfolio
import regime
import synthetic
from test_beta import flow_fixture


class IndependentSignals(unittest.TestCase):
    def setUp(self):
        self.p = config.load_params(profile="balanced")
        self.m = synthetic.demo_market(self.p)
        self.r = regime.evaluate(self.m, self.p, None, 0)
        self.board = flow_fixture(self.m.date)
        self.code = "600002"
        self.left = self.m.bars[self.code].copy()
        c = np.r_[np.linspace(10., 11.55, 156), 12.4, 13.2, 14., 13.1]
        v = np.r_[np.ones(156), 1.8, 1.2, 1.1, .7] * 1e6
        d = synthetic._frame(synthetic._dates(160), c, v)
        d.loc[159, "low"] = d.close.tail(5).mean() - .01
        self.d = d
        self.m.bars = {self.code: d}

    def plan(self):
        return beta.orders(portfolio.new_account(self.p), self.m, self.r, self.p,
                           "20261109", 1., board=self.board)

    def test_breakout_can_bypass_vertical_filter(self):
        old, reason = beta.stg.analyze_stock(self.code, self.d, self.m.meta[self.code],
                                             self.m.date, self.p, self.r)
        self.assertIsNone(old)
        self.assertIn("不买竖", reason)
        with patch.object(beta.stg, "analyze_stock", side_effect=AssertionError):
            plan = self.plan()
        self.assertEqual([c["lane"] for c in plan["buys"]], ["B2"])
        c = plan["buys"][0]
        self.assertTrue(c["atr14"] > 0 and c["stop"] < c["close"])
        self.assertLessEqual(c["limit"], c["close"] + .25*c["atr14"])
        self.assertEqual(c["beta_version"], "2.1")

    def test_retouch_and_undercut(self):
        ma5 = self.d.close.tail(5).mean()
        self.d.loc[159, "low"] = ma5 * .99
        self.assertTrue(self.plan()["buys"])
        self.d.loc[159, "low"] -= .01
        self.assertFalse(self.plan()["buys"])
        self.d.loc[159, "low"] = ma5
        self.d.loc[158, "low"] = self.d.close.iloc[-6:-1].mean()
        self.assertFalse(self.plan()["buys"])

    def test_no_shrink_or_missing_flows(self):
        self.d.loc[159, "volume"] = 1.8e6
        self.assertFalse(self.plan()["buys"])
        self.d.loc[159, "volume"] = .7e6
        self.board["leaders_all"][0]["f5"] = -1
        self.assertFalse(self.plan()["buys"])
        self.board = None
        self.assertFalse(self.plan()["buys"])

    def test_stale_and_missing_rank(self):
        self.assertFalse(beta.confirm(dict(code=self.code, setup="B2"), self.d, {self.code: np.nan}))
        self.d.loc[159, "date"] = "20261105"
        self.assertFalse(self.plan()["buys"])

    def test_b1_consumes_first_confirmation(self):
        d = self.left
        c = dict(code=self.code, setup="DEEP_PIT")
        self.assertTrue(beta.confirm(c, d, {}))
        extra = dict(d.iloc[-1], date="20261109", close=16.6, high=16.7, low=15.6, open=15.7)
        d = pd.concat([d, pd.DataFrame([extra])], ignore_index=True)
        self.assertFalse(beta.confirm(c, d, {}))
        self.assertTrue(any("首次反转" in g for lane, _, gaps in beta.watch_signals(d, 0)
                            if lane == "B1" for g in gaps))

    def test_same_code_only_one_slot(self):
        with patch.object(beta, "watch_signals", return_value=[("B1", "a", []), ("B2", "b", [])]):
            self.assertEqual([x["lane"] for x in self.plan()["buys"]], ["B2"])

    def test_b1_two_different_oversold_days_do_not_confirm(self):
        path = [10.7, 10.45, 10.14, 9.93, 9.36, 9.44, 9.49, 9.78, 10.07, 10.4, 10.4,
                10.11, 10.45, 10.53, 10.25, 10.16, 9.67, 9.79, 9.97, 9.96, 9.83, 9.83,
                10.03, 9.78, 10.52]
        d = synthetic._frame(synthetic._dates(100), [11.] * 75 + path)
        self.assertEqual(list(beta.watch_signals(d, 0))[0][2], ["前5日J与WR未同步超卖"])
        self.assertFalse(beta.confirm(dict(code=self.code, setup="PIT_REVERSAL"), d, {}))

    def test_industry_quota_still_applies(self):
        positions = [dict(code=f"00000{i}", industry="F51")
                     for i in range(int(self.p.get("portfolio.theme_cap")))]
        info, flows = beta.v2.context(self.m.date, self.r, self.board)
        plan, checked = beta.lane_plan(self.m, self.r, self.p, positions,
                                       {self.code: 100}, info, flows)
        self.assertTrue(checked["B2", self.code])
        self.assertFalse(plan["candidates"])
        self.assertTrue(plan["industry_skipped"])
