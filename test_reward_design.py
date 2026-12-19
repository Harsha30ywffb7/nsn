import unittest
import sqlite3
from contextlib import closing
from http.cookiejar import CookieJar
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request
import reward_design as rd
import store as st
import time
from test_browser import fixture, Claim, TEST_NUMBER, TEST_PIN

class RewardDesignTest(unittest.TestCase):
 def test_existing_progress_and_welcome_survive_rule_edits(self):
  with closing(sqlite3.connect(':memory:',isolation_level=None)) as db:
   db.row_factory=sqlite3.Row
   st.init(db)
   st.join(db,'Sample Customer',TEST_NUMBER,TEST_PIN,True,1000)
   st.verified(db,TEST_NUMBER,'owner',1000)
   def purchase(i):
    t=i*st.DAY+1000
    token=st.issue(db,TEST_NUMBER,f'TEST-{i}',250000,'owner',True,t)
    st.claim(db,TEST_NUMBER,token,t)
   purchase(1)
   # Recreate a partial card from the older release (no saved cycle target or welcome row).
   db.execute('DELETE FROM reward_cycle_targets')
   db.execute('DELETE FROM reward_welcome')
   db.executemany('UPDATE settings SET value=? WHERE key=?',[('3','reward_goal'),('4','reward_welcome')])
   self.assertEqual(st.welcome(db,TEST_NUMBER),2)
   self.assertEqual(st.progress(db,TEST_NUMBER),(1,1,6))
   for i in range(2,7):purchase(i)
   self.assertEqual(st.progress(db,TEST_NUMBER),(2,0,3))
   purchase(7)
   db.execute("UPDATE settings SET value='5' WHERE key='reward_goal'")
   self.assertEqual(st.progress(db,TEST_NUMBER),(2,1,3))
   purchase(8);purchase(9)
   self.assertEqual(st.progress(db,TEST_NUMBER),(3,0,5))
   self.assertEqual(st.welcome(db,st.join(db,'New customer','9000000003',TEST_PIN,False,1)),4)
   self.assertEqual([tuple(x) for x in db.execute('SELECT cycle,target FROM reward_cycle_targets')],[(1,6),(2,3)])
   for r in db.execute('SELECT * FROM followups WHERE (cycle=2 AND step=3) OR (cycle=1 AND step=6)'):
    self.assertEqual(st.followup_goal(db,r),r['step'])
   self.assertEqual(db.execute('SELECT count(*) FROM rewards WHERE redeemed IS NULL').fetchone()[0],2)
 def test_themes_owned_template_edits_persist_and_appear_after_qr_claim(self):
  op=build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
  with fixture() as (srv,path):
   def get(path,params=None):
    req=Request(srv.base+path,headers={'Origin':srv.base},data=urlencode(params).encode() if params else None)
    with op.open(req,timeout=5) as reply:return reply.read().decode()
   values=dict(zip(rd.PALETTE,rd.THEMES['Cobalt Stitch']))
   values.update(reward_theme='Cobalt Stitch',card_title='Hello {name} <3',card_purchase='Tailor marks',card_welcome='Hello bonus',reward_goal='2',reward_welcome='4')
   with closing(srv.db()) as db:
    db.executemany('UPDATE settings SET value=? WHERE key=?',[(v,k) for k,v in values.items()])
   join=get(path,dict(action='join',name='Demo Shopper',mobile=TEST_NUMBER,pin=TEST_PIN))
   result=get(path,dict(action='claim',csrf=Claim(join).csrf))
   for expected in ('Hello Demo Shopper &lt;3','Tailor marks · 1/2','Hello bonus · 4/4','data-theme="Cobalt Stitch"','src="/card-logo"'):
    self.assertIn(expected,result)
   def subsequent_bill(i):
    ts=int(time.time())
    with closing(srv.db()) as db:
     db.execute("UPDATE receipts SET claimed=claimed-? WHERE status='claimed'",(st.DAY,))
     import desk_sales
     sale,token=desk_sales.sale_checkout(db,'SALE-'+str(i),TEST_NUMBER,[dict(sku='TEST-001',qty=1,price=250000)],
         [dict(mode='upi',amount=250000)],'owner',ts,tier='retail',checked=True,minimum=200000)
    path='/bill/'+token
    return get(path,dict(action='claim',csrf=Claim(get(path)).csrf))
   with closing(srv.db()) as db:
    db.executemany("UPDATE settings SET value=? WHERE key=?",[(v,k) for k,v in
     {'reward_theme':'Ivory Ink','reward_goal':'3','card_purchase':'New marks','accent':'#96283a'}.items()])
   self.assertIn('data-theme="Cobalt Stitch"',get('/card'))
   result=subsequent_bill(2)
   self.assertIn('Tailor marks · 2/2',result)
   self.assertIn('data-theme="Cobalt Stitch"',result)
   self.assertIn('1 gift(s) ready',result)
   result=subsequent_bill(3)
   self.assertIn('data-theme="Ivory Ink"',result)
   self.assertIn('New marks · 1/3',result)
   self.assertIn('Hello bonus · 4/4',result)
   self.assertNotIn('Save for customers',result)
 def test_every_preset_safe_and_all_widgets_have_values(self):
  for name,theme in rd.THEMES.items():
   values={'brand':'NSN Textiles','reward_theme': name,**dict(zip(rd.PALETTE,theme))}
   x=rd.render(values,'<sample>',2,1,6)
   self.assertEqual(x.count('aria-label="Stamp '),8)
   self.assertIn('&lt;sample&gt;',x)
  for goal,welcome in (('0','2'),('99','2'),('6','13')):
   with self.assertRaises(ValueError):rd.rules(goal,welcome)
 def test_custom_thermal_logo_is_embedded(self):
  import receipt
  from brand_logo import png
  from pathlib import Path
  with self.assertRaises(ValueError):png(b'invalid')
  self.assertTrue(png(Path('fox.png').read_bytes(),4096))
  bill=dict(ref='TEST-1',net=250000,paid=250000,balance=0,lines=[])
  for width in (58,80):
   pdf=receipt.render(bill,'NSN Textiles','Thanks',width_mm=width,custom_logo=(2,2,bytes([0,255,90,190])))
   self.assertIn(b'/Width 2 /Height 2 /ColorSpace /DeviceGray',pdf)
   self.assertIn(b'/Logo Do Q',pdf)
 def test_owner_brand_persists_after_restart(self):
  import desk_sales
  with closing(sqlite3.connect(':memory:',isolation_level=None)) as db:
   db.row_factory=sqlite3.Row
   desk_sales.init(db)
   db.execute("UPDATE settings SET value='NSN TEXTILES' WHERE key='brand'")
   desk_sales.init(db)
   self.assertEqual(db.execute("SELECT value FROM settings WHERE key='brand'").fetchone()[0],'NSN TEXTILES')
