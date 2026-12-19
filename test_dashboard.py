import sqlite3
import unittest
from datetime import datetime
from unittest.mock import Mock

import dashboard as d
import ledger
import ledger_bridge
import pos


def ts(value):
    return int(datetime.fromisoformat(value).timestamp())


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:',isolation_level=None)
        self.db.row_factory=sqlite3.Row
        pos.init(self.db)
        ledger_bridge.init(self.db)
        self.a=ts('2026-12-18T23:59:59+05:30')
        self.b=ts('2026-12-19T00:00:00+05:30')
        self.c=ts('2026-12-20T00:00:00+05:30')
        self.n='9000000001'
        pos.upsert_item(self.db,'K1','Kurti',retail=100000,cost=40000)
        ledger_bridge.stock_purchase(self.db,'BUY-1',[dict(sku='K1',qty=5,cost=40000)],'owner',self.a-600)

    def tearDown(self):
        self.db.close()

    def test_credit_bill_returns_expenses_ist(self):
        db=self.db
        # ₹1900 sale after discount, ₹1000 payment and ₹800 cost. Different IST day
        # despite timestamps only one second apart at the same UTC hour.
        ledger_bridge.save_sale(db,'S-1',self.n,[dict(sku='K1',qty=2,discount=10000)],
                                [dict(mode='cash',amount=100000)],'staff',self.a)
        ledger.expense(db,'E-1','Eligible expense',11000,1000,'1000',self.a)
        ledger_bridge.pay_sale(db,'S-1','PART2',20000,'upi','staff',self.b)
        rt=ledger_bridge.return_sale(db,'S-1','RET-1',[dict(line_no=1,qty=1,restock=True)],'staff',self.b)
        self.assertEqual(rt['refund'],25000)
        ledger_bridge.save_sale(db,'S-2',None,[dict(sku='K1',qty=1)],
                                [dict(mode='card',amount=100000)],'staff',self.c)
        first,second=d.summarize(db,'2026-12-18','2026-12-19')
        self.assertEqual((first['net_sales'],first['tracked_cost'],first['gross_profit'],first['expenses'],first['profit']),
                         (190000,80000,110000,10000,100000))
        self.assertEqual((second['net_sales'],second['gross_profit'],second['refunds'],second['cashflow']),
                         (-95000,-55000,25000,-5000))
        self.assertEqual(d.totals([first,second])['profit'],45000)
        self.assertEqual(d.totals([first,second])['sales_count'],1)

    def test_damaged_return_keeps_cost(self):
        db=self.db
        ledger_bridge.save_sale(db,'S-1',None,[dict(sku='K1',qty=1)],
                                [dict(mode='cash',amount=100000)],'staff',self.a)
        ledger_bridge.return_sale(db,'S-1','RET-1',[dict(line_no=1,qty=1,restock=False)],'staff',self.b)
        first,second=d.summarize(db,'2026-12-18','2026-12-19')
        self.assertEqual(second['tracked_cost'],0)
        self.assertEqual(second['gross_profit'],-100000)
        self.assertEqual(d.totals([first,second])['profit'],-40000)

    def test_missing_cost_masks_profit_but_not_sales(self):
        db=self.db
        pos.upsert_item(db,'K0','No cost entered',retail=50000,cost=0)
        ledger_bridge.stock_purchase(db,'BUY-0',[dict(sku='K0',qty=3,cost=0)],'owner',self.a)
        ledger_bridge.save_sale(db,'S-0',None,[dict(sku='K0',qty=2)],
                                [dict(mode='upi',amount=100000)],'staff',self.a)
        ret=ledger_bridge.return_sale(db,'S-0','RET-0',[dict(line_no=1,qty=1,restock=True)],'staff',self.b)
        first,second=d.summarize(db,'2026-12-18','2026-12-19')
        self.assertEqual(first['net_sales'],100000)
        self.assertEqual(first['missing_cost_units'],2)
        self.assertIsNone(first['profit'])
        self.assertIsNone(second['gross_profit'])
        self.assertEqual(ret['refund'],50000)
        self.assertIsNone(d.totals([first,second])['profit'])

    def test_expense_reversal_and_empty_day(self):
        db=self.db
        ledger.expense(db,'E','Test',3000,0,'1000',self.a)
        ledger.reverse(db,'E','R',self.b)
        first,second,last=d.summarize(db,'2026-12-18','2026-12-20')
        self.assertEqual([r['profit'] for r in (first,second,last)],[-3000,3000,0])
        with self.assertRaises(ValueError):d.summarize(db,'2026-12-20','2026-12-18')
        with self.assertRaises(ValueError):d.summarize(db,'2026-01-01','2026-12-18')
        with self.assertRaises(ValueError):d.summarize(db,'2026-02-30','2026-03-07')

    def test_plot_negative_and_missing(self):
        chart=Mock()
        chart.winfo_width.return_value=900
        chart.winfo_height.return_value=165
        d.plot(chart,[dict(day='2026-12-18',net_sales=310050,profit=-30030),
                      dict(day='2026-12-19',net_sales=-11000,profit=None)])
        bars=chart.create_rectangle.call_args_list
        self.assertEqual(len(bars),3)
        self.assertEqual([x.kwargs['fill'] for x in bars],[d.SALES,d.PROFIT,d.SALES])
        self.assertTrue(all(x.args[1]<=x.args[3] for x in bars))


if __name__=='__main__':unittest.main()
