import json,sqlite3,time,unittest
import campaign,desk_sales as d,ledger_bridge,pos,store

class CampaignCase(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:",isolation_level=None)
        self.db.row_factory=sqlite3.Row;d.init(self.db);self.now=int(time.time())
        for sku in ['D1','D2','D3','OTHER']:
            pos.upsert_item(self.db,sku,sku,retail=100000)
        ledger_bridge.stock_purchase(self.db,'P1',[{'sku':x,'qty':5,'cost':50000} for x in ('D1','D2','D3','OTHER')],'owner',self.now)
        self.db.execute("INSERT INTO shop_item_offers VALUES(?,?,?,?,?,?,?,?,?)",('Dresses','percent',1,10,json.dumps(['D1','D2','D3']),self.now+3600,1,'DRESS10',150000))
    def tearDown(self):self.db.close()
    def items(self,first='D1'):
        return [dict(sku=first,price=100000,qty=1),dict(sku='OTHER',price=100000,qty=1)]
    def test_any_one_of_three_and_mixed_cart(self):
        for k in ('D1','D2','D3'):
            rows=self.items(k)
            self.assertEqual(campaign.matches(self.db,rows,self.now),[('Dresses','DRESS10',10000)])
            sale,_=d.sale_checkout(self.db,'B-'+k,'',rows,[dict(mode='cash',amount=190000)],'owner',self.now,tier='retail',checked=False,minimum=200000,coupon_code='dress10')
            self.assertEqual(sale['net'],190000)
            self.assertEqual([x['discount'] for x in sale['lines']],[10000,0])
    def test_minimum_expiry_and_other_products(self):
        self.assertEqual(campaign.matches(self.db,[self.items()[0]],self.now),[])
        self.assertEqual(campaign.matches(self.db,self.items('OTHER'),self.now),[])
        self.assertEqual(campaign.matches(self.db,self.items(),self.now+3601),[])
        with self.assertRaises(store.Problem):
            d.sale_checkout(self.db,'B-X','',self.items(),[],'owner',self.now+3601,tier='retail',checked=False,minimum=200000,coupon_code='DRESS10')
        self.assertEqual(pos.find_item(self.db,'D1')['stock'],5)
    def test_matching_no_code_and_no_stacking(self):
        self.db.execute("UPDATE shop_item_offers SET code=''")
        self.assertEqual(campaign.matches(self.db,self.items(),self.now),[('Dresses','',10000)])
        s,_=d.sale_checkout(self.db,'B1','',self.items(),[dict(mode='upi',amount=190000)],'owner',self.now,tier='retail',checked=False,minimum=200000,promotion='Dresses')
        self.assertEqual(s['discount'],10000)
        with self.assertRaises(store.Problem):
            d.sale_checkout(self.db,'B2','',self.items(),[],'owner',self.now,tier='retail',checked=False,minimum=200000,promotion='Dresses',coupon_code='SECRET')
