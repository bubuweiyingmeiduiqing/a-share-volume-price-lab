"""Network-free P0 regressions. Never invoke real pushes."""
from datetime import date
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch, Mock
import pandas as pd
import numpy as np

import auction
import data
import evidence
import market_source as source
import portfolio as pf
import quality7 as q
import quality7_feed as feed
import synthetic
from config import load_params
from run_daily import run


class P0Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.p = load_params()
        self.m = synthetic.demo_market(self.p)
        cal = patch.object(data,"_CAL",list(pd.bdate_range("20240101","20270131").strftime("%Y%m%d")))
        cal.start()
        self.addCleanup(cal.stop)
        synthetic.seed_demo_account(self.p,self.m,self.root)
        self.acct = pf.load(self.p,self.root/"account.json")

    def test_exit_delay_limit_and_retry(self):
        p = self.acct["positions"][0]
        t = self.m.date
        pf.defer(self.acct,p,None,t,"test",self.p)
        pf.defer(self.acct,p,None,t,"small",self.p,100)
        self.assertEqual(p["exit"]["shares"],p["shares"])
        self.assertFalse(pf.execute_exits(self.acct,self.m,self.p))
        p["exit"]["date"]="20261105"
        frame=self.m.bars[p["code"]]
        frame.loc[frame.index[-1],"open"]=frame.close.iloc[-2]*.88
        self.assertFalse(pf.execute_exits(self.acct,self.m,self.p))
        self.assertIn("exit",p)
        frame.loc[frame.index[-1],"open"]=frame.close.iloc[-2]
        ev=pf.execute_exits(self.acct,self.m,self.p)
        self.assertEqual(len(ev),1)
        self.assertAlmostEqual(ev[0]["price"],frame.close.iloc[-2]*(1-self.p.get("portfolio.slippage")))
        self.assertFalse(pf.execute_exits(self.acct,self.m,self.p))

    def test_partial_is_not_a_round_trip(self):
        p=self.acct["positions"][0]
        pf.sell(self.acct,p,20,self.m.date,"part",self.p,shares=100)
        self.assertFalse(pf.closed_trades(self.acct))
        pf.sell(self.acct,p,21,self.m.date,"rest",self.p)
        self.assertEqual(len(pf.closed_trades(self.acct)),1)

    def test_legacy_plan_never_fabricates_orders(self):
        plan=dict(for_date=self.m.date,allow_new=True)
        ev=auction.execute(self.acct,plan,self.m.date,self.m,self.p)
        self.assertEqual(ev[0]["action"],"整体跳过")

    def test_replay(self):
        with redirect_stdout(io.StringIO()), patch("run_daily.bd.enabled_for",return_value=False):
            run(self.m.date,False,self.p,market=self.m,state_dir=self.root,report_dir=self.root/"reports")
            folder=self.root/"evidence"
            history=[json.loads(x) for x in (folder/"journal.jsonl").read_text().splitlines()]
            self.assertEqual(history[-1]["stage"],"beta_settled")
            path=next(folder.glob("*.gz"))
            with patch("data.daily",side_effect=AssertionError("unexpected network")):
                result=evidence.replay(path,self.p)
            beta=result.pop("beta")
            self.assertEqual(evidence.sha(evidence.encode(beta)),history[-1]["beta_hash"])
            self.assertEqual(evidence.sha(evidence.encode(result)),history[0]["regular_hash"])
            self.assertGreater(sum("exit" in p for p in result["account"]["positions"]),0)
            self.assertEqual(result["counts"]["sell_fills"],0)
            self.p.values["portfolio.slippage"]=0.99
            with self.assertRaises(ValueError):
                evidence.replay(path,self.p)
            path.write_bytes(b"changed")
            with self.assertRaises(OSError):
                evidence.load(path)

    def test_future_bar(self):
        self.m.bars["600001"].loc[0,"date"]="20310101"
        with self.assertRaises(ValueError):
            evidence.inputs(self.m,self.p,{}, {},{},None,[])

    def mock_events(self, failure,down=False):
        def query(kind):
            def response(code,*args):
                if code=="601988" and kind==failure:
                    raise TimeoutError()
                return []
            return response
        with patch.object(feed,"directory",return_value=dict.fromkeys(q.codes,1)), \
             patch.object(feed,"history",return_value=(None,"mock")), \
             patch.object(feed,"earnings",side_effect=query("report")), \
             patch.object(feed,"announcements",side_effect=query("news")), \
             patch.object(q,"evaluate",return_value={c:dict(down=[7] if down else [],b1=True,b2=False)
                                                    for c in q.codes}):
            return q.collect(date(2026,12,29))

    def test_missing_risk_is_per_symbol(self):
        for risk in ["news","report"]:
            events,errors,_=self.mock_events(risk)
            self.assertEqual(len(errors),1)
            self.assertEqual(set(x[1] for x in events),set(q.codes)-{"601988"})
            self.assertEqual(len(self.mock_events(risk,True)[0]),7)

    def test_stale_retry_cancelled(self):
        clean=self.mock_events(None)
        missing=self.mock_events("report")
        with patch.object(q,"collect",side_effect=[clean,missing]),patch.object(q,"deliver") as send:
            send.side_effect=TimeoutError
            q.scan(self.root,date(2026,12,29),["mock"])
            send.reset_mock()
            send.side_effect=None
            send.return_value="accepted"
            q.scan(self.root,date(2026,12,29),["mock"],retry=True)
            self.assertFalse(any("601988" in c.args[1] for c in send.call_args_list))
            self.assertTrue(any("数据不完整" in c.args[1] for c in send.call_args_list))

    def test_bad_announcements(self):
        with patch.object(feed,"request",return_value={"announcements":None}):
            with self.assertRaises(ValueError):
                feed.announcements("600036","org",date.today())

    def test_hithink_batch(self):
        day=date(2026,12,30)
        row=dict(date_ms=1798560000000,open_price=10,low_price=9,high_price=11,
                 close_price=10,turnover=10000,volume=1000)
        data=dict(interval="1d",adjust="none",item=[dict(thscode="600036.SH",item=[row])])
        response=Mock(status_code=200)
        response.json.return_value=dict(code=0,data=data)
        with patch.dict("os.environ",HITHINK_FINANCE_API_KEY="dummy"), \
             patch.object(source.requests,"get",return_value=response) as get:
            out=source.primary([{"code":"600036"}],str(day),1)
            self.assertEqual(out["600036"].volume.iloc[-1],10)
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            data["adjust"]="backward"
            with self.assertRaises(source.Conflict):
                source.batch(["600036"],day)
            response.json.return_value=dict(code=1002)
            self.assertEqual(source.primary([{"code":"600036"}],str(day),1),{})

    def test_return_conflict(self):
        idx=pd.bdate_range(end="20261230",periods=150)
        x=pd.DataFrame(dict(close=np.full(150,10.)),index=idx)
        y=x.copy()
        y.iloc[-1,0]=11
        with patch.dict("os.environ",HITHINK_FINANCE_API_KEY="dummy"), \
             patch.object(source,"batch",return_value={"600036":y}):
            with self.assertRaises(source.Conflict):
                source.adjusted("600036",date(2026,12,30),x,False)
