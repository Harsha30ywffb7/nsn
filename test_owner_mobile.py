import os,shutil,ssl,subprocess,tempfile,threading,time,unittest
from contextlib import closing
from pathlib import Path
from urllib.request import build_opener,HTTPSHandler,HTTPCookieProcessor,ProxyHandler,Request
from urllib.error import HTTPError
from urllib.parse import urlencode
from http.cookiejar import CookieJar
import app, bill_phone, desk_sales, store

class OwnerMobile(unittest.TestCase):
    @unittest.skipUnless(shutil.which('openssl'),'Testing requires openssl')
    def test_report_disallows_plaintext_and_limits_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); key=p/'dummy.key';crt=p/'dummy.pem'
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(crt)],check=True,capture_output=True)
            for secure in (False,True):
                with app.Server(('127.0.0.1',0),bill_phone.BillingPhone) as srv:
                    h=f"127.0.0.1:{srv.server_port}"
                    srv.base=('https://' if secure else 'http://')+h;srv.hosts={h};srv.tls=secure;srv.data=p/'data.db';srv.customer_only=True
                    if secure:
                        c=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);c.load_cert_chain(crt,key);srv.socket=c.wrap_socket(srv.socket,server_side=True)
                    with closing(srv.db()) as db:
                        desk_sales.init(db)
                        db.execute("INSERT OR IGNORE INTO users(name,hash,role) VALUES('owner',?,'owner')",(store.secret('Dummy-Passphrase-Testing'),))
                        if not db.execute('SELECT 1 FROM customers').fetchone():
                            store.join(db,"Fictional Client",'9000000001','492583',False,int(time.time()))
                    th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
                    try:
                        op=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context(cafile=str(crt))),HTTPCookieProcessor(CookieJar()))
                        if not secure:
                            with self.assertRaises(HTTPError) as cm:op.open(srv.base+'/owner-daily',timeout=4)
                            self.assertEqual(cm.exception.code,403)
                            continue
                        url=srv.base+'/owner-daily'
                        with op.open(url,timeout=4) as f:self.assertIn(b'Owner password',f.read())
                        req=Request(url,data=urlencode(dict(password='Dummy-Passphrase-Testing')).encode(),headers={'Origin':srv.base})
                        with op.open(req,timeout=4) as f:
                            body=f.read();self.assertIn(b'Daily totals',body)
                            self.assertNotIn(b'9000000001',body);self.assertNotIn(b'Fictional Client',body)
                    finally:srv.shutdown();th.join(3)
