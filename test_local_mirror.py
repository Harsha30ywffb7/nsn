from tempfile import TemporaryDirectory
from pathlib import Path
import sqlite3,unittest,csv
from contextlib import closing
import local_mirror as m, pos
class TestMirror(unittest.TestCase):
    def test_updates_same_invoice_without_contact_data(self):
        with TemporaryDirectory() as t, closing(sqlite3.connect(':memory:',isolation_level=None)) as db:
            f=Path(t)/'same.csv'
            db.row_factory=sqlite3.Row;pos.init(db)
            pos.upsert_item(db,'A','Dress',retail=250000)
            pos.stock_purchase(db,'P',[dict(sku='A',qty=2,cost=50000)],'owner',1)
            pos.save_sale(db,'B-1','9000000001',[dict(sku='A',qty=1)],[dict(mode='cash',amount=50000)],'owner',2)
            m.onedb(db,f)
            self.assertIn('2000.00',f.read_text(encoding='utf-8-sig'))
            pos.pay_sale(db,'B-1','P2',200000,'upi','owner',3);m.onedb(db,f)
            with f.open(encoding='utf-8-sig') as h:r=list(csv.DictReader(h))
            self.assertEqual(len(r),1);self.assertEqual(r[0]['Balance INR'],'0.00')
            self.assertEqual(r[0]['Paid less refunds INR'],'2500.00')
            self.assertIn('Dress',r[0]['Product names and variants'])
            self.assertEqual(r[0]['Tax amount INR'],'')
            self.assertEqual(r[0]['Sequence'],'1')
            self.assertNotIn('9000000001',f.read_text())
