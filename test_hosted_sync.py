from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json,sqlite3,threading,unittest,time
from http.client import HTTPConnection
from urllib.parse import urlencode
import hosted_sync as cache
import hosted_rewards as host
import hosted_client
import desk_sales, ledger_bridge, pos
from test_browser import Claim
from test_hosted_rewards import HOST,BASE,PHONE,PIN,KEY

class FakeClient:
    base=BASE
    def __init__(self,events):self.rows=events
    def claims(self,after,feed):
        return {'feed_id':'f'*32,'events':[x for x in self.rows if x['seq']>after][:1],'more':sum(x['seq']>after for x in self.rows)>1}
    def sale_key(self,ref):return host.identity(KEY,'receipt',ref)

class SyncTest(unittest.TestCase):
 def test_refresh_persists_cursor_and_dedupes_then_later_fetches_new(self):
    with TemporaryDirectory() as t:
     path=Path(t)/'laptop.sqlite'
     c=FakeClient([{'seq':1,'sale_key':'a'*64,'claimed_at':1000},{'seq':2,'sale_key':'b'*64,'claimed_at':1100}])
     with closing(sqlite3.connect(path,isolation_level=None)) as db:
      desk_sales.init(db)
     self.assertEqual(cache.sync(path,c,max_pages=1),(1,True))
     self.assertEqual(cache.sync(path,c),(1,False))
     self.assertEqual(cache.sync(path,c),(0,False))
     c.rows.append({'seq':3,'sale_key':'b'*64,'claimed_at':1150})
     c.rows.append({'seq':4,'sale_key':'c'*64,'claimed_at':1200})
     self.assertEqual(cache.sync(path,c),(1,False))
     with closing(sqlite3.connect(path)) as db:
      self.assertEqual(len(cache.history(db,c.base)),3)
      self.assertEqual(db.execute('SELECT COUNT(*) FROM receipts').fetchone()[0],0)
 def test_hosted_claim_journal_privacy_and_no_second_sync_copy(self):
    with TemporaryDirectory() as t:
     local=Path(t)/'local.sqlite'; cloud=Path(t)/'cloud.sqlite'
     ts=int(time.time())
     with closing(sqlite3.connect(local,isolation_level=None)) as db:
      db.row_factory=sqlite3.Row
      desk_sales.init(db)
      pos.upsert_item(db,'T-A','Test shirt',retail=250000,cost=150000)
      ledger_bridge.stock_purchase(db,'DEMO', [dict(sku='T-A',qty=2,cost=150000)],'owner',ts)
      sale,_=desk_sales.sale_checkout(db,'MATCH-ME',PHONE,[dict(sku='T-A',qty=1,price=250000)],
       [dict(mode='cash',amount=250000)],'owner',ts,tier='retail',checked=True,minimum=200000)
      db.execute("INSERT INTO hosted_receipt_attempts(ref) VALUES (?)",(sale['ref'],))
      cfg=dict(db.execute('SELECT key,value FROM settings'))
     s=host.server(cloud,HOST,KEY,0)
     w=threading.Thread(target=s.serve_forever,daemon=True);w.start()
     def http(route,payload=None,api=False,cookie='',auth=True):
      c=HTTPConnection('127.0.0.1',s.server_port,timeout=5)
      headers={'Host':HOST}
      if api:headers.update({'Authorization':'Bearer '+(KEY if auth else 'invalid'),'Content-Type':'application/json'})
      elif payload is not None:headers.update({'Origin':BASE,'Content-Type':'application/x-www-form-urlencoded'})
      if cookie:headers['Cookie']=cookie
      try:
       c.request('GET' if payload is None else 'POST',route,body=(json.dumps(payload) if api else urlencode(payload)) if payload is not None else None,headers=headers)
       r=c.getresponse();return r.status,dict(r.getheaders()),r.read()
      finally:c.close()
     class Adapter(hosted_client.Client):
      def call(self,p,data):
       code,_,raw=http(p,data,True)
       if code!=200:raise ValueError(raw)
       return json.loads(raw)
     client=Adapter(BASE,KEY)
     try:
      client.publish(cfg,test=True)
      self.assertEqual(http('/counter/claims',{'after':0},True,auth=False)[0],403)
      path=client.issue(PHONE,'MATCH-ME').removeprefix(BASE)
      self.assertEqual(cache.sync(local,client),(0,False))
      local.rename(local.with_suffix('.off'))
      status,h,_=http(path,dict(mobile=PHONE,pin=PIN))
      self.assertEqual(status,303)
      cookie=h['Set-Cookie'].split(';',1)[0]
      csrf=Claim(http(path,cookie=cookie)[2].decode()).csrf
      self.assertEqual(http(path,dict(csrf=csrf),cookie=cookie)[0],303)
      self.assertEqual(http(path,dict(csrf=csrf),cookie=cookie)[0],400)
      local.with_suffix('.off').rename(local)
      feed=client.claims(0,'')
      self.assertNotIn(PHONE,json.dumps(feed))
      self.assertNotIn('MATCH-ME',json.dumps(feed))
      self.assertEqual(cache.sync(local,client),(1,False))
      self.assertEqual(cache.sync(local,client),(0,False))
      with closing(sqlite3.connect(local)) as db:
       self.assertEqual(cache.history(db,client.base)[0][1:3],('MATCH-ME',PHONE))
       self.assertEqual(db.execute('SELECT COUNT(*) FROM receipts').fetchone()[0],0)
     finally:s.shutdown();s.server_close();w.join(2)
 def test_full_reversal_keeps_original_reference_and_adjusts_stock_once(self):
    import tempfile
    with tempfile.TemporaryDirectory() as t, closing(sqlite3.connect(Path(t)/'test.sqlite',isolation_level=None)) as db:
     db.row_factory=sqlite3.Row;desk_sales.init(db)
     pos.upsert_item(db,'ITEM001','Dummy dress',retail=250000,cost=150000)
     ledger_bridge.stock_purchase(db,'SOURCE01',[dict(sku='ITEM001',qty=5,cost=150000)],'owner',101)
     sale,_=desk_sales.sale_checkout(db,'SALE-01','',[dict(sku='ITEM001',qty=2,price=250000)],
             [dict(mode='cash',amount=500000)],'owner',102,tier='retail',checked=False,minimum=200000)
     self.assertEqual(desk_sales.bill_gross_profit(db,sale),200000)
     ledger_bridge.return_sale(db,'SALE-01','R-A',[dict(line_no=1,qty=1,restock=True)],'owner',103)
     sale=pos.get_sale(db,'SALE-01')
     lines=desk_sales.remaining_bill_lines(db,sale,True)
     self.assertEqual(lines,[dict(line_no=1,qty=1,restock=True)])
     ledger_bridge.return_sale(db,'SALE-01','R-B',lines,'owner',104)
     sale=pos.get_sale(db,'SALE-01')
     self.assertEqual(sale['status'],'returned')
     self.assertEqual(sale['original_net'],500000)
     self.assertEqual(desk_sales.remaining_bill_lines(db,sale,True),[])
     self.assertEqual(desk_sales.bill_gross_profit(db,sale),0)
