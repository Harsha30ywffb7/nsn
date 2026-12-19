"""Standalone HTTPS-edge customer Rewards origin. Never imports a POS database."""
import base64, hmac, json, os, re, secrets, time
from hashlib import sha256
from pathlib import Path
from contextlib import closing
from urllib.parse import urlsplit
import app
import store as st
import reward_design as design
import reward_rules as rules
import device_vault
import hosted_optins

HEX64=re.compile(r'[a-f0-9]{64}')
HEX32=re.compile(r'[a-f0-9]{32}')
BILL=re.compile(r'/bill/([a-f0-9]{32})')
VISIT_WINDOW=14*86400
SECRET_ERROR='Configure a 64-character random shop key.'
def identity(key, kind, value):
    return hmac.new(bytes.fromhex(key),(kind+'|'+value).encode(),sha256).hexdigest()

class Rewards(app.Handler):
    def run(self,post):
        p=urlsplit(self.path).path
        host=self.headers.get('Host','').lower()
        if host not in self.server.hosts:return self.reply('Rewards hostname mismatch.',400,'text/plain')
        if p.startswith('/counter/'):
            if not post:return self.reply('Not found.',404,'text/plain')
            return self.counter_api(p)
        get={'/','/login','/card','/card-logo','/style.css','/upload.js','/logo'}
        allowed={'/login','/logout/client','/preferences'} if post else get
        if p not in allowed and not BILL.fullmatch(p):
            return self.reply('Not found.',404,'text/plain')
        if post:
            n=self.headers.get('Content-Length','')
            if not re.fullmatch(r'[0-9]{1,4}',n) or not 0<int(n)<=4096 or self.headers.get('Transfer-Encoding'):
                return self.reply('Bad request.',400,'text/plain')
            if self.headers.get('Content-Type','').split(';',1)[0]!='application/x-www-form-urlencoded':
                return self.reply('Bad request.',400,'text/plain')
        return super().run(post)
    def json_reply(self,data,status=200):
        return self.reply(json.dumps(data,separators=(',',':')),status,'application/json; charset=utf-8')
    def counter_api(self,p):
        if not secrets.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+self.server.shop_key).encode()):
            return self.json_reply({'error':'Shop connection not authorized.'},403)
        n=self.headers.get('Content-Length','')
        limit=device_vault.SERVICE_MAX if p.startswith('/counter/device/') else 2100000
        if not re.fullmatch(r'[0-9]{1,8}',n) or not 0<int(n)<=limit or self.headers.get('Transfer-Encoding'):
            return self.json_reply({'error':'Invalid request size.'},400)
        try:
            values=json.loads(self.rfile.read(int(n)))
            if not isinstance(values,dict):raise ValueError()
            with closing(self.server.db()) as db:
                if p.startswith('/counter/device/'):
                    return self.json_reply(device_vault.response(db,p,values))
                if p=='/counter/health':
                    return self.json_reply({'service':'nsn-hosted-rewards','v':1,'mode':self.server.mode})
                if p=='/counter/whatsapp-consents':
                    return self.json_reply(hosted_optins.feed(db,values))
                if p=='/counter/whatsapp-consent-status':
                    return self.json_reply(hosted_optins.status(db,values.get('member')))
                if p=='/counter/claims':
                    after=values.get('after',0)
                    if type(after)!=int or not 0<=after<=2**53-1:raise ValueError()
                    epoch=db.execute("SELECT value FROM settings WHERE key='claim_feed_id'").fetchone()[0]
                    with st.tx(db):
                        latest=db.execute('SELECT coalesce(max(seq),0) FROM hosted_claim_events').fetchone()[0]
                        if values.get('feed_id') not in ('',None,epoch) or after>latest:
                            return self.json_reply({'feed_id':epoch,'reset':True,'events':[],'more':False})
                        rows=db.execute("""SELECT seq,sale_key,claimed_at FROM hosted_claim_events
                          WHERE seq>? ORDER BY seq LIMIT 101""",(after,)).fetchall()
                    return self.json_reply({'feed_id':epoch,'events':[dict(x) for x in rows[:100]],'more':len(rows)>100})
                if p=='/counter/config':
                    cfg=design.validated({k:str(values[k]) for k in (*design.DEFAULT,'brand')})
                    cfg['reward_goal'],cfg['reward_welcome']=design.rules(str(values['reward_goal']),str(values['reward_welcome']))
                    layout=str(values['reward_layout']);first=int(values['reward_first']);cap=int(values['reward_gift_cap'])
                    rules.rule_config(layout,int(cfg['reward_goal']),first if layout!=rules.LEGACY else 1,cap)
                    if not 0<cap<100000000 or not 1<=first<=24:raise ValueError()
                    cfg.update(reward_layout=layout,reward_first=str(first),reward_gift_cap=str(cap))
                    logo=values.get('logo','')
                    if logo:
                        if not re.fullmatch(r'data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+',logo):raise ValueError()
                        blob=base64.b64decode(logo.split(',',1)[1],validate=True)
                        if not blob.startswith(b'\x89PNG\r\n\x1a\n' if logo.startswith('data:image/png') else b'\xff\xd8\xff') or len(blob)>1500000:raise ValueError()
                    with st.tx(db):
                        db.executemany('INSERT OR REPLACE INTO settings VALUES(?,?)',{**cfg,'logo':logo}.items())
                        db.execute("INSERT OR REPLACE INTO settings VALUES('hosted_configured','yes')")
                    return self.json_reply({'saved':True})
                if p in ('/counter/void','/counter/issue'):
                    alias=values.get('member','');bill=values.get('sale_key','')
                    if not isinstance(alias,str) or not HEX64.fullmatch(alias) or not isinstance(bill,str) or not HEX64.fullmatch(bill):raise ValueError()
                    with st.tx(db):
                        row=db.execute('SELECT * FROM hosted_bills WHERE sale_key=?',(bill,)).fetchone()
                        if p.endswith('/void'):
                            if row and row['member']!=alias:return self.json_reply({'error':'Wrong card for that receipt.'},409)
                            if row and row['status']=='claimed':return self.json_reply({'status':'already claimed'})
                            if row:db.execute("UPDATE hosted_bills SET status='void' WHERE sale_key=?",(bill,))
                            return self.json_reply({'status':'void'})
                        if not db.execute("SELECT 1 FROM settings WHERE key='hosted_configured'").fetchone():
                            return self.json_reply({'error':'Publish Rewards settings first.'},409)
                        if row:
                            if row['member']!=alias or row['status']!='issued' or row['expiry']<int(time.time()):
                                return self.json_reply({'error':'Receipt rewards link is no longer issuable.'},409)
                            ticket=row['ticket']
                        else:
                            ticket=secrets.token_hex(16)
                            db.execute("INSERT INTO hosted_bills VALUES(?,?,?,?,'issued')",(bill,alias,ticket,int(time.time())+VISIT_WINDOW))
                    return self.json_reply({'path':'/bill/'+ticket})
                if p in ('/counter/member','/counter/redeem'):
                    alias=values.get('member','')
                    if not isinstance(alias,str) or not HEX64.fullmatch(alias):raise ValueError()
                    if p.endswith('/member'):
                        rewards=[{'cycle':x[0],'cap':st.gift_cap(db,alias,x[0])} for x in db.execute('SELECT cycle FROM rewards WHERE phone=? AND redeemed IS NULL ORDER BY cycle',(alias,))]
                        return self.json_reply({'claimed_visits':st.count(db,alias),'gifts':rewards})
                    cycle=values.get('cycle');amount=values.get('amount')
                    if type(cycle)!=int or cycle<1 or type(amount)!=int or amount<1:raise ValueError()
                    st.redeem(db,alias,cycle,'counter','Gift issued at counter',amount,int(time.time()))
                    return self.json_reply({'redeemed':True})
        except st.Problem as problem:return self.json_reply({'error':str(problem)},409)
        except (ValueError,KeyError,TypeError,OverflowError):
            return self.json_reply({'error':'Invalid Rewards request.'},400)
        return self.json_reply({'error':'Not found.'},404)
    def route(self,post):
        p=self.path0
        if p=='/':
            return self.page('NSN Rewards','<section class="box card"><h1>Your rewards card</h1><p>Scan the QR from a qualifying paid receipt to add a stamp.</p><p><a class="act" href="/login">Sign in to your card</a></p></section>')
        bill=BILL.fullmatch(p)
        try:
            if p=='/login' or bill:
                session=self.session('client')
                row=self.db.execute('SELECT * FROM hosted_bills WHERE ticket=?',(bill[1],)).fetchone() if bill else None
                if bill and (not row or row['status']!='issued' or row['expiry']<self.now):
                    raise st.Problem('This receipt QR is unavailable, expired, or already used.')
                if bill and session and session['actor']==row['member']:
                    if post:
                        self.confirm(session)
                        with st.tx(self.db):
                            if not self.db.execute("UPDATE hosted_bills SET status='claimed' WHERE ticket=? AND status='issued' AND expiry>=?",(bill[1],self.now)).rowcount:
                                raise st.Problem('This receipt QR was already used.')
                            # This journal contains only a synthetic reference and a qualification marker.
                            ref='H-'+bill[1].upper()
                            claim=st.issue(self.db,row['member'],ref,1,'counter',True,self.now,minimum=1)
                            st.claim(self.db,row['member'],claim,self.now)
                            self.db.execute("INSERT INTO hosted_claim_events(sale_key,claimed_at) VALUES(?,?)",(row['sale_key'],self.now))
                        return self.redirect('/card?stamp=1')
                    return self.page('Claim your stamp','<div class="box"><h1>Collect your stamp</h1>'+app.form(p,
                        '<button data-auto-claim>Claim stamp</button>',session['csrf'])+'</div>','client')
                if post:
                    mobile=st.phone(self.f.get('mobile',''))
                    key=identity(self.server.shop_key,'member',mobile)
                    n=self.timeout_auth('hosted-member',key)
                    ip=self.headers.get('CF-Connecting-IP','') if self.server.cloudflare_edge else self.client_address[0]
                    self.timeout_auth('hosted-client',ip or self.client_address[0])
                    if bill and not secrets.compare_digest(row['member'],key):
                        raise st.Problem('Use the mobile number confirmed at checkout.')
                    pin=self.f.get('pin','')
                    record=self.db.execute('SELECT pin FROM customers WHERE phone=?',(key,)).fetchone()
                    with st.tx(self.db):
                        if not record and bill:
                            if not re.fullmatch(r'[0-9]{6}',pin) or pin in {'000000','111111','123456','654321'}:
                                raise st.Problem('Choose a six-digit PIN others cannot guess.')
                            self.db.execute("INSERT INTO customers(phone,name,pin,consent,created,verified) VALUES(?,?,?,?,?,1)",
                                            (key,'Member',st.secret(pin),0,self.now))
                            self.db.execute("INSERT INTO reward_welcome VALUES(?,?)",(key,st.setting_int(self.db,'reward_welcome',2,0,12)))
                            st.pin_card_design(self.db,key,1)
                            hosted_optins.set_choice(self.db,key,self.f.get('wa_rewards')=='yes' and self.f.get('wa_action')=='allow',self.now,'receipt_enrolment')
                        elif not record or not st.verify(pin,record['pin']):
                            raise st.Problem('Mobile number or PIN did not match.')
                        self.db.execute('DELETE FROM attempts WHERE key=?',(n,))
                    return self.sign('client',key,'client',p if bill else '/card')
                fields=app.field('Mobile number confirmed at checkout','mobile','tel',extra='required autocomplete="tel"')+app.field('Six-digit Rewards PIN','pin','password',extra='required inputmode="numeric" pattern="[0-9]{6}"')
                instruction='First visit? Set a PIN here. Returning visitors use the PIN previously set.' if bill else 'First visit? Use the QR on your paid receipt to set your Rewards PIN.'
                buttons='<button type="submit" name="wa_action" value="skip">Continue without WhatsApp</button>' if bill else app.btn('Continue')
                if bill:
                    fields+=('<label><input type="checkbox" name="wa_rewards" value="yes" checked> NSN Rewards reminders on WhatsApp (optional)</label>'
                             '<p class="muted">The suggested tick does not subscribe you. Choose the button below to confirm. Either choice lets you claim stamps. Returning members can change this on their card.</p>')
                    buttons+='<button type="submit" name="wa_action" value="allow">Yes, send me WhatsApp Rewards reminders</button>'
                return self.page('Rewards sign in','<section class="box"><h1>Rewards sign in</h1><p>'+instruction+'</p>'+app.form(p,fields+buttons)+'</section>')
            if p=='/preferences':
                session=self.session('client')
                if not session:return self.redirect('/login')
                self.confirm(session)
                hosted_optins.set_choice(self.db,session['actor'],self.f.get('wa_rewards')=='yes',self.now,'customer_card')
                return self.redirect('/card?preferences=1')
            if p=='/card':
                session=self.session('client')
                if not session:return self.redirect('/login')
                member=session['actor']
                cfg,step,goal,active,plan,cap=st.view_card(self.db,member)
                card=design.render(cfg,'Member',st.welcome(self.db,member),plan.filled(step),plan.slots,active,
                    logo='/card-logo',unified=plan.unified,visits=goal,cap=cap)
                current=hosted_optins.status(self.db,member)['allowed']
                selected=' checked' if current else ''
                prefs='<label><input type="checkbox" name="wa_rewards" value="yes"'+selected+'> I want NSN Rewards reminders on WhatsApp</label>'
                card+='<section class="box"><h2>WhatsApp preferences</h2><p>This is optional and never affects your stamps. Uncheck to stop Rewards reminders.</p>'+app.form('/preferences',prefs+app.btn('Save preference'),session['csrf'])+'</section>'
                msg='WhatsApp preference saved.' if self.query.get('preferences')=='1' else 'Stamp added.' if self.query.get('stamp')=='1' else ''
                return self.page('My card',card,'client',message=msg,card_config=cfg)
            return super().route(post)
        except st.Problem as error:
            return self.page('Check your Rewards card','<div class="box"><p><a href="/card">Open my card</a></p></div>',
                             message=str(error),error=True,status=400)

