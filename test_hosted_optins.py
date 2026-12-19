"""End-to-end local demo: suggested choice alone is not consent."""
from contextlib import closing
from tempfile import TemporaryDirectory
from pathlib import Path
from http.client import HTTPConnection
from urllib.parse import urlencode
import json,sqlite3,threading,time,unittest
import hosted_rewards as host
import hosted_client
import consent_sync
import desk_sales, ledger_bridge, pos
from test_browser import Claim

KEY='63'*32; HOST='rewards.demo.invalid';BASE='https://'+HOST
ONE='9000000012';TWO='9000000013';PIN='497261'
class HostedOptinsTest(unittest.TestCase):
 def test_default_checkbox_does_not_register_and_withdrawal_syncs(self):
  with TemporaryDirectory() as d:
   laptop=Path(d)/'counter.sqlite';remote=Path(d)/'hosted.sqlite'
   with closing(sqlite3.connect(laptop,isolation_level=None)) as db:
    db.row_factory=sqlite3.Row
    desk_sales.init(db)
    pos.upsert_item(db,'DEMO-C','Dummy stock',retail=250000,cost=130000)
    ledger_bridge.stock_purchase(db,'DEMO-C1',[dict(sku='DEMO-C',qty=4,cost=130000)],'owner',int(time.time()))
    for i,ph in enumerate((ONE,TWO),1):
     ref='DEMO-'+str(i)
     desk_sales.sale_checkout(db,ref,ph,[dict(sku='DEMO-C',qty=1,price=250000)],[dict(mode='cash',amount=250000)],
      'owner',int(time.time()),tier='retail',checked=True,minimum=200000)
     db.execute("INSERT INTO hosted_receipt_attempts(ref) VALUES(?)",(ref,))
    cfg=dict(db.execute('SELECT key,value FROM settings'))
   s=host.server(remote,HOST,KEY,0)
   thread=threading.Thread(target=s.serve_forever,daemon=True);thread.start()
   def http(p,params=None,auth=False,cookie='',origin=BASE,authorized=True):
    req=HTTPConnection('127.0.0.1',s.server_port,timeout=5)
    h={'Host':HOST}
    if auth:h.update({'Authorization':'Bearer '+(KEY if authorized else 'wrong'),'Content-Type':'application/json'})
    elif params is not None:h.update({'Origin':origin,'Content-Type':'application/x-www-form-urlencoded'})
    if cookie:h['Cookie']=cookie
    try:
     req.request('GET' if params is None else 'POST',p,body=(json.dumps(params) if auth else urlencode(params)) if params is not None else None,headers=h)
     r=req.getresponse();return r.status,dict(r.getheaders()),r.read()
    finally:req.close()
   class Adapter(hosted_client.Client):
    def call(self,p,data):
     status,h,raw=http(p,data,True)
     if status!=200:raise ValueError(raw)
     return json.loads(raw)
   c=Adapter(BASE,KEY)
   try:
    c.publish(cfg,test=True)
    for i,phone in enumerate((ONE,TWO),1):
     p=c.issue(phone,'DEMO-'+str(i)).removeprefix(BASE)
     self.assertIn(b'name="wa_rewards" value="yes" checked',http(p)[2])
     # Both submit a checked box. Only one selects the distinct yes button.
     submitted={'mobile':phone,'pin':PIN,'wa_rewards':'yes','wa_action':'allow' if i==2 else 'skip'}
     status,h,_=http(p,submitted)
     self.assertEqual(status,303)
     cookie=h['Set-Cookie'].split(';',1)[0]
     csrf=Claim(http(p,cookie=cookie)[2].decode()).csrf
     self.assertEqual(http(p,{'csrf':csrf},cookie=cookie)[0],303)
     self.assertEqual(c.status(phone)['claimed_visits'],1)
     self.assertEqual(c.active_optin(phone),i==2)
    self.assertEqual(http('/counter/whatsapp-consents',{},True,authorized=False)[0],403)
    self.assertNotIn(TWO,json.dumps(c.optins(0,'')))
    consent_sync.refresh(laptop,c)
    with closing(sqlite3.connect(laptop)) as db:self.assertEqual([x[1] for x in consent_sync.rows(db,c)],[TWO])
    card=http('/card',cookie=cookie)[2]
    self.assertIn(b'value="yes" checked',card)
    csrf=Claim(card.decode()).csrf
    self.assertEqual(http('/preferences',{'csrf':csrf},cookie=cookie,origin='https://else.invalid')[0],403)
    self.assertEqual(http('/preferences',{'csrf':csrf},cookie=cookie)[0],303)
    self.assertFalse(c.active_optin(TWO))
    consent_sync.refresh(laptop,c);consent_sync.refresh(laptop,c)
    with closing(sqlite3.connect(laptop)) as db:self.assertEqual(consent_sync.rows(db,c),[])
    self.assertEqual(c.status(TWO)['claimed_visits'],1)
   finally:s.shutdown();s.server_close();thread.join(2)
