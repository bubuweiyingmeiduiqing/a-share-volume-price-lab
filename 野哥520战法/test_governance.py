import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import core
import register
import research_registry as rg
import run_final


class ResearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.args = dict(sources=[Path(__file__)], data={"test":"input"},
                         policy={"engine":"test"},fees={"side":0.0015},params={},
                         windows=tuple(date(y,1,1) for y in range(2015,2019)))

    def test_failure_and_tamper(self):
        with self.assertRaises(RuntimeError):
            with rg.experiment(self.root,"test",**self.args):
                raise RuntimeError("intentional")
        with rg.experiment(self.root,"test",**self.args) as result:
            result["ok"]=True
        self.assertEqual(sorted(x[1] for x in rg.trials(self.root,"test")),["complete","failed"])
        next(self.root.rglob("result.json")).write_text("{}")
        with self.assertRaises(ValueError):
            rg.trials(self.root,"test")

    def test_overlapping(self):
        self.args["windows"]=(date.today(),)*4
        with self.assertRaises(ValueError):
            with rg.experiment(self.root,"test",**self.args):
                pass

    def test_annual_boundary(self):
        eq=pd.Series([100.,105.,110.],index=pd.to_datetime(["20251231","20260105","20260106"]))
        self.assertEqual(core.perf_stats(run_final.period(eq,"2026","2027"))["total_ret"],10.)

    def test_queued_time_stop(self):
        x=np.ones(6)*10
        ret=np.zeros(6)
        ret[4]=-.10
        p=core.Params(max_hold=2)
        trade=core._simulate_one(x,x,x,x,np.arange(6),ret,x*.01,0,p,6)
        self.assertEqual((trade["exit_idx"],trade["exit_reason"]),(5,"time_open"))

    def test_mark_is_not_a_fill(self):
        t=pd.Timestamp("20261201")
        h=pd.DataFrame([dict(entry_date=t,exit_date=t,entry_px=10.,exit_px=15.,reason="time_end")])
        self.assertEqual(run_final.portfolio_stats(h,core.Params()),dict(n_trades=0,win_rate=None))

    def test_registered_portfolio(self):
        dates=pd.bdate_range("20261201",periods=4)
        tr=pd.DataFrame([dict(code="A",entry_date=dates[1],exit_date=dates[3],
                              entry_px=10.,exit_px=11.,exit_reason="time_open",dev=.02)])
        with patch.dict("os.environ",KAI_RUNS=str(self.root)),patch.object(register,"inputs",return_value={"source":"synthetic"}):
            _,_,hold=core.simulate_portfolio(tr,pd.DataFrame({"A":[10.]*4},index=dates),dates,core.Params())
        self.assertEqual(run_final.portfolio_stats(hold,core.Params())["win_rate"],100)
        self.assertEqual(rg.trials(self.root,"520")[0][1],"complete")
