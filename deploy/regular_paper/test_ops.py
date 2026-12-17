"""Synthetic integration tests, no live data, site or external messages."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime
import beta
import config
import data
import ops_center as oc
import ops_view
import regime
import synthetic
from test_beta import flow_fixture


class OpsTest(unittest.TestCase):
    def setUp(self):
        self.p=config.load_params(profile="balanced")
        self.m=synthetic.demo_market(self.p)
        self.b=beta.step(None,self.m,regime.evaluate(self.m,self.p,None,0),self.p,"20261109",board=flow_fixture(self.m.date))
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        oc.init(self.db)

    def test_cohort_followup(self):
        day=self.m.date
        code=self.b["plan"]["buys"][0]["code"]
        with patch.object(data,"_CAL",[day]):
            for _ in range(2):
                oc.track(self.db,day,self.m,self.p,{},self.b,{})
        self.assertEqual(self.db.execute("SELECT count(*) FROM signals WHERE lane='B1'").fetchone()[0],1)
        self.assertIn("B1 Beta 2.0", self.db.execute("SELECT version FROM signals WHERE lane='B1'").fetchone()[0])
        days=[day,"20261109","20261110","20261111","20261112","20261113"]
        df=self.m.bars[code]
        with patch.object(data,"_CAL",days):
            for d in (days[1],days[-1]):
                self.m.date=d
                df.loc[df.index[-1],"date"]=d
                oc.track(self.db,d,self.m,self.p,{},dict(self.b,date=d,research={}),{})
        x=next(i for i in oc.performance(self.db,{},self.b) if i["lane"]=="B1")
        self.assertEqual(x["counts"],[1,0,1])
        self.assertEqual(x["returns"][0],(0,1,0,1))
        self.assertIsNone(x["returns"][1][0])

    def test_version_filter_preserves_regular_and_old_data(self):
        for lane, version in [("常规","常规 1.1"), ("B1","B1 Beta 1 / old"), ("B2","B2 Beta 1 / old")]:
            self.db.execute("INSERT INTO signals(day,lane,code,version) VALUES(?,?,?,?)",
                            ("20261105",lane,"000001",version))
        rows = oc.performance(self.db, {}, self.b)
        self.assertEqual({r["lane"]:r["counts"][0] for r in rows if not r["version"]},
                         {"常规":1, "B1":0, "B2":0})
        self.assertEqual(self.db.execute("SELECT count(*) FROM signals").fetchone()[0], 3)

    def test_empty(self):
        self.assertIsNone(oc.performance(self.db,{},None)[0]["win"])

    def test_channel(self):
        with patch.dict(oc.os.environ,{"KAI_HC_CHECK":"https://example.invalid/id"}), \
             patch.object(oc.http.client,"HTTPSConnection") as c:
            c.return_value.getresponse.return_value.status=200
            oc.beat("check",False)
            c.return_value.request.assert_called_once_with("GET","/id/fail")

    def test_privacy_and_links(self):
        day=datetime.now(oc.CN).strftime("%Y%m%d")
        with tempfile.TemporaryDirectory() as temp:
            state=Path(temp)
            with patch.object(config,"STATE_DIR",state),patch.object(oc.webboard,"site_dir",return_value=state/"site"), \
                 patch.object(oc,"REPO",state),patch.object(oc,"beat") as beat, \
                 patch.object(oc.deploy_check,"check",return_value={"ok":True,"commit":"1234567","deployed_at":"2026-12-16"}):
                self.assertFalse(oc.publish("pre","19990101",self.p,state))
                self.assertFalse(oc.publish("pre",day,self.p,state/"demo"))
                self.assertTrue(oc.publish("pre",day,self.p,state))
                beat.assert_called_once_with("pre",False)
                s=(state/"site/ops.html").read_text()
                for token in ("盘前异常","迭代台账","策略效果","width=device-width","prefers-color-scheme"):
                    self.assertIn(token,s)
                self.assertNotIn(str(state),s)
                self.assertFalse((state/"site/operations.sqlite3").exists())
                self.assertIn("ops.html",oc.webboard.ops_link(self.p,state))

    def test_escape(self):
        m=dict(log=[],releases=[("1234567","2026-12-16","<script>bad()</script>","",None)],
               notes={},dc={})
        self.assertNotIn("<script>",ops_view.ledger(m))

    def test_gaps(self):
        a=self.b["account"]
        a["trades"]=[dict(code="x",entry_date="20261103",date="20261106",shares=100,
                          lane="B2",entry_price=5,basis=500,pnl=50)]
        self.db.execute("INSERT INTO cohorts VALUES('20261103','x','B2','B2 v0')")
        row=next(x for x in oc.performance(self.db,{},self.b) if x["version"]=="B2 v0")
        self.assertAlmostEqual(row["mean"],.1)
        self.assertEqual(row["closed"],1)

    def test_curve_empty_and_single(self):
        self.assertNotIn("<svg",ops_view.equity_card("常规",{},"regular"))
        a=dict(initial=100,equity_history=[dict(date="20261214",equity=102)])
        html=ops_view.equity_card("Beta",a,"beta")
        self.assertEqual(html.count("<circle"),1)
        self.assertNotIn("<polyline",html)
        self.assertIn("¥102.00",html)
        self.assertIn("+2.00%",html)

    def test_curve_ranges_and_flat(self):
        from datetime import timedelta
        rows=[dict(date=(datetime(2026,1,1)+timedelta(days=i)).strftime("%Y%m%d"),equity=100)
              for i in range(75)]
        s=ops_view.equity_card("常规",dict(initial=100,equity_history=rows),"regular")
        self.assertEqual(s.count("<polyline"),3)
        self.assertIn('data-window="60"',s)
        self.assertNotIn("nan",s.lower())
        self.assertIn("0.00%",s)

    def test_isolation_and_missing_marks(self):
        a=dict(initial=100,equity_history=[dict(date="20261214",equity=120),
              dict(date="20261215",equity=float("nan")),dict(date="20261216",equity=90)])
        b=dict(initial=300,equity_history=[dict(date="20261216",equity=301)])
        s=ops_view.results(dict(acct=a,book=dict(account=b),metrics=[]))
        regular,other=s.split('class="fund beta"')
        self.assertIn("25.00%",regular)
        self.assertIn("-10.00%",regular)
        self.assertNotIn("2026-12-15",regular)
        self.assertNotIn("¥301.00",regular)
        self.assertIn("¥301.00",other)
        self.assertNotIn("¥90.00",other)
