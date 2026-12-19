import sqlite3
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import pos
import product_labels as lp

class Codes(unittest.TestCase):
    def setUp(self):
        self.db=db=sqlite3.connect(":memory:",isolation_level=None)
        db.row_factory=sqlite3.Row;pos.init(db)
    def tearDown(self):self.db.close()
    def test_auto_stability_distinct_variants_and_manual_retention(self):
        db=self.db
        with patch.object(pos.secrets,"randbelow",side_effect=[1,1,2]):
            a=pos.upsert_item(db,"TOP-M","Kurti",size="M")
            b=pos.upsert_item(db,"TOP-L","Kurti",size="L")
        self.assertEqual(a["barcode"],"980000000001")
        self.assertEqual(b["barcode"],"980000000002")
        a2=pos.upsert_item(db,"TOP-M","Renamed",size="M")
        self.assertEqual(a2["barcode"],a["barcode"])
        pos.upsert_item(db,"MAN","Manual",barcode="0000123")
        self.assertEqual(pos.upsert_item(db,"MAN","Revised")["barcode"],"0000123")
        self.assertEqual(pos.find_item(db,b["barcode"])["sku"],"TOP-L")
        with self.assertRaises(pos.Problem):
            pos.upsert_item(db,"OTHER","Invalid",barcode=b["barcode"])
    def test_existing_sku_never_shadowed_and_legacy_does_not_mutate_on_preview(self):
        db=self.db
        pos.upsert_item(db,"980000000001","Original",barcode="original")
        with patch.object(pos.secrets,"randbelow",side_effect=[1,2]):
            a=pos.upsert_item(db,"TOP-NEW","New")
        self.assertEqual(a["barcode"],"980000000002")
        db.execute("UPDATE pos_items SET barcode=NULL WHERE sku='TOP-NEW'")
        leg=pos.find_item(db,"TOP-NEW")
        self.assertEqual(lp.make_label(leg).code,"TOP-NEW")
        self.assertIsNone(pos.find_item(db,"TOP-NEW")["barcode"])

class PrintLayout(unittest.TestCase):
    def item(self,i=1):return {"sku":f"TEST-{i}","barcode":f"98{i:010d}"}
    def test_checksum_format_dimensions_quiet_zones_and_caption(self):
        v=lp.marks_for_128("980000000001")
        self.assertEqual(v,(105,98,0,0,0,0,1,3,106))
        one=lp.make_label(self.item())
        self.assertEqual(one.mm,(50,25));self.assertEqual(one.module,3)
        tiny=lp.make_label(self.item(),"38 x 25 mm")
        self.assertEqual(tiny.module,2)
        for lay in (one,tiny):
            x,y,w,h=lay.rects[0]
            self.assertGreaterEqual(x,10*lay.module)
            self.assertGreaterEqual(lay.w-max(a+c for a,b,c,d in lay.rects),10*lay.module)
            self.assertTrue(all(r[2]%lay.module==0 for r in lay.rects))
        qr=lp.make_label(self.item(),kind=lp.QR_KIND)
        self.assertGreaterEqual(qr.module,3)
        self.assertIn(b"/PrintScaling /None",lp.pdf_bytes([one,qr]))
        self.assertEqual(one.caption,"980000000001")
        self.assertEqual(qr.caption,"")
        self.assertIn(b"<393830303030303030303031> Tj",lp.pdf_bytes([one]))
        self.assertNotIn(b" Tj",lp.pdf_bytes([qr]))
        self.assertEqual(max(y+h for _,y,_,h in one.rects),one.h-44)
    def test_manual_caption_unchanged_and_pdf_delimiters_safe(self):
        manual="0001(A)"
        l=lp.make_label({"sku":"TEST","barcode":manual})
        self.assertEqual(l.caption,manual)
        self.assertIn(manual.encode().hex().encode(),lp.pdf_bytes([l]))
    def test_batch_ten_and_limit(self):
        items=[self.item(i) for i in range(1,11)]
        labels=lp.batch(items)
        self.assertEqual([p.code for p in labels],[x["barcode"] for x in items])
        self.assertEqual(len(lp.batch(items,copies=2)),20)
        with self.assertRaises(pos.Problem):lp.batch(items,copies=51)
        with self.assertRaises(pos.Problem):lp.make_label({"sku":"LONG","barcode":"A"*80})
        with TemporaryDirectory() as tmp:
            file=Path(tmp)/"labels.pdf";lp.write_pdf(file,labels)
            self.assertIn(b"/Count 10",file.read_bytes())
if __name__=="__main__":unittest.main()
