"""Exercise the customer-only origin through an emulated HTTPS edge; no public service is opened."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from http.client import HTTPConnection
import threading,time,unittest
from unittest.mock import patch,MagicMock
import public_rewards as pr
import desk_sales, pos, ledger_bridge, store, receipt
from test_browser import Claim

HOST='rewards.test.invalid'
BASE='https://'+HOST
MOBILE='9000000082'
PIN='496831'
class PublicRewardTest(unittest.TestCase):
 def test_route_isolation_paid_bill_signed_cookie_claim_replay(self):
  with TemporaryDirectory() as tmp:
   srv=pr.listener(Path(tmp)/'shop.sqlite3',HOST,True,0)
   self.assertFalse(srv.public_ready)
   with closing(srv.db()) as db:
    desk_sales.init(db)
    pos.upsert_item(db,'TEST-K','Dummy kurta',retail=250000,cost=100000)
    ledger_bridge.stock_purchase(db,'STOCK1',[dict(sku='TEST-K',qty=2,cost=100000)],'owner',int(time.time()))
    _,ticket=desk_sales.sale_checkout(db,'TEST-PUBLIC-01',MOBILE,[dict(sku='TEST-K',qty=1,price=250000)],
      [dict(mode='cash',amount=250000)],'owner',int(time.time()),tier='retail',checked=True,minimum=200000)
   path='/bill/'+ticket
   t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
   def call(p,data=None,cookie='',origin=BASE,host=HOST):
    c=HTTPConnection('127.0.0.1',srv.server_port,timeout=8);h={'Host':host,'CF-Connecting-IP':'203.0.113.8'}
    if data is not None:h.update(Origin=origin,**{'Content-Type':'application/x-www-form-urlencoded'})
    if cookie:h['Cookie']=cookie
    try:
     c.request('GET' if data is None else 'POST',p,body=urlencode(data) if data is not None else None,headers=h)
     r=c.getresponse();return r.status,dict(r.getheaders()),r.read()
    finally:c.close()
   try:
    for p in ('/staff','/staff/login','/owner-daily','/join','/reports','/billing','/stock'):
     self.assertEqual(call(p)[0],404,p)
    self.assertEqual(call('/health/rewards',host='localhost')[0],400)
    self.assertEqual(call('/health/rewards')[2].decode(),srv.challenge)
    self.assertEqual(call('/card')[0],303)
    self.assertEqual(call(path)[0],200)
    form=dict(action='join',name='Fictional Shopper',mobile=MOBILE,pin=PIN)
    self.assertEqual(call(path,form,origin='http://'+HOST)[0],403)
    self.assertEqual(call(path,dict(form,mobile='9000000083'))[0],400)
    status,h,_=call(path,form);self.assertEqual(status,303)
    self.assertIn('; Secure',h['Set-Cookie']);self.assertIn('HttpOnly',h['Set-Cookie'])
    cookie=h['Set-Cookie'].split(';',1)[0]
    status,_,payload=call(path,cookie=cookie);self.assertEqual(status,200)
    valid=Claim(payload.decode()).csrf
    self.assertEqual(call(path,dict(action='claim',csrf='bad'),cookie)[0],400)
    self.assertEqual(call(path,dict(action='claim',csrf=valid),cookie)[0],303)
    self.assertIn('Purchase reward · 1/6',call('/card',cookie=cookie)[2].decode())
    self.assertEqual(call(path,dict(action='claim',csrf=valid),cookie)[0],400)
    self.assertEqual(call('/owner-daily',{},cookie)[0],404)
    with closing(srv.db()) as db:self.assertEqual(store.count(db,MOBILE),1)
   finally:srv.shutdown();srv.server_close();t.join(2)
 def test_probe_only_marks_this_https_listener(self):
  with TemporaryDirectory() as tmp:
   s=pr.listener(Path(tmp)/'used-only-for-probe',HOST,True,0)
   try:
    oui=MagicMock()
    with patch('public_rewards.build_opener',return_value=oui):
     oui.open.return_value.__enter__.return_value.read.return_value=b'other'
     with self.assertRaises(ValueError):pr.check_live(s)
     self.assertFalse(s.public_ready)
     oui.open.return_value.__enter__.return_value.read.return_value=s.challenge.encode()
     pr.check_live(s)
     self.assertTrue(s.public_ready)
     self.assertEqual(oui.open.call_args[0][0].full_url,BASE+'/health/rewards')
   finally:s.server_close()
  with self.assertRaises(ValueError):pr.hostname('demo.trycloudflare.com',False)
 def test_customer_receipt_does_not_request_shop_wifi(self):
  doc=receipt.render(dict(ref='TEST-1',net=250000,paid=250000,balance=0,lines=[],mobile_data_qr=True),'NSN','Thanks',qr_url=BASE+'/bill/'+'a'*32)
  self.assertIn(b'Scan once',doc);self.assertNotIn(b'Shop Wi-Fi only',doc)
