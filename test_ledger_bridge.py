import sqlite3
import unittest
from unittest.mock import patch
import ledger
import ledger_bridge as b
import pos

class TestBridge(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:',isolation_level=None)
        self.db.row_factory=sqlite3.Row
        pos.init(self.db); b.init(self.db)
        pos.upsert_item(self.db,'SK1','Test garment',retail=10000, cost=4000)

    def tearDown(self):
        self.db.close()

    def totals(self):
        return {x['code']:x['net'] for x in ledger.trial_balance(self.db)}

    def assert_balanced(self):
        s=ledger.balance_sheet(self.db)
        self.assertEqual(s['assets'],s['liabilities']+s['equity'])

    def test_paid_purchase_and_replay(self):
        db=self.db
        rows=[dict(sku='SK1',qty=4,cost=4000)]
        b.stock_purchase(db,'ST-1',rows,'owner',10,paid_mode='bank')
        b.stock_purchase(db,'ST-1',rows,'owner',12,paid_mode='bank')
        with self.assertRaises(ledger.Problem):
            b.stock_purchase(db,'ST-1',rows,'owner',13,paid_mode='cash')
        t=self.totals()
        self.assertEqual(t['1200'],16000);self.assertEqual(t['1010'],-16000)
        self.assertEqual(pos.find_item(db,'SK1')['stock'],4)
        self.assert_balanced()

    def test_split_sale_later_collection_and_partial_return(self):
        db=self.db
        b.stock_purchase(db,'ST-1',[dict(sku='SK1',qty=5,cost=4000)],'owner',10)
        rows=[dict(sku='SK1',qty=3,discount=1000)]
        pays=[dict(mode='cash',amount=5000),dict(mode='card',amount=5000)]
        b.save_sale(db,'INV-1','9000000001',rows,pays,'owner',20)
        b.save_sale(db,'INV-1','9000000001',rows,pays,'owner',21)
        b.pay_sale(db,'INV-1','P-3',9000,'upi','owner',22)
        b.pay_sale(db,'INV-1','P-3',9000,'upi','owner',23)
        self.assertEqual(self.totals()['1100'],10000)
        r=b.return_sale(db,'INV-1','RET-1',[dict(line_no=1,qty=2,restock=True)],'owner',30,mode='bank')
        self.assertEqual(r['net'],19333);self.assertEqual(r['refund'],9333)
        self.assertEqual(pos.find_item(db,'SK1')['stock'],4)
        t=self.totals()
        self.assertEqual({k:t[k] for k in ('1100','1000','1010','1020','1200','2000','4000','4900','5000')},
            {'1100':0,'1000':5000,'1010':-333,'1020':5000,'1200':16000,
             '2000':-20000,'4000':-29000,'4900':19333,'5000':4000})
        b.return_sale(db,'INV-1','RET-1',[dict(line_no=1,qty=2,restock=True)],'owner',31,mode='bank')
        b.return_sale(db,'INV-1','RET-2',[dict(line_no=1,qty=1,restock=False)],'owner',35,mode='cash')
        self.assertEqual(self.totals()['5000'],4000)
        self.assertEqual(pos.find_item(db,'SK1')['stock'],4)
        self.assertEqual(ledger.balance_sheet(db)['profit'],-4000)
        self.assert_balanced()

    def test_failure_rolls_back_sale_stock_and_payment(self):
        db=self.db
        b.stock_purchase(db,'ST-1',[dict(sku='SK1',qty=5,cost=4000)],'owner',10)
        with patch('ledger_bridge.ledger.post',side_effect=ledger.Problem('forced ledger failure')):
            with self.assertRaises(ledger.Problem):
                b.save_sale(db,'INV-1',None,[dict(sku='SK1',qty=1)],
                            [dict(mode='cash',amount=10000)],'owner',20)
        self.assertEqual(pos.find_item(db,'SK1')['stock'],5)
        self.assertEqual(len(pos.list_sales(db)),0)
        self.assertEqual(len(list(db.execute('SELECT * FROM pos_payments'))),0)

    def test_draft_merge_and_parent_rollback(self):
        db=self.db
        b.stock_purchase(db,'ST-1',[dict(sku='SK1',qty=5,cost=4000)],'owner',10)
        pos.save_source_doc(db,'D-1','order',None,[dict(sku='SK1',qty=1)],'owner',20)
        pos.save_source_doc(db,'D-2','challan_draft',None,[dict(sku='SK1',qty=1)],'owner',20)
        db.execute('BEGIN IMMEDIATE')
        b.combine_source_docs(db,['D-1','D-2'],'INV-M',[dict(mode='cash',amount=20000)],'owner',21)
        self.assertTrue(db.in_transaction)
        db.rollback()
        self.assertEqual(pos.get_source_doc(db,'D-1')['status'],'open')
        self.assertEqual(self.totals()['4000'],0)
        b.combine_source_docs(db,['D-1','D-2'],'INV-M',[dict(mode='cash',amount=20000)],'owner',21)
        self.assertEqual(self.totals()['4000'],-20000)
        self.assertEqual(self.totals()['5000'],8000)
        self.assert_balanced()

if __name__=='__main__':
    unittest.main()