def server(data,host,key,port=8080,cloudflare_edge=False,mode='test'):
    if mode not in ('test','shop'):raise ValueError('Use test or shop mode for this deployment.')
    if not HEX64.fullmatch(key):raise ValueError(SECRET_ERROR)
    if not re.fullmatch(r'[a-z0-9][a-z0-9.-]{2,95}',host):raise ValueError('Set the public HTTPS hostname without the scheme.')
    s=app.Server(('0.0.0.0',port),Rewards)
    s.data=Path(data);s.data.parent.mkdir(parents=True,exist_ok=True)
    s.hosts={host};s.tls=True;s.lan=False;s.customer_only=True;s.shop_key=key;s.cloudflare_edge=cloudflare_edge;s.mode=mode
    with closing(s.db()) as db:
        st.init(db)
        device_vault.init(db)
        hosted_optins.init(db)
        db.execute("""CREATE TABLE IF NOT EXISTS hosted_bills(sale_key TEXT PRIMARY KEY,member TEXT NOT NULL,
            ticket TEXT NOT NULL UNIQUE,expiry INTEGER NOT NULL,status TEXT NOT NULL)""")
        with st.tx(db):
            db.execute("INSERT OR IGNORE INTO settings VALUES ('claim_feed_id',?)",(secrets.token_hex(16),))
            db.execute("""CREATE TABLE IF NOT EXISTS hosted_claim_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, sale_key TEXT NOT NULL UNIQUE REFERENCES hosted_bills(sale_key), claimed_at INTEGER NOT NULL)""")
            if db.execute("INSERT OR IGNORE INTO settings VALUES ('claim_feed_backfill_v1','1')").rowcount:
                db.execute("""INSERT OR IGNORE INTO hosted_claim_events(sale_key,claimed_at)
                 SELECT b.sale_key,r.claimed FROM hosted_bills b JOIN receipts r ON r.ref='H-'||upper(b.ticket)
                 WHERE b.status='claimed' AND r.status='claimed' AND r.claimed IS NOT NULL ORDER BY r.claimed,b.sale_key""")
    return s

if __name__=='__main__':
    with server(os.getenv('NSN_REWARDS_DB','/data/rewards.sqlite3'),os.environ['NSN_REWARDS_HOST'],
        os.environ['NSN_REWARDS_KEY'],int(os.getenv('PORT','8080')),os.getenv('NSN_CLOUDFLARE_EDGE')=='1',os.getenv('NSN_REWARDS_MODE','test')) as s:
        s.serve_forever()
