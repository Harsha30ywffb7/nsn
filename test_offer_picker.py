import sqlite3,unittest,json
from contextlib import closing
import pos,offer_picker,campaign

class OfferPickerTests(unittest.TestCase):
 def test_pages_cover_all_active_stock_and_search_is_literal(self):
  with closing(sqlite3.connect(':memory:')) as db:
   db.row_factory=sqlite3.Row
   pos.init(db)
   for i in range(offer_picker.PAGE+5):
    pos.upsert_item(db,'K-'+str(i),f'Kurta {i:03}',barcode=f'111000{i:04}',size='M',color='Navy',retail=120000)
   pos.upsert_item(db,'TEST-PCT','Scarf 100% cotton',size='XL',color='Indigo',barcode='7020010021')
   pos.upsert_item(db,'ARCHIVED-1','Scarf 100% silk')
   pos.set_item_active(db,'ARCHIVED-1',False)
   first,b=offer_picker.get_page(db,'')
   second,c=offer_picker.get_page(db,'',1)
   self.assertEqual(len(first),offer_picker.PAGE)
   self.assertTrue(b)
   self.assertFalse(c)
   self.assertEqual(len({r['sku'] for r in first+second}),offer_picker.PAGE+6)
   for search in ('100%','indigo','xl','7020010021','test-pct'):
    found,_=offer_picker.get_page(db,search)
    self.assertEqual([r['sku'] for r in found],['TEST-PCT'])
   valid,unavailable=offer_picker.checked_items(db,['ARCHIVED-1','TEST-PCT','7020010021'])
   self.assertEqual(valid,{'TEST-PCT'})
   self.assertEqual(set(unavailable),{'ARCHIVED-1','7020010021'})
 def test_real_campaign_only_uses_selected_skus(self):
  selection=offer_picker.Selection(['N-M','K-L'])
  self.assertFalse(selection.toggle('N-M'))
  self.assertTrue(selection.toggle('S-L'))
  self.assertEqual(selection.as_list(),['K-L','S-L'])
  rule=dict(active=1,expires=100,kind='buy-get',min_qty=1,value=1,skus=json.dumps(selection.as_list()),min_bill=0)
  lines=[dict(sku='K-L',price=120000,qty=1),dict(sku='S-L',price=90000,qty=1),dict(sku='N-M',price=10000,qty=1)]
  self.assertEqual(campaign.discount(rule,lines,99),[0,90000,0])
  selection.toggle('S-L')
  rule['skus']=json.dumps(selection.as_list())
  with self.assertRaises(ValueError):campaign.discount(rule,lines,99)
 def test_bogo_checkout_keeps_both_stock_units_and_charges_cheaper_zero(self):
  import desk_sales,ledger_bridge
  with closing(sqlite3.connect(':memory:',isolation_level=None)) as db:
   db.row_factory=sqlite3.Row
   desk_sales.init(db)
   prices={'DRESS-A':120000,'DRESS-B':90000,'DRESS-C':10000}
   for sku,amt in prices.items():pos.upsert_item(db,sku,sku,retail=amt,cost=amt//2)
   ledger_bridge.stock_purchase(db,'BOGO-STOCK',[dict(sku=k,qty=2,cost=v//2) for k,v in prices.items()],'owner',1)
   selected=offer_picker.Selection(['DRESS-A','DRESS-B'])
   db.execute("""INSERT INTO shop_item_offers(name,kind,min_qty,value,skus,expires,active,code,min_bill)
                VALUES('BOGO test','buy-get',1,1,?,5000,1,'',0)""",(json.dumps(selected.as_list()),))
   lines=[dict(sku=k,qty=1,price=v) for k,v in prices.items()]
   self.assertEqual(campaign.matches(db,lines[:1],100),[])
   self.assertEqual(campaign.matches(db,lines,100),[('BOGO test','',90000)])
   sale,_=desk_sales.sale_checkout(db,'BOGO-BILL','',lines,[dict(mode='cash',amount=130000)],'owner',100,
                    tier='retail',checked=False,minimum=200000,promotion='BOGO test')
   self.assertEqual(sale['net'],130000)
   self.assertEqual({x['sku']:x['net'] for x in sale['lines']},{'DRESS-A':120000,'DRESS-B':0,'DRESS-C':10000})
   self.assertEqual([pos.find_item(db,k)['stock'] for k in prices],[1,1,1])
