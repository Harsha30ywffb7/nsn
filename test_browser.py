"""Combined register→claim via /bill QR. Optional real browser: NSN_CHROMIUM=/path/to/chrome."""
from contextlib import closing, contextmanager
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request
import os
import threading
import time
import unittest

import app
import bill_phone
import counter
import desk_sales
import ledger_bridge
import pos

TEST_NUMBER='9000000001'
TEST_PIN='497325'

@contextmanager
def fixture():
    with TemporaryDirectory() as d:
        s=app.Server(('127.0.0.1',0),bill_phone.BillingPhone)
        host='127.0.0.1:'+str(s.server_port)
        s.base='http://'+host; s.hosts={host}; s.tls=False
        s.customer_only=True; s.lan=True; s.data=Path(d)/'combined.sqlite3'
        with closing(s.db()) as db:
            desk_sales.init(db)
            ts=int(time.time())
            pos.upsert_item(db,'TEST-001','Test garment',retail=250000,cost=80000)
            ledger_bridge.stock_purchase(db,'ST-1',[dict(sku='TEST-001',qty=4,cost=80000)],'owner',ts)
            sale,token=desk_sales.sale_checkout(db,'SALE-01',TEST_NUMBER,[dict(sku='TEST-001',qty=1,price=250000)],
                              [dict(mode='upi',amount=250000)],'owner',ts,tier='retail',checked=True,minimum=200000)
        t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        try:yield s,'/bill/'+token
        finally:
            s.shutdown();s.server_close();t.join(3)

class Claim(HTMLParser):
    def __init__(self, text):
        super().__init__();self.csrf=None;self.feed(text)
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='input' and a.get('name')=='csrf' and a.get('value'):
            self.csrf=a['value']

class CombinedBrowserTest(unittest.TestCase):
    def test_phone_http_enroll_claim_replay_and_match(self):
        with fixture() as (s,path):
            op=build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
            def go(path,form=None,origin=None):
                headers={}
                if form is not None:
                    if origin is not None:headers['Origin']=origin
                    return op.open(Request(s.base+path,data=urlencode(form).encode(),headers=headers),timeout=5)
                return op.open(s.base+path,timeout=5)
            with go(path) as f:
                self.assertEqual(f.headers.get('Referrer-Policy'),'same-origin')
                self.assertIn('Join rewards',f.read().decode())
            join=dict(action='join',name='Fictional Shopper',mobile=TEST_NUMBER,pin=TEST_PIN)
            with self.assertRaises(HTTPError) as ctx:go(path,join)
            self.assertEqual(ctx.exception.code,403)
            with self.assertRaises(HTTPError) as ctx:go(path,dict(join,mobile='9000000002'),s.base)
            self.assertIn('mobile number you gave at the counter',ctx.exception.read().decode())
            with go(path,join,s.base) as f:
                claim=Claim(f.read().decode())
            self.assertIsNotNone(claim.csrf)
            with go(path,dict(action='claim',csrf=claim.csrf),s.base) as f:
                body=f.read().decode()
                self.assertIn('Welcome bonus · 2/2',body)
                self.assertIn('Purchase reward · 1/6',body)
            with self.assertRaises(HTTPError) as ctx:go(path)
            self.assertEqual(ctx.exception.code,400)
            with closing(s.db()) as db:
                self.assertEqual(counter.customer_for_bill(db,TEST_NUMBER)['name'],'Fictional Shopper')
                self.assertEqual(db.execute("SELECT COUNT(*) FROM receipts WHERE status='claimed'").fetchone()[0],1)

    @unittest.skipUnless(os.environ.get('NSN_CHROMIUM'),'NSN_CHROMIUM not supplied')
    def test_actual_chromium_enroll_and_auto_claim(self):
        from playwright.sync_api import sync_playwright
        with fixture() as (s,path), sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.environ['NSN_CHROMIUM'],
               args=['--no-sandbox','--no-proxy-server','--single-process','--no-zygote'],timeout=7000)
            try:
                page=browser.new_page(viewport={'width':390,'height':780})
                page.goto(s.base+path)
                page.get_by_label('Your name').fill('Fictional Shopper')
                page.get_by_label('Mobile number on your bill').fill(TEST_NUMBER)
                page.get_by_label('Six-digit PIN').fill(TEST_PIN)
                page.get_by_role('button',name='Join rewards').click()
                page.get_by_text('Purchase reward · 1/6').wait_for(timeout=8000)
                page.get_by_text('Welcome bonus · 2/2').wait_for(timeout=3000)
                self.assertEqual(page.goto(s.base+path).status,400)
                with closing(s.db()) as db:
                    self.assertEqual(counter.customer_for_bill(db,TEST_NUMBER)['name'],'Fictional Shopper')
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM receipts WHERE status='claimed'").fetchone()[0],1)
            finally:
                browser.close()

if __name__=='__main__':unittest.main()
