import sqlite3
import unittest

import coupon as c
import pos

P="9000000001"
class Coupons(unittest.TestCase):
    def setUp(self):
        self.db=db=sqlite3.connect(":memory:",isolation_level=None)
        db.row_factory=sqlite3.Row
        pos.init(db);c.init(db)
        pos.upsert_item(db,"TEST","Dummy SKU",cost=100000,retail=250000)
        pos.stock_purchase(db,"INIT",[{"sku":"TEST","qty":20}],"test",10)
    def tearDown(self): self.db.close()
    def sale(self,ref,phone=P,discount=0,pay=None,now=100):
        if pay is None: pay=250000-discount
        return pos.save_sale(self.db,ref,phone,[{"sku":"TEST","qty":1,"discount":discount}],
                       [{"mode":"cash","amount":pay}] if pay else [],"test",now)
    def policy(self,kind="flat",value=15000,days=7,min_bill=0,min_source=0):
        return c.configure(self.db,enabled=True,kind=kind,value=value,days=days,min_bill=min_bill,
                           min_source=min_source)
    def test_off_and_paid_source_gate(self):
        db=self.db;self.sale("A")
        self.assertIsNone(c.issue(db,"A",101))
        self.policy(min_source=200000)
        self.sale("B",pay=100000)
        self.assertIsNone(c.issue(db,"B",101))
        pos.pay_sale(db,"B","BAL",150000,"upi","test",102)
        self.assertIsNotNone(c.issue(db,"B",103))
        self.sale("C",discount=60000)
        self.assertIsNone(c.issue(db,"C",101))
    def test_terms_immutable_expiry_and_bound_phone(self):
        db=self.db;self.policy("percent",15,2,min_bill=200000);self.sale("A")
        one=c.issue(db,"A",101)
        self.policy("flat",100,9)
        self.assertEqual(c.issue(db,"A",500),one)
        self.assertEqual(c.quote(db,one["code"].lower(),"+91 "+P,250001,102),37500)
        for n,amount,now in [("9000000002",250000,102),(P,199999,102),(P,250000,101+2*c.DAY)]:
            with self.assertRaises(c.Problem):c.quote(db,one["code"],n,amount,now)
    def test_once_replay_and_coupon_totals(self):
        db=self.db;self.policy();self.sale("A")
        code=c.issue(db,"A",101)["code"]
        with self.assertRaises(c.Problem):c.redeem(db,code,"A",P,250000,102)
        self.sale("NO-CHANGE",now=103)
        with self.assertRaises(c.Problem):c.redeem(db,code,"NO-CHANGE",P,250000,103)
        with pos.transaction(db):
            disc=c.quote(db,code,P,250000,104)
            self.sale("FUTURE",discount=disc,now=104)
            result=c.redeem(db,code,"FUTURE",P,250000,104)
        self.assertEqual(result["discount"],15000)
        self.assertEqual(pos.get_sale(db,"FUTURE")["net"],235000)
        self.assertEqual(c.redeem(db,code,"FUTURE",P,250000,105),result)
        with self.assertRaises(c.Problem):c.quote(db,code,P,250000,105)
    def test_save_and_coupon_rollback_together(self):
        db=self.db;self.policy();self.sale("A")
        code=c.issue(db,"A",101)["code"]
        with self.assertRaises(ValueError):
            with pos.transaction(db):
                self.sale("FAILED",discount=c.quote(db,code,P,250000,102),now=102)
                c.redeem(db,code,"FAILED",P,250000,102)
                raise ValueError("downstream rollback")
        with self.assertRaises(pos.Problem):pos.get_sale(db,"FAILED")
        self.assertEqual(c.quote(db,code,P,250000,103),15000)
        self.assertEqual(pos.find_item(db,"TEST")["stock"],19)
    def test_source_return_revocation_and_guest(self):
        db=self.db;self.policy();self.sale("G","")
        code=c.issue(db,"G",101)["code"]
        self.assertEqual(c.quote(db,code,None,200000,102),15000)
        pos.return_sale(db,"G","R",[{"line_no":1,"qty":1}],"test",103)
        with self.assertRaises(c.Problem):c.quote(db,code,P,200000,104)
        self.sale("A")
        code=c.issue(db,"A",101)["code"];c.revoke(db,code,104)
        with self.assertRaises(c.Problem):c.quote(db,code,P,200000,105)
class ItemCampaigns(unittest.TestCase):
    def setUp(self):
        self.cart=[{"sku":"A","qty":2,"price":45000},
                   {"sku":"B","qty":2,"price":34000}, {"sku":"C","qty":1,"price":25000}]
    def test_buy_get_cheapest_and_scope(self):
        self.assertEqual(c.buy_get_discounts(self.cart,1,1,{"A","B"}),[0,68000,0])
        self.assertEqual(c.buy_get_discounts(self.cart,2,2,{"A","B"}),[0,68000,0])
        self.assertEqual(c.buy_get_discounts(self.cart,2,2,{"B"}),[0,0,0])
        self.assertEqual(c.buy_get_discounts(self.cart,1,1,{"A","B"},max_groups=1),[0,34000,0])
        self.assertEqual(c.buy_get_discounts(self.cart,2,2,{"A","B","C"}),[0,34000,25000])
    def test_percent_item_and_no_existing_line_discount(self):
        self.assertEqual(c.percent_discounts(self.cart,10,{"B"}),[0,6800,0])
        self.cart[0]["discount"]=2000
        self.assertEqual(c.percent_discounts(self.cart,10,{"B"}),[0,6800,0])
        with self.assertRaises(c.Problem):c.percent_discounts(self.cart,10,{"A"})
        with self.assertRaises(c.Problem):c.buy_get_discounts(self.cart,1,1,{"A"})
if __name__=="__main__":unittest.main()
