"""Cloud-proxy rewards port: loopback only, no desktop/staff/owner routes."""
import ipaddress
import re
import secrets
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import app
from bill_phone import BillingPhone
import store as st

BILL=re.compile(r'/bill/[a-f0-9]{32}')
GET={'/','/card','/card-logo','/login','/style.css','/upload.js','/logo','/entry/qr','/entry/nfc'}
POST={'/login','/logout/client','/preferences'}

def hostname(raw, test):
    raw=raw.strip().lower()
    host=raw.removeprefix('https://').rstrip('/')
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]{1,80})\.[a-z]{2,25}',host) or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',part) for part in host.split('.')):
        raise st.Problem('Enter an HTTPS rewards hostname only (no path or port).')
    if host.endswith('.trycloudflare.com') and not test:
        raise st.Problem('Temporary tunnel links are only for fictional Wi-Fi test data. Use a permanent hostname for Shop mode.')
    return host

class PublicRewards(BillingPhone):
    def run(self,post):
        # Cloudflare provides the originating IP; the only inbound connection here comes from loopback.
        if self.client_address[0]!='127.0.0.1':
            self.reply('Not found.',404,'text/plain');return
        if self.headers.get('Host','').lower()!=self.server.public_host:
            self.reply('Wrong rewards hostname.',400,'text/plain');return
        try:p=urlsplit(self.path).path
        except ValueError:
            self.reply('Not found.',404,'text/plain');return
        if p=='/health/rewards':
            if post:
                self.reply('Not found.',404,'text/plain');return
            self.reply(self.server.challenge,200,'text/plain');return
        if p not in (POST if post else GET) and not BILL.fullmatch(p):
            self.reply('Not found.',404,'text/plain');return
        if post:
            length=self.headers.get('Content-Length','')
            if not re.fullmatch(r'[0-9]{1,4}',length) or not 0<int(length)<=4096 or self.headers.get('Transfer-Encoding'):
                self.reply('Bad request.',400,'text/plain');return
            if self.headers.get('Content-Type','').split(';',1)[0]!='application/x-www-form-urlencoded':
                self.reply('Bad request.',400,'text/plain');return
        try:real_ip=str(ipaddress.ip_address(self.headers.get('CF-Connecting-IP','')))
        except ValueError:real_ip=self.client_address[0]
        self.client_address=(real_ip,self.client_address[1])
        return super().run(post)
    def route(self,post):
        if self.path0=='/' and not post:
            return self.page('Customer rewards','<section class="box card"><h1>Your rewards</h1><p>New to rewards? Ask at the counter, then scan the one-time QR on your eligible paid receipt.</p><p><a class="act" href="/login">Sign in to your card</a></p></section>',
                             message='Demo only. Do not enter real customer information.' if self.server.demo else '')
        return super().route(post)

def listener(db,raw,test,port=8781):
    host=hostname(raw,test)
    s=app.Server(('127.0.0.1',port),PublicRewards)
    s.data=db;s.public_host=host;s.base='https://'+host;s.hosts={host}
    # Transport from the proxy to this process stays on loopback. Browser-facing transport is HTTPS.
    s.tls=True;s.lan=False;s.demo=test;s.customer_only=True
    s.challenge=secrets.token_hex(24);s.public_ready=False
    return s

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def check_live(s):
    """Mark ready only if verified HTTPS reaches this exact running local listener."""
    opener=build_opener(NoRedirect())
    request=Request(s.base+'/health/rewards',headers={'User-Agent':'NSN-Rewards-Setup','Cache-Control':'no-cache'})
    with opener.open(request,timeout=6) as reply:
        proof=reply.read(81).decode('ascii')
    if not secrets.compare_digest(proof,s.challenge):
        raise st.Problem('That HTTPS link doesn’t reach this copy of the rewards app.')
    s.public_ready=True
