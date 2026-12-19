"""No live records: test the checkout-linked stamp variants and protected gifts."""
from contextlib import closing
import sqlite3, unittest
import store as st, reward_rules as rr, reward_design as rd

class RulesTests(unittest.TestCase):
 def test_first_bill_two_then_seven_visits_and_cap_lock(self):
  with closing(sqlite3.connect(':memory:',isolation_level=None)) as db:
   db.row_factory=sqlite3.Row
   st.init(db)
   db.executemany('UPDATE settings SET value=? WHERE key=?',[(rr.FIRST,'reward_layout'),('8','reward_goal'),('180000','reward_gift_cap')])
   phone=st.join(db,'Dummy customer','9000000011','382706',False,100)
   st.verified(db,phone,'owner',100)
   def claim(i):
    t=i*st.DAY+100
    code=st.issue(db,phone,'RULE-'+str(i),200000,'owner',True,t)
    st.claim(db,phone,code,t)
    with self.assertRaisesRegex(st.Problem,'already been used'):
     st.claim(db,phone,code,t)
   with self.assertRaisesRegex(st.Problem,'2,000'):
    st.issue(db,phone,'UNDER',199999,'owner',True,100)
   for i in range(1,8):
    claim(i)
    cfg,visits,goal,gifts,plan,cap=st.view_card(db,phone)
    self.assertEqual((plan.filled(visits),plan.slots,gifts,cap),(i+1,8,int(i==7),180000))
    html=rd.render(cfg,'Dummy customer',2,plan.filled(visits),plan.slots,gifts,unified=plan.unified,cap=cap,visits=goal)
    self.assertIn(f'Stamps · {i+1}/8',html)
    self.assertNotIn('Welcome bonus',html)
    self.assertEqual(html.count('aria-label="Stamp '),8)
    if i==1:db.execute("UPDATE settings SET value='250000' WHERE key='reward_gift_cap'")
   with self.assertRaisesRegex(st.Problem,'1,800'):
    st.redeem(db,phone,1,'owner','Garment',180001,9*st.DAY)
   st.redeem(db,phone,1,'owner','Garment',180000,9*st.DAY)
   claim(8)
   _,visits,goal,gifts,plan,cap=st.view_card(db,phone)
   self.assertEqual((plan.filled(visits),plan.slots,goal,gifts,cap),(1,8,8,0,250000))
 def test_margin_examples(self):
  first=rr.rule_config(rr.FIRST,8,2,200000)
  self.assertEqual(first.visits,7)
  self.assertEqual(rr.margin(first,200000,150000,150000,100000),(1400000,100000))
  self.assertEqual(rr.margin(first,250000,150000,150000,100000),(1750000,450000))
 def test_themes_supply_distinct_artwork(self):
  for name,pattern in rd.PATTERNS.items():
   cfg={'brand':'NSN Textiles','reward_theme':name,'card_pattern':pattern,'card_layout':rd.LAYOUTS[name],**dict(zip(rd.PALETTE,rd.THEMES[name]))}
   self.assertIn(f'data-pattern="{pattern}"',rd.render(cfg,'Dummy',0,2,8,unified=True))
   self.assertIn(f'data-pattern={pattern}',rd.CSS)
   self.assertIn(f'data-layout={rd.LAYOUTS[name]}',rd.CSS)
   self.assertIn(f'data-layout="{rd.LAYOUTS[name]}"',rd.render(cfg,'Dummy',0,2,8,unified=True))
  self.assertEqual(len(set(rd.LAYOUTS.values())),10)
 def test_first_paid_bill_via_mobile_qr(self):
  from test_browser import fixture, Claim, TEST_NUMBER, TEST_PIN
  from http.cookiejar import CookieJar
  from urllib.request import Request, build_opener, ProxyHandler, HTTPCookieProcessor
  from urllib.parse import urlencode
  op=build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
  with fixture() as (srv,path):
   with closing(srv.db()) as db:
    db.executemany('UPDATE settings SET value=? WHERE key=?',[(rr.FIRST,'reward_layout'),('8','reward_goal'),('stitched','card_pattern'),('Cobalt Stitch','reward_theme')])
   def post(params):
    with op.open(Request(srv.base+path,headers={'Origin':srv.base},data=urlencode(params).encode()),timeout=5) as r:
     return r.read().decode()
   enroll=post(dict(action='join',name='Fictional Shopper',mobile=TEST_NUMBER,pin=TEST_PIN))
   card=post(dict(action='claim',csrf=Claim(enroll).csrf))
   self.assertIn('Stamps · 2/8',card)
   self.assertIn('data-pattern="stitched"',card)
   self.assertEqual(card.count('class="lc-stamp-logo"'),2)
   self.assertIn('aria-label="Stamp 3: not yet earned">3</span>',card)
   self.assertNotIn('Welcome bonus',card)
 def test_full_logo_fit_matches_all_stamp_shapes(self):
  for theme,preset in rd.THEMES.items():
   cfg={'brand':'NSN','reward_theme':theme,'stamp_art':'logo',**dict(zip(rd.PALETTE,preset))}
   card=rd.render(cfg,'Dummy',0,2,8,unified=True)
   self.assertIn('data-logo-size="full"',card)
   self.assertEqual(card.count('on logo-mark'),2)
   self.assertEqual(card.count('class="lc-stamp-logo"'),2)
   self.assertIn('aria-label="Stamp 3: not yet earned">3</span>',card)
  cfg={'brand':'NSN','stamp_art':'logo','stamp_logo_size':'inset'}
  self.assertIn('data-logo-size="inset"',rd.render(cfg,'Dummy',0,2,8,unified=True))
  self.assertIn('object-fit:contain',rd.CSS)
 def test_thirteen_reference_presets_keep_full_transparent_fox(self):
  from card_references import REFERENCES
  self.assertEqual(len(REFERENCES),13)
  self.assertEqual(len(set(a.slug for a in REFERENCES.values())),13)
  for name,ref in REFERENCES.items():
   cfg=dict(brand='NSN Textiles',reward_theme=name,card_company_details='Chodavaram, Anakapalle',**rd.ref_preset(name))
   card=rd.render(cfg,'Sample',0,2,8,logo='/card-logo',unified=True)
   self.assertIn('data-reference="'+ref.slug+'"',card)
   self.assertEqual(card.count('class="lc-stamp-logo tint"'),2)
   self.assertEqual(card.count('aria-label="Stamp '),8)
   self.assertIn('--lc-front:'+ref.front,card)
   self.assertIn('Chodavaram, Anakapalle',card)
   self.assertIn('data-logo-size="full"',card)
   self.assertIn('src="/card-logo"',card)
   self.assertIn('rgb' if 'rgb' in ref.front else ref.front,card)
   self.assertIn('data-reference='+ref.slug,rd.CSS)
   cfg['stamp_logo_tone']='original'
   self.assertEqual(rd.render(cfg,'Sample',0,2,8,logo='/card-logo',unified=True).count('class="lc-stamp-logo"'),2)
 def test_real_customer_card_reads_selected_reference_colours(self):
  from test_browser import fixture, Claim, TEST_NUMBER, TEST_PIN
  from urllib.parse import urlencode
  from urllib.request import Request, build_opener, ProxyHandler, HTTPCookieProcessor
  from http.cookiejar import CookieJar
  op=build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
  with fixture() as (srv,path):
   preset='08 • Cobalt Stitch'
   settings={**rd.ref_preset(preset),'reward_theme':preset,'reward_layout':rr.FIRST,'reward_goal':'8'}
   with closing(srv.db()) as db:db.executemany('UPDATE settings SET value=? WHERE key=?',[(v,k) for k,v in settings.items()])
   def post(params):
    with op.open(Request(srv.base+path,headers={'Origin':srv.base},data=urlencode(params).encode()),timeout=5) as r:return r.read().decode()
   claim=post(dict(action='join',name='Sample Customer',mobile=TEST_NUMBER,pin=TEST_PIN))
   card=post(dict(action='claim',csrf=Claim(claim).csrf))
   self.assertIn('data-reference="cobalt"',card)
   self.assertEqual(card.count('class="lc-stamp-logo tint"'),2)
   with op.open(srv.base+'/card-logo',timeout=5) as img:self.assertEqual(img.headers['Content-Type'],'image/png')
   with op.open(srv.base+'/style.css',timeout=5) as css:self.assertIn(b'mask:var(--lc-logo-source)',css.read())
