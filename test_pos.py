import sqlite3
import unittest

import pos

class Checkout(unittest.TestCase):
    def setUp(self):
        self.db=db=sqlite3.connect(":memory:",isolation_level=None)
        db.row_factory=sqlite3.Row
        pos.init(db)
        pos.upsert_item(db,"K-RED-S","Kurti",barcode="123",size="S",color="Red",cost=10000,
                        retail=100000,wholesale=90000,low_stock=2,batch="TH-1",custom={"Fabric":"Cotton"})
        pos.upsert_item(db,"K-RED-M","Kurti",barcode="456",size="M",color="Red",
                        cost=15000,retail=120000)
        self.lines=[{"sku":"K-RED-S","qty":3,"discount":1}]
        self.phone="9000000001"
        pos.stock_purchase(db,"PUR-1",[{"sku":"K-RED-S","qty":5},{"sku":"K-RED-M","qty":1}],"owner",100)

    def tearDown(self):
        self.db.close()

    def sale(self, payments=None, ref="INV-1"):
        if payments is None: payments=[]
        return pos.save_sale(self.db,ref,self.phone,self.lines,payments,"owner",102)

    def test_sale_and_stock_idempotency(self):
        b=self.sale([{"ref":"P-1","amount":299999,"mode":"cash"}])
        self.assertEqual((b["original_net"],b["net"],b["paid"],b["balance"]), (299999,299999,299999,0))
        self.assertEqual(b["status"],"paid")
        self.assertEqual(b["lines"][0]["cost"],10000)
        self.assertTrue(b["rewards_eligible"])
        self.assertEqual(pos.find_item(self.db,"123")["stock"],2)
        self.assertEqual(pos.find_item(self.db,"456")["stock"],1)
        self.sale([{"ref":"P-1","amount":299999,"mode":"cash"}])
        self.assertEqual(pos.find_item(self.db,"123")["stock"],2)
        with self.assertRaises(pos.Problem):
            self.sale([])
        self.assertEqual(len(pos.low_stock_items(self.db)),1)

    def test_credit_limit_and_multiple_payments(self):
        pos.set_party(self.db,self.phone,"Fictional Customer",150000)
        with self.assertRaises(pos.Problem): self.sale()
        self.assertEqual(pos.find_item(self.db,"123")["stock"],5)
        b=self.sale([{"amount":150000,"mode":"upi"}])
        self.assertIsNone(pos.reward_invoice(self.db,"INV-1"))
        self.assertEqual(pos.outstanding(self.db,self.phone),149999)
        b=pos.pay_sale(self.db,"INV-1","P-2",149999,"CARD","owner",104)
        self.assertEqual(b["balance"],0)
        self.assertIsNotNone(pos.reward_invoice(self.db,"INV-1"))
        b=pos.pay_sale(self.db,"INV-1","P-2",149999,"card","owner",104)
        self.assertEqual(len(b["payments"]),2)
        with self.assertRaises(pos.Problem):
            pos.pay_sale(self.db,"INV-1","P-2",10,"card","owner",104)
        self.assertEqual(pos.day_summary(self.db,100,105)["collected_net"],299999)

    def test_partial_returns_exact_and_no_double_restock(self):
        self.sale([{"amount":299999,"mode":"cash"}])
        r1=pos.return_sale(self.db,"INV-1","RET-1",[{"line_no":1,"qty":1}],"owner",150)
        self.assertEqual((r1["net"],r1["refund"]),(99999,99999))
        self.assertEqual(pos.reward_invoice(self.db,"INV-1")["net"],200000)
        self.assertEqual(pos.find_item(self.db,"123")["stock"],3)
        pos.return_sale(self.db,"INV-1","RET-1",[{"line_no":1,"qty":1}],"owner",150)
        self.assertEqual(pos.find_item(self.db,"123")["stock"],3)
        r2=pos.return_sale(self.db,"INV-1","RET-2",[{"line_no":1,"qty":2,"restock":False}],"owner",151)
        self.assertEqual(r2["refund"],200000)
        b=pos.get_sale(self.db,"INV-1")
        self.assertEqual((b["net"],b["paid"],b["balance"],b["status"]),(0,0,0,"returned"))
        self.assertEqual(pos.find_item(self.db,"123")["stock"],3)
        with self.assertRaises(pos.Problem):
            pos.return_sale(self.db,"INV-1","RET-3",[{"line_no":1,"qty":1}],"owner",152)
        self.assertEqual(pos.profit_report(self.db,100,200)[0]["profit"],-20000)

    def test_nested_transaction_and_failed_stock_atomic(self):
        db=self.db
        with self.assertRaises(pos.Problem):
            pos.save_sale(db,"OOS",self.phone,[{"sku":"K-RED-S","qty":1},{"sku":"K-RED-M","qty":2}],
                          [],"owner",103)
        self.assertEqual(pos.find_item(db,"123")["stock"],5)
        with self.assertRaises(ValueError):
            with pos.transaction(db):
                self.sale()
                raise ValueError("Downstream failure")
        self.assertEqual(pos.find_item(db,"123")["stock"],5)
        self.assertFalse(db.in_transaction)

    def test_items_party_prices_and_purchase_replay(self):
        db=self.db
        self.assertEqual(pos.search_items(db,"red")[0]["name"],"Kurti")
        self.assertEqual(pos.search_items(db,"%"),[])
        self.assertIn("Cotton",str(pos.find_item(db,"123")["custom"]))
        self.assertEqual(pos.item_price(db,"K-RED-S",tier="wholesale"),90000)
        pos.set_party_price(db,self.phone,"K-RED-S",87000)
        self.assertEqual(pos.item_price(db,"K-RED-S",self.phone),87000)
        pos.bulk_update_items(db,[{"sku":"K-RED-S","retail":108000}])
        self.assertEqual(pos.find_item(db,"123")["retail"],108000)
        p=pos.stock_purchase(db,"PUR-2",[{"sku":"K-RED-S","qty":5,"cost":20000}],"owner",110)
        self.assertEqual(p["total"],100000)
        pos.stock_purchase(db,"PUR-2",[{"sku":"K-RED-S","qty":5,"cost":20000}],"owner",112)
        self.assertEqual(pos.find_item(db,"123")["stock"],10)
        self.assertEqual(pos.find_item(db,"123")["cost"],15000)
        with self.assertRaises(pos.Problem):
            pos.upsert_item(db,"NEW","Kurti",barcode="123")

    def test_anonymous_paid_and_balance_refund(self):
        db=self.db
        cash=pos.save_sale(db,"CASH","",[{"sku":"K-RED-M","qty":1}],[{"amount":120000,"mode":"cash"}],"owner",105)
        self.assertIsNone(cash["phone"]);self.assertFalse(cash["rewards_eligible"])
        self.sale([{"amount":500,"mode":"cash"}])
        r=pos.return_sale(db,"INV-1","REF",[{"line_no":1,"qty":1}],"owner",110)
        self.assertEqual(r["refund"],0)
        b=pos.get_sale(db,"INV-1")
        self.assertEqual((b["paid"],b["balance"]),(500,199500))
        self.assertEqual(pos.outstanding(db,self.phone),199500)

    def test_orders_archive_restore_and_convert(self):
        db=self.db
        a=pos.save_source_doc(db,"ORDER-1","order",self.phone,[{"sku":"K-RED-S","qty":1}],"owner",120)
        b=pos.save_source_doc(db,"CHALLAN-1","challan_draft",self.phone,[{"sku":"K-RED-S","qty":1}],"owner",120)
        self.assertEqual(a["status"],"open")
        self.assertEqual(pos.find_item(db,"123")["stock"],5)
        pos.archive_source_doc(db,"ORDER-1","owner",121)
        with self.assertRaises(pos.Problem):
            pos.combine_source_docs(db,["ORDER-1","CHALLAN-1"],"SALE-9",[],"owner",122)
        pos.archive_source_doc(db,"ORDER-1","owner",123,restore=True)
        amounts=[{"mode":"cash","amount":200000}]
        s=pos.combine_source_docs(db,["ORDER-1","CHALLAN-1"],"SALE-9",amounts,"owner",125)
        self.assertTrue(s["rewards_eligible"])
        self.assertEqual(pos.find_item(db,"123")["stock"],3)
        pos.combine_source_docs(db,["ORDER-1","CHALLAN-1"],"SALE-9",amounts,"owner",125)
        self.assertEqual(pos.find_item(db,"123")["stock"],3)
        with self.assertRaises(pos.Problem):
            pos.combine_source_docs(db,["ORDER-1","CHALLAN-1"],"SALE-10",amounts,"owner",126)

if __name__=="__main__": unittest.main()
