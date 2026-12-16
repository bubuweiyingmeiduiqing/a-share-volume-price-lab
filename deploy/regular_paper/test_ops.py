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


class OpsTest(unittest.TestCase):
    def setUp(self):
        self.p=config.load_params(profile="balanced")
        self.m=synthetic.demo_market(self.p)
        self.b=beta.step(None,self.m,regime.evaluate(self.m,self.p,None,0),self.p,"20261109")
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
