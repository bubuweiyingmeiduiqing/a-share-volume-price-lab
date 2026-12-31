import unittest
from unittest.mock import patch
from pathlib import Path
import pandas as pd
import ledger
import strategy
import replay


class Paper520Tests(unittest.TestCase):
    def setUp(self):
        self.df = pd.read_csv(Path(__file__).with_name("selftest_fixture.csv"))
        self.cal=list(pd.bdate_range("20250101","20260901").strftime("%Y-%m-%d"))
        self.idx=pd.DataFrame(dict(date=self.cal,open=range(len(self.cal)),close=range(len(self.cal))))
        self.t="2026-08-18"

    def test_time_exit_delayed_and_locked(self):
        x=pd.DataFrame(dict(date=self.cal[:5],open=[10,10,10,9,10],close=[10]*5))
        with patch.object(ledger.cfg,"MAX_HOLD",2):
            def check(i):
                return ledger.simulate_exit(x,0,self.cal[i],"600036","name",self.cal)
            self.assertEqual(check(2)["status"],"exit_pending")
            self.assertEqual(check(3)["status"],"exit_pending")
            self.assertEqual(check(4)["exit_date"],self.cal[4])

    def test_next_open_only(self):
        r=self.df.iloc[-1].copy()
        r.date="2026-08-19"
        x=pd.concat([self.df,pd.DataFrame([r])],ignore_index=True)
        days=[self.t,r.date]
        pool={t:[dict(code="600036",name="test")] for t in days}
        result=list(replay.walk({"600036":x},self.idx,self.cal,pool,days))
        self.assertEqual(result[0]["orders"],["600036"])
        self.assertEqual(result[0]["fills"],0)
        self.assertEqual(result[1]["fills"],1)
        self.assertEqual(result[1]["closed"],0)

    def test_future_corruption_does_not_change_today(self):
        future=self.df.iloc[[-1]].copy()
        future["date"]="2026-08-19"
        future["high"]=0
        x=pd.concat([self.df,future],ignore_index=True)
        pool={self.t:[dict(code="600036",name="test")]}
        result=list(replay.walk({"600036":x},self.idx,self.cal,pool,[self.t]))
        self.assertEqual(result[0]["orders"],["600036"])

    def test_review_separates_shadow_positions(self):
        import review
        rows=[]
        for i,(status,net) in enumerate([("shadow",0.5),("holding",0.3),("closed",-0.1)]):
            rows.append(dict(push_date=self.t,code=str(i),name="example",entry_px=10,
                         status=status,ret_net=net,executable=int(i>0),ret_to_date_net=net,
                         ret5_net=net,bench_to_date=0,held_sessions=5))
        pushes=pd.DataFrame([dict(push_date=self.t,in_bear=False,batch_day=True,
                                  n_signals=3,n_top=3,n_executable=2)])
        msg=review.build_review(pd.DataFrame(rows),pushes,1)
        self.assertIn("模拟委托 2 笔，已成交 2 笔",msg)
        self.assertIn("已平仓 1 笔，胜率 **0.0%**",msg)

    def test_missing_pool(self):
        with self.assertRaises(ValueError):
            list(replay.walk({},self.idx,self.cal,{self.t:[]},[self.t]))

    def test_bad_data(self):
        self.assertFalse(strategy.is_clean(pd.concat([self.df,self.df])))
        self.df.loc[0,"high"]=0.
        self.assertFalse(strategy.is_clean(self.df))

    def test_settled_history_not_repriced(self):
        book=pd.DataFrame([dict(status="closed",code="600036",entry_date=self.t,name="a",entry_px=1.)])
        out=ledger.update(book,{"600036":self.df},self.t,self.cal,self.idx)
        self.assertEqual(out.entry_px.iloc[0],1.)
