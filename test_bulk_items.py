from pathlib import Path
import sqlite3
import tempfile
import unittest
import bulk_items as bulk
import pos

class BulkItems(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"items.csv"
        self.db=sqlite3.connect(":memory:",isolation_level=None);self.addCleanup(self.db.close)
        self.db.row_factory=sqlite3.Row;pos.init(self.db)
        pos.upsert_item(self.db,"EX-01","Original",barcode="000012",size="M",color="Navy",
                        cost=40_00,retail=70_00,custom={"Fabric":"Silk"})
        pos.stock_purchase(self.db,"OPEN",[{"sku":"EX-01","qty":8}],"owner",10)
    def setup_csv(self,txt):
        self.path.write_text(txt,encoding="utf-8-sig");return self.path
    def test_preview_apply_and_stock_cost_retention(self):
        f=self.setup_csv("sku,name,barcode,retail_inr,low_stock,custom:Fabric,custom:care\n"
                         "ex-01,,,85.50,5,Cotton,Dry wash\nNEW,Kurti,000003,120,,Linen,\n")
        plan,stats=bulk.preview(self.db,f)
        self.assertEqual(stats,{"new":1,"updated":1,"unchanged":0})
        self.assertEqual(pos.find_item(self.db,"EX-01")["retail"],7000)
        self.assertIsNone(pos.find_item(self.db,"NEW"))
        # Stock-only changes after preview do not stale a metadata edit.
        pos.stock_purchase(self.db,"IN-2",[{"sku":"EX-01","qty":2,"cost":9000}],"owner",11)
        bulk.apply(self.db,plan,"owner",12)
        got=pos.find_item(self.db,"000012")
        self.assertEqual((got["name"],got["size"],got["stock"],got["cost"],got["retail"],got["low_stock"]),
                         ("Original","M",10,5000,8550,5))
        self.assertEqual(got["custom"],{"Fabric":"Cotton","care":"Dry wash"})
        self.assertEqual(pos.find_item(self.db,"000003")["stock"],0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM pos_stock_moves").fetchone()[0],2)
    def test_bad_row_preview_rollback(self):
        f=self.setup_csv("sku,name,barcode\nNEW,Kurti,000003\nLATE,Late,000012\n")
        with self.assertRaisesRegex(bulk.Problem,"Line 3"):
            bulk.preview(self.db,f)
        self.assertIsNone(pos.find_item(self.db,"NEW"))
    def test_concurrent_edit_refuses_entire_save(self):
        f=self.setup_csv("sku,name,retail_inr\nNEW,Kurti,100\nEX-01,,99\n")
        plan,_=bulk.preview(self.db,f)
        pos.bulk_update_items(self.db,[{"sku":"EX-01","retail":99999}])
        with self.assertRaisesRegex(bulk.Problem,"changed after preview"):
            bulk.apply(self.db,plan,"owner",20)
        self.assertIsNone(pos.find_item(self.db,"NEW"))
        self.assertEqual(pos.find_item(self.db,"EX-01")["retail"],99999)
    def test_duplicates_bad_price_stock_header_missing_name_and_template(self):
        for body in (
            "sku,name\nNEW,Alpha\nnew,Beta\n","sku,name,retail_inr\nNEW,Alpha,9.999\n",
            "sku,name,stock\nNEW,Alpha,2\n","sku,retail_inr\nNEW,10\n",
            "sku,name,name\nNEW,Alpha,Beta\n","sku,name\nNEW,\"unfinished\n",
        ):
            with self.subTest(body=body),self.assertRaises(bulk.Problem):
                bulk.preview(self.db,self.setup_csv(body))
        bulk.write_template(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8-sig").strip(),",".join(bulk.COLUMNS))
        self.assertFalse(self.db.in_transaction)
if __name__=="__main__":unittest.main()
