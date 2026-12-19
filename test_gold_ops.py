from pathlib import Path
import sqlite3
import tempfile
import unittest
from urllib.parse import unquote
import pos
import gold_ops as g

P="9000000001"
class Ops(unittest.TestCase):
    def setUp(self):
        self.db=d=sqlite3.connect(":memory:",isolation_level=None);d.row_factory=sqlite3.Row
        pos.init(d);g.init(d)
        pos.upsert_item(d,"SKU","=Example",retail=250000)
        pos.stock_purchase(d,"OPEN",[{"sku":"SKU","qty":2}],"owner",100)
        pos.save_sale(d,"SALE",P,[{"sku":"SKU","qty":1}],[],"owner",110)
    def tearDown(self): self.db.close()
    def test_payment_reminder_and_private_consent(self):
        d=self.db
        g.schedule_bill(d,"SALE",120,"=internal only","owner",113)
        self.assertEqual(g.reminders(d,116)[0]["state"],"Scheduled")
        with self.assertRaises(g.Problem):g.whatsapp_draft(d,"payment","SALE")
        g.record_consent(d,P,"service",True,"owner",117)
        with self.assertRaises(g.Problem):g.whatsapp_draft(d,"payment","SALE")
        g.record_consent(d,P,"payment",True,"owner",119)
        url=unquote(g.whatsapp_draft(d,"payment","SALE"))
        self.assertIn("SALE",url)
        self.assertNotIn("internal only",url)
        with self.assertRaises(g.Problem):g.whatsapp_draft(d,"payment","SALE",test=True)
        pos.pay_sale(d,"SALE","PAY",250000,"cash","owner",125)
        self.assertFalse(g.reminders(d,130))
        with self.assertRaises(g.Problem):g.whatsapp_draft(d,"payment","SALE")
    def test_service_has_minimal_draft_and_can_complete(self):
        d=self.db;s=g.record_service(d,"private detail",P,120,"owner",110)
        g.record_consent(d,P,"service",True,"owner",111)
        self.assertNotIn("private detail",unquote(g.whatsapp_draft(d,"service",str(s))))
        self.assertTrue(g.complete_service(d,s,"owner",125))
        with self.assertRaises(g.Problem): g.whatsapp_draft(d,"service",str(s))
    def test_tax_draft_not_filing_and_no_customer_fields(self):
        d=self.db
        g.tax_memo(d,"SALE","TCS",10000,"=review only","owner",120)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"ca.csv"
            self.assertEqual(g.export_ca_draft(d,p,100,140),1)
            text=p.read_text(encoding="utf-8-sig")
            self.assertIn("NOT AN OFFICIAL",text)
            self.assertIn("'=Example",text);self.assertIn("'=review only",text)
            self.assertNotIn(P,text)
        self.assertEqual(pos.get_sale(d,"SALE")["original_net"],250000)
        self.assertEqual(g.alerts(d,1)[0]["action"],"tax review memo")
if __name__=="__main__":unittest.main()
