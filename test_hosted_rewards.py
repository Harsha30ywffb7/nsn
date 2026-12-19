"""Issue as counter, discard the local bill database, then claim against the hosted store."""
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json, sqlite3, threading, time, unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
import desk_sales, ledger_bridge, pos
import hosted_rewards as host
import store
from test_browser import Claim

HOST='rewards.demo.invalid';BASE='https://'+HOST
KEY='4f'*32;PHONE='9000000085';PIN='189642'
class HostedTests(unittest.TestCase):
 def test_paid_receipt_outlives_shop_shutdown_and_keep_one_stamp(self):
  with TemporaryDirectory() as t:
   local=Path(t)/'laptop.sqlite';cloud=Path(t)/'host.sqlite'
   srv=host.server(cloud,HOST,KEY,0)
   ts=int(time.time())
   with closing(sqlite3.connect(local,isolation_level=None)) as db:
    db.row_factory=sqlite3.Row
    desk_sales.init(db)
    pos.upsert_item(db,'DEM-01','Dummy kurta should not be on host',retail=250000,cost=130000)
    ledger_bridge.stock_purchase(db,'BUY-DEMO',[dict(sku='DEM-01',qty=2,cost=130000)],'owner',ts)
    sale,_=desk_sales.sale_checkout(db,'LOCAL-BILL-99',PHONE,[dict(sku='DEM-01',qty=1,price=250000)],
     [dict(mode='cash',amount=250000)],'owner',ts,tier='retail',checked=True,minimum=200000)
    cfg=dict(db.execute('SELECT key,value FROM settings'))
   cfg.update(reward_layout='One card: bonus on first-ever purchase',reward_first='2',reward_goal='8')
   w=threading.Thread(target=srv.serve_forever,daemon=True);w.start()
   def call(path,params=None,api=False,cookie='',key=KEY,origin=BASE):
    c=HTTPConnection('127.0.0.1',srv.server_port,timeout=8)
    h={'Host':HOST}
    if api:h.update({'Authorization':'Bearer '+key,'Content-Type':'application/json'})
    elif params is not None:h.update({'Content-Type':'application/x-www-form-urlencoded','Origin':origin})
    if cookie:h['Cookie']=cookie
    try:
     c.request('GET' if params is None else 'POST',path,body=(json.dumps(params) if api else urlencode(params)) if params is not None else None,headers=h)
     r=c.getresponse();return r.status,dict(r.getheaders()),r.read()
    finally:c.close()
   try:
    for route in ('/owner-daily','/staff','/billing/cash','/stock','/join'):
     self.assertEqual(call(route)[0],404)
    self.assertEqual(call('/counter/config',cfg,True,key='wrong')[0],403)
    self.assertEqual(call('/counter/config',cfg,True)[0],200)
    phone_key=host.identity(KEY,'member',PHONE)
    purchase={'member':phone_key,'sale_key':host.identity(KEY,'receipt',sale['ref'])}
    path=json.loads(call('/counter/issue',purchase,True)[2])['path']
    self.assertEqual(json.loads(call('/counter/issue',purchase,True)[2])['path'],path)
    del sale
    local.rename(local.with_suffix('.closed')) # After issue, shop process/database is unavailable to hosted flow.
    self.assertEqual(call(path)[0],200)
    form=dict(mobile=PHONE,pin=PIN)
    self.assertEqual(call(path,dict(form,mobile='9000000086'))[0],400)
    status,headers,_=call(path,form)
    self.assertEqual(status,303);self.assertIn('; Secure',headers['Set-Cookie'])
    cookie=headers['Set-Cookie'].split(';',1)[0]
    csrf=Claim(call(path,cookie=cookie)[2].decode()).csrf
    self.assertTrue(csrf)
    self.assertEqual(call(path,dict(csrf=csrf),cookie=cookie,origin='http://'+HOST)[0],403)
    self.assertEqual(call(path,dict(csrf=csrf),cookie=cookie)[0],303)
    self.assertEqual(call(path,dict(csrf=csrf),cookie=cookie)[0],400)
    self.assertIn('Stamps · 2/8',call('/card',cookie=cookie)[2].decode())
    self.assertEqual(json.loads(call('/counter/member',{'member':phone_key},True)[2])['claimed_visits'],1)
    self.assertEqual(json.loads(call('/counter/void',purchase,True)[2])['status'],'already claimed')
    other=dict(purchase,sale_key=sha256(b'dummy second bill').hexdigest())
    cancelled=json.loads(call('/counter/issue',other,True)[2])['path']
    self.assertEqual(json.loads(call('/counter/void',other,True)[2])['status'],'void')
    self.assertEqual(call(cancelled)[0],400)
    with closing(srv.db()) as db:
     self.assertEqual(db.execute('SELECT phone,name FROM customers').fetchone()['phone'],phone_key)
     self.assertNotIn(PHONE,'\n'.join(db.iterdump()))
     self.assertNotIn('LOCAL-BILL-99','\n'.join(db.iterdump()))
     self.assertFalse(db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='pos_items'").fetchone()[0])
   finally:srv.shutdown();srv.server_close();w.join(3)
