"""Offline regression checks for the personal watchlist."""
import json
import tempfile
import unittest
from unittest.mock import patch,Mock
from datetime import date,datetime
from pathlib import Path
import numpy as np
import pandas as pd
import quality7 as q
import quality7_feed as feed
import quality7_signals as rules

DAY=date(2026,12,29)


class SevenTests(unittest.TestCase):
    def test_price_validation(self):
        rows=[[str(d.date()),10,11,12,9,100] for d in pd.bdate_range(end=DAY,periods=130)]
        self.assertEqual(feed.bars(rows,DAY).close.iat[-1],11)
        with self.assertRaises(ValueError):feed.bars(rows[:-1],DAY)
        with self.assertRaises(ValueError):feed.bars(rows+[rows[-1]],DAY)
        rows[-1][-1]=0
        with self.assertRaises(ValueError):feed.bars(rows,DAY)

    def test_double_decline_not_single(self):
        rows=[dict(REPORTDATE=d,NOTICE_DATE=d,SECURITY_CODE='600036',PARENT_NETPROFIT=x)
              for d,x in [('2025-06-30',10),('2025-09-30',20),('2026-06-30',7),('2026-09-30',11)]]
        self.assertTrue(feed.profit_risk('600036',rows,DAY))
        rows[-2]['PARENT_NETPROFIT']=8
        self.assertFalse(feed.profit_risk('600036',rows,DAY))
        rows[-1]['PARENT_NETPROFIT']=-1
        self.assertTrue(feed.profit_risk('600036',rows,DAY))

    def test_exit_announcement(self):
        x=dict(secCode='588000',announcementId='523456',announcementTitle='关于终止基金合同的公告',
               announcementTime=datetime(2026,12,28,tzinfo=feed.CN).timestamp()*1000)
        self.assertTrue(feed.risks('588000',[x],DAY))
        self.assertFalse(feed.risks('159915',[x],DAY))
        self.assertFalse(feed.risks('588000',[x],date(2027,1,8)))

    def test_priority(self):
        row=dict(down=[7,15],b1=True,b2=True,rank=95.)
        self.assertEqual(q.message('601988',row,'src')[0],'减仓研究')
        row['down']=[]
        self.assertIn('B1',q.message('601988',row,'src')[0])
        row['b1']=False
        self.assertIn('仅观察',q.message('601988',row,'src')[0])

    def test_b1_recurs(self):
        close=[10.]*76+[9.,8.,7.,6.,7.,7.5,7.6,6.,5.,6.]
        x=pd.Series(close)+20.
        d=pd.DataFrame(dict(open=x,close=x,low=x-.05,high=x+.05,volume=100))
        self.assertEqual(rules.signals(d,pd.Series(90.,index=x.index))['B1'],[80,85])

    def test_b2_requires_full_rank_and_volume(self):
        x=pd.Series(np.linspace(10,12,100))
        x.iloc[-2:]=[12.31,12.15]
        d=pd.DataFrame(dict(open=x,close=x,low=x-.08,high=x+.1,volume=100),
                       index=x.index)
        d.loc[98,'volume']=180
        d.loc[99,'volume']=65
        d.index=pd.bdate_range(end=DAY,periods=len(x))
        self.assertFalse(rules.evaluate({'601988':d})['601988']['b2'])
        self.assertIn(99,rules.signals(d,pd.Series(95.,index=d.index))['B2'])
        d.iloc[-1,-1]=200
        self.assertNotIn(99,rules.signals(d,pd.Series(95.,index=d.index))['B2'])

    def test_retry_only_failed_recipient(self):
        events=[('行情/600036/2026-12-29','600036','B1 低位积累','test')]
        with tempfile.TemporaryDirectory() as tmp, patch.object(q,'collect',return_value=(events,[],{})), patch.object(q,'deliver',side_effect=['receipt',ValueError(),'second']) as deliver:
            for _ in range(3):q.scan(tmp,DAY,['recipientA','recipientB'])
            self.assertEqual(deliver.call_count,3)
            record=(Path(tmp)/'quality7/events.json').read_text()
            self.assertNotIn('recipientA',record)
            self.assertEqual(len(json.loads(record)['accepted']),2)
            self.assertFalse(json.loads(record)['pending'])

    def test_quiet(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(q,'collect',return_value=([],[],{})),patch.object(q,'deliver') as deliver:
            q.scan(tmp,DAY,['mock'])
            deliver.assert_not_called()

    def test_no_replay_notifications(self):
        import run_daily,watchdog
        for mod,flag in [(run_daily,'--no-push'),(run_daily,'--force'),(watchdog,'--no-retry'),(watchdog,'--no-push')]:
            with patch('sys.argv',['unit',flag]),patch.object(mod,'run',return_value=0),patch.object(q,'scheduled') as sched:
                self.assertEqual(mod.main(),0)
                sched.assert_not_called()

    def test_live_hook_isolated(self):
        import run_daily,watchdog
        for mod in [run_daily,watchdog]:
            with patch('sys.argv',['unit']),patch.object(mod,'run',return_value=0),patch.object(q,'scheduled',side_effect=ValueError()) as sched:
                self.assertEqual(mod.main(),0)
                self.assertEqual(sched.call_count,1)
