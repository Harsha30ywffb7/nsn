import time
import unittest
import sqlite3
from contextlib import closing
import counter, desk_sales as d, pos, ledger, coupon, ledger_bridge, receipt, store

class Checkout(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:",isolation_level=None)
        self.db.row_factory=sqlite3.Row
        d.init(self.db)
        self.now=int(time.time())
        pos.upsert_item(self.db,'K-1','Kurta',size='M',color='Navy',retail=250000)
        ledger_bridge.stock_purchase(self.db,'P1',[dict(sku='K-1',qty=10,cost=100000)],'owner',self.now)
    def tearDown(self):self.db.close()
    def save(self,ref,amount,threshold=200000,code=''):
        return d.sale_checkout(self.db,ref,'9000000001',[dict(sku='K-1',qty=1,price=250000)],
                  [dict(mode='upi',amount=amount)] if amount else [],'owner',self.now,
                  tier='retail',checked=True,minimum=threshold,coupon_code=code)
    def test_checkout_replay_stock_ledger_and_qr(self):
        sale,qr=self.save('S1',250000)
        self.assertTrue(qr)
        self.assertEqual(self.save('S1',250000)[1],qr)
        self.assertEqual(pos.find_item(self.db,'K-1')['stock'],9)
        statement=self.db.execute("SELECT COUNT(*) FROM ledger_journal").fetchone()[0] if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='ledger_journal'").fetchone() else None
        row=self.db.execute("SELECT * FROM counter_bills WHERE token=?", (qr,)).fetchone()
        self.assertEqual(row['amount_paise'],250000)
        text=receipt.render(dict(sale,date="Today"),"NSN Textiles and Collections","Thank you for visiting",
                                ('size','color'),"http://127.0.0.1:8780/bill/"+qr)
        self.assertIn(b'SCAN TO CLAIM',text)
        self.assertIn(b'Thank you for visiting',text)
        self.assertIn(b'/Logo Do',text)
        self.assertTrue(text.startswith(b'%PDF'))
        self.assertGreater(text.count(b"re f"),100)
    def test_applied_offer_code_is_not_on_customer_receipt(self):
        sale,_=self.save('S0',250000)
        sale=dict(sale,offer_label="Flat Ten Percent · NSN10",coupon_text="Coupon FOR-NEXT-VISIT")
        paper=receipt.render(sale,"NSN","Thanks",("discount",))
        self.assertNotIn(b"NSN10",paper)
        self.assertNotIn("NSN10"," ".join(x[0] for x in receipt.lines_for(sale,"NSN","Thanks",("discount",))))
        self.assertIn(b"FOR-NEXT-VISIT",paper)
    def test_due_and_threshold_snapshot(self):
        sale,qr=self.save('S2',100000,threshold=240000)
        self.assertFalse(qr)
        with pos.transaction(self.db):
            paid=ledger_bridge.pay_sale(self.db,'S2','PAY-2',150000,'cash','owner',self.now)
            self.assertTrue(d.capture(self.db,paid,'owner',self.now))
        b=self.db.execute("SELECT minimum_paise FROM counter_bills WHERE ref='S2'").fetchone()
        self.assertEqual(b[0],240000)
        self.assertFalse(self.save('S3',250000,threshold=260000)[1])
    def test_coupon_checkout_and_failed_repeat_atomic(self):
        coupon.configure(self.db,enabled=True,kind='percent',value=10,days=7)
        self.save('S1',250000)
        c=coupon.for_source(self.db,'S1')
        sale,qr=self.save('S2',225000,code=c['code'])
        self.assertEqual(sale['net'],225000)
        self.assertEqual(coupon.for_source(self.db,'S1')['redeemed_ref'],'S2')
        with self.assertRaises(coupon.Problem):
            self.save('S3',225000,code=c['code'])
        self.assertEqual(pos.find_item(self.db,'K-1')['stock'],8)
