import argparse,base64,csv,getpass,html,io,os,re,secrets,socket,sqlite3,ssl,sys,time
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qs,urlsplit,urlencode,quote
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.cookies import SimpleCookie
from contextlib import closing
import store as st
import reward_design as rd
import qrencoder as qr
ROOT=Path(__file__).resolve().parent
def e(s):return html.escape(str(s),quote=True)
def stamp_shape(style):return {'round':'round','square':'square','rounded':'rounded'}.get(style,'rounded')
def field(label,n,typ='text',value='',extra=''):
    return f'<label>{e(label)}<input name="{n}" type="{typ}" value="{e(value)}" {extra}></label>'
def btn(s):return f'<button>{e(s)}</button>'
def form(path,body,csrf=''):
    return f'<form method="post" action="{path}"><input type="hidden" name="csrf" value="{e(csrf)}">{body}</form>'
def opt(name,items,current):
    return f'<select name="{name}">'+''.join(f'<option {"selected" if x==current else ""}>{e(x)}</option>' for x in items)+'</select>'
def digest(s):return sha256(s.encode()).hexdigest()
def date(t):return st.local(t) if t else '—'
def qr_svg(url):
    q=qr.QRCode(None,qr.QRErrorCorrectLevel.M);q.addData(url);q.make()
    n=q.getModuleCount()
    path=''.join(f'M{x+4} {y+4}h1v1h-1z' for y in range(n) for x in range(n) if q.isDark(y,x))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n+8} {n+8}" shape-rendering="crispEdges"><path fill="white" d="M0 0H{n+8}V{n+8}H0z"/><path fill="#000" d="{path}"/></svg>'
def safe_csv(x):
    s=str(x if x is not None else '')
    return "'"+s if s.lstrip().startswith(('=','+','-','@')) or s.startswith(('\r','\n','\t')) else s
CSS="""*{box-sizing:border-box}body{margin:0;background:#f5f3eb;color:#172d25;font:16px/1.46 system-ui,sans-serif}main,nav>div{max-width:1120px;margin:auto;padding:16px}nav{background:#112837;color:white}nav>div{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}nav b{display:flex;align-items:center;gap:10px}nav img{width:43px;height:43px;object-fit:contain;border-radius:100%;background:transparent;padding:0}a{color:#145443}nav a{color:#fff}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,290px),1fr));gap:16px}.box{background:white;border:1px solid #e0dccf;border-radius:16px;padding:19px;margin:12px 0}.muted,small{color:#43594f}h1,h2,h3,p{margin:0 0 12px}h1{font-size:clamp(26px,5vw,40px)}h2{font-size:23px}label{display:block;font-weight:650;margin:11px 0}input:not([type=checkbox]),select{display:block;padding:10px;border:1px solid #b9c1b8;border-radius:8px;width:100%;font:inherit;background:white;color:#172d25}input[type=color]{height:45px}button,.act{display:inline-block;border:0;border-radius:8px;background:#173b2d;color:#fff;font:600 15px system-ui;padding:10px 15px;text-decoration:none;cursor:pointer;margin:5px 0}.note{border-radius:9px;background:#e8f0e8;padding:11px}.err{background:#fff0e9;color:#78250f}.scroll{overflow:auto}table{width:100%;border-collapse:collapse}td,th{text-align:left;border-bottom:1px solid #e4e5df;padding:9px;vertical-align:top}.card{background:var(--surface);border-top:6px solid var(--accent)}.stamp{width:39px;height:39px;display:inline-grid;place-items:center;margin:3px;border:1px solid #4c5a51;border-radius:9px;background:white;color:#172d25}.stamp.round{border-radius:50%}.stamp.square{border-radius:1px}.stamp.filled{background:var(--accent);color:var(--stamp-ink)}.qr{width:min(260px,100%);display:block;border:1px solid #ddd}.top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.top form{margin:0 0 0 auto}.top button{padding:6px 10px;background:white;color:#112837}#logoPreview{max-width:95px}code{overflow-wrap:anywhere}.tiny{font-size:13px}footer{padding:20px 3px}ul{padding-left:20px}"""
UPLOAD="""const claim=document.querySelector('[data-auto-claim]');if(claim){const frm=claim.closest('form');if(frm)frm.requestSubmit()} const f=document.querySelector('#brandFile'); if(f){f.addEventListener('change',()=>{const h=document.querySelector('#logoData');const b=document.querySelector('#saveBrand');const x=f.files[0];h.value='';if(!x)return;if(x.size>1500000||!['image/png','image/jpeg'].includes(x.type)){alert('Choose a PNG/JPEG up to 1.5 MB.');f.value='';return}b.disabled=true;let r=new FileReader;r.onload=()=>{h.value=r.result;b.disabled=false};r.onerror=()=>{b.disabled=false;alert('Could not read logo')};r.readAsDataURL(x)})}"""
class Server(ThreadingHTTPServer):
    daemon_threads=True
    def db(self):
        db=sqlite3.connect(self.data,timeout=12,isolation_level=None);db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON');db.execute('PRAGMA busy_timeout=12000');return db
    def handle_error(self,request,addr):print('A request failed. No private request details logged.',file=sys.stderr)

class Handler(BaseHTTPRequestHandler):
    server_version='NSN-Rewards'
    def setup(self):super().setup();self.connection.settimeout(20)
    def log_message(self,*_):pass
    def reply(self,body=b'',status=200,ctype='text/html; charset=utf-8',extra=()):
        if isinstance(body,str):body=body.encode()
        self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Robots-Tag','noindex, nofollow')
        # Keep origin on same-site form POSTs, but never send a referrer to external sites.
        self.send_header('Referrer-Policy','same-origin')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self'; object-src 'none'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        for k,v in extra:self.send_header(k,v)
        self.end_headers()
        if body:self.wfile.write(body)
    def cookie(self,kind,raw,seconds):
        return f'nsn_{kind}={raw}; Path=/; Max-Age={seconds}; HttpOnly; SameSite=Lax'+('; Secure' if self.server.tls else '')
    def redirect(self,to,*headers):
        self.reply(b'',303,'text/plain',(('Location',to),)+headers)
    def session(self,kind):
        jar=SimpleCookie()
        try:jar.load(self.headers.get('Cookie',''))
        except:return None
        value=jar.get('nsn_'+kind)
        if not value or not re.fullmatch('[a-f0-9]{64}',value.value):return None
        s=self.db.execute('SELECT * FROM sessions WHERE id=? AND expiry>?',(digest(value.value),self.now)).fetchone()
        if not s:return None
        if kind=='staff':
            u=self.db.execute('SELECT active FROM users WHERE name=?',(s['actor'],)).fetchone()
            if not u or not u['active']:return None
        return s
    def sign(self,kind,actor,role,to):
        raw=secrets.token_hex(32);age=86400*14 if kind=='client' else 3600*8
        with st.tx(self.db):
            self.db.execute('DELETE FROM sessions WHERE expiry<=?',(self.now,))
            self.db.execute('INSERT INTO sessions VALUES(?,?,?,?,?)',(digest(raw),actor,role,secrets.token_hex(24),self.now+age))
        self.redirect(to,('Set-Cookie',self.cookie(kind,raw,age)))
    def confirm(self,s):
        if s is None or not secrets.compare_digest(s['csrf'],self.f.get('csrf','')):raise st.Problem('Please sign in and submit the form again.')
    def setting(self):return dict(self.db.execute('SELECT key,value FROM settings').fetchall())
    def page(self,title,content,kind='',message='',error=False,status=200,card_config=None):
        cfg=card_config or self.setting();s=self.session(kind) if kind else None
        brand_logo='/card-logo' if card_config else '/logo'
        logoff=form('/logout/'+kind,btn('Sign out'),s['csrf']) if s else ''
        staff_nav='' if getattr(self.server,'customer_only',False) else '<a href="/staff">Staff</a>'
        nav=f'<a href="/">Home</a> {staff_nav} <a href="/card">My card</a>{logoff}'
        col=cfg['accent']; rgb=[int(col[i:i+2],16) for i in (1,3,5)]; lum=sum(x*y for x,y in zip(rgb,(.213,.715,.072)))
        msg=f'<p role="status" class="note {"err" if error else ""}">{e(message)}</p>' if message else ''
        lan_note='<p class="note err"><b>Shop Wi-Fi test:</b> HTTP is not encrypted. Use fictional data only.</p>' if getattr(self.server,'lan',False) and not self.server.tls else ''
        out=f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)} • {e(cfg['brand'])}</title><link rel="stylesheet" href="/style.css"><script src="/upload.js" defer></script></head><body style="--accent:{col};--surface:{cfg['surface']};--stamp-ink:{'#112837' if lum>150 else '#ffffff'}"><nav><div><b><img src="{brand_logo}" alt="">{e(cfg['brand'])} Rewards</b><div class="top">{nav}</div></div></nav><main>{lan_note}{msg}{content}<footer class="muted tiny">NSN Rewards • Local shop system • WhatsApp sends only when staff chooses to send.</footer></main></body></html>'''
        self.reply(out,status)
    def timeout_auth(self,which,key):
        k=digest(which+'|'+key.lower())
        with st.tx(self.db):
            a=self.db.execute('SELECT * FROM attempts WHERE key=?',(k,)).fetchone()
            if a and self.now-a['start']<900 and a['count']>=8:raise st.Problem('Too many attempts. Wait 15 minutes and try again.')
            if not a or self.now-a['start']>=900:self.db.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,1)',(k,self.now))
            else:self.db.execute('UPDATE attempts SET count=count+1 WHERE key=?',(k,))
        return k
    def do_GET(self):self.run(False)
    def do_POST(self):self.run(True)
    def run(self,post):
        self.now=int(time.time()); hp=self.headers.get('Host','').lower()
        if hp not in self.server.hosts:
            self.reply('Use the local URL printed by the server.',400,'text/plain');return
        self.path0=urlsplit(self.path).path
        self.query={k:v[-1] for k,v in parse_qs(urlsplit(self.path).query).items()}
        self.f={}
        if post:
            expected=('https' if self.server.tls else 'http')+'://'+hp
            if self.headers.get('Origin')!=expected:
                self.reply('Invalid form origin. Open the app link directly and retry.',403,'text/plain');return
            try:n=int(self.headers.get('Content-Length','0'));assert 0<n<=4500000
            except (ValueError,AssertionError):self.reply('Bad form size',400,'text/plain');return
            try:self.f={k:v[-1] for k,v in parse_qs(self.rfile.read(n).decode(),max_num_fields=25,keep_blank_values=True).items()}
            except (ValueError,UnicodeDecodeError):self.reply('Bad form',400,'text/plain');return
        with closing(self.server.db()) as self.db:
            try:
                self.route(post)
            except st.Problem as ex:
                target=self.path0 if not post or self.path0 in ('/join','/login','/staff/login') or self.path0.startswith('/claim/') else '/staff'
                self.page('Check this',f'<div class="box"><h1>Could not complete that step</h1><a class="act" href="{e(target)}">Try again</a></div>',message=str(ex),error=True,status=400)
            except sqlite3.IntegrityError:
                self.page('Already exists','<h1>This record already exists.</h1><a href="/staff">Back to staff</a>',status=409)
    def route(self,post):
        p=self.path0; f=self.f
        if p in ('/style.css','/upload.js') and not post:
            self.reply(CSS+rd.CSS if p.endswith('css') else UPLOAD,ctype='text/css' if p.endswith('css') else 'application/javascript');return
        if p=='/logo' and not post:
            v=self.setting()['logo']
            if v:
                data=base64.b64decode(v.split(',',1)[1]);self.reply(data,ctype='image/png' if v.startswith('data:image/png') else 'image/jpeg')
            else:self.reply((ROOT/'fox.png').read_bytes(),ctype='image/png')
            return
        if p in ('/entry/nfc','/entry/qr') and not post:
            s=self.session('client')
            if s:
                last=self.db.execute("SELECT MAX(ts) FROM log WHERE phone=? AND action=?",(s['actor'],'opened '+p.split('/')[-1])).fetchone()[0]
                if not last or self.now-last>30:st.audit(self.db,self.now,'customer','opened '+p.split('/')[-1],s['actor'])
                self.redirect('/card')
            else:self.redirect('/')
            return
        if p=='/' and not post:
            if getattr(self.server,'customer_only',False):
                self.page('Rewards','<section class="box card"><h1>Your rewards</h1><p>Join once, then collect stamps on qualifying paid bills.</p><a class="act" href="/join">Join now</a> <a href="/login">Sign in</a></section>');return
            self.page('Rewards','<div class="grid"><section class="box card"><h1>Your rewards</h1><p>Join once, then collect stamps on qualifying paid bills.</p><a class="act" href="/join">Join now</a> <a href="/login">Sign in</a></section><section class="box"><h2>Shop staff</h2><p>Verify customers, create a paid-bill QR, and manage gifts.</p><a class="act" href="/staff">Staff sign-in</a></section></div>');return
        if p in ('/join','/login','/staff/login'):
            staff=p=='/staff/login'
            raw_next=(f if post else self.query).get('next','')
            next_url=raw_next if re.fullmatch(r'/claim/[a-f0-9]{32}',raw_next) else '/card'
            if staff:next_url='/staff'
            if post:
                if p=='/join':
                    self.timeout_auth('join',self.client_address[0])
                    ph=st.join(self.db,f.get('name',''),f.get('mobile',''),f.get('pin',''),f.get('consent')=='yes',self.now)
                    self.sign('client',ph,'client',next_url);return
                ident=f.get('user','').strip().lower() if staff else st.phone(f.get('mobile',''))
                k=self.timeout_auth('staff' if staff else 'customer',ident)
                k2=self.timeout_auth('staff-ip' if staff else 'customer-ip',self.client_address[0])
                u=self.db.execute('SELECT * FROM '+('users WHERE name=? AND active=1' if staff else 'customers WHERE phone=?'),(ident,)).fetchone()
                v=f.get('password','') if staff else f.get('pin','')
                if not u or not st.verify(v,u['hash' if staff else 'pin']):raise st.Problem('Sign-in details did not match.')
                self.db.execute('DELETE FROM attempts WHERE key IN (?,?)',(k,k2))
                self.sign('staff' if staff else 'client',ident,u['role'] if staff else 'client',next_url);return
            bits=f'<input type="hidden" name="next" value="{e(next_url)}">'
            if p=='/join':bits+=field('Your name','name',extra='required maxlength="60"')
            if staff:bits+=field('Staff username','user',extra='required autocomplete="username"')+field('Password','password','password',extra='required autocomplete="current-password"')
            else:bits+=field('WhatsApp mobile number','mobile','tel',extra='required autocomplete="tel"')+field('Choose a six-digit PIN' if p=='/join' else 'Six-digit PIN','pin','password',extra='inputmode="numeric" pattern="[0-9]{6}" maxlength="6" required')
            if p=='/join':bits+='<label><input type="checkbox" name="consent" value="yes"> I want reward reminders on WhatsApp (optional).</label><p class="muted">We save your name, number and stamp history at this shop. Staff verifies your number in person before your first purchase stamp.</p>'
            title='Join rewards' if p=='/join' else 'Staff sign-in' if staff else 'Customer sign-in'
            x=('/login' if p=='/join' else '/join')+'?'+urlencode({'next':next_url})
            self.page(title,'<section class="box"><h1>'+title+'</h1>'+form(p,bits+btn('Join now' if p=='/join' else 'Sign in'))+(f'<p><a href="{e(x)}">{"Already joined? Sign in" if p=="/join" else "New here? Join"}</a></p>' if not staff else '')+'</section>');return
        if p.startswith('/logout/') and post:
            k=p.split('/')[-1]
            if k not in ('client','staff'):return self.reply('Not found',404,'text/plain')
            s=self.session(k);self.confirm(s);self.db.execute('DELETE FROM sessions WHERE id=?',(s['id'],));self.redirect('/',('Set-Cookie',self.cookie(k,'',0)));return
        if p in ('/card','/card-logo','/preferences') or re.fullmatch(r'/claim/[a-f0-9]{32}',p):
            s=self.session('client')
            if not s:
                self.redirect('/login?'+urlencode({'next':p if p.startswith('/claim/') else '/card'}));return
            ph=s['actor']
            user=self.db.execute('SELECT * FROM customers WHERE phone=?',(ph,)).fetchone()
            if p=='/preferences' and post:
                self.confirm(s);self.db.execute('UPDATE customers SET consent=? WHERE phone=?',(int(f.get('consent')=='yes'),ph));self.redirect('/card');return
            if p.startswith('/claim/'):
                code=p.split('/')[-1]
                if post:
                    self.confirm(s);st.claim(self.db,ph,code,self.now);self.redirect('/card?stamp=1');return
                bill=self.db.execute('SELECT ref,amount,status FROM receipts WHERE token=? AND phone=?',(code,ph)).fetchone()
                if not bill or bill['status']!='issued':raise st.Problem('That paid-bill QR is not available for this card.')
                self.page('Claim purchase stamp',f'<div class="box"><h1>Claim 1 stamp</h1><p>Paid bill {e(bill["ref"])} • ₹{bill["amount"]/100:,.2f}</p>'+form(p,'<button data-auto-claim>Claim my stamp</button>',s['csrf'])+'</div>','client');return
            cfg,step,goal,active,plan,cap=st.view_card(self.db,ph)
            if p=='/card-logo':
                if post:return self.reply('Not found',404,'text/plain')
                logo=cfg['logo']
                if logo:
                    return self.reply(base64.b64decode(logo.split(',',1)[1]),ctype='image/png' if logo.startswith('data:image/png') else 'image/jpeg')
                return self.reply((ROOT/'fox.png').read_bytes(),ctype='image/png')
            used=self.db.execute("SELECT MAX(claimed) FROM receipts WHERE phone=? AND status='claimed'",(ph,)).fetchone()[0]
            recent=self.db.execute("SELECT ref,claimed FROM receipts WHERE phone=? AND status='claimed' ORDER BY claimed DESC LIMIT 12",(ph,)).fetchall()
            hist=''.join(f'<li>{e(z["ref"])} · {e(date(z["claimed"]))}</li>' for z in recent)
            card=rd.render(cfg,user['name'],st.welcome(self.db,ph),plan.filled(step),plan.slots,active,date(used+st.DAY) if used and used+st.DAY>self.now else '',logo='/card-logo',unified=plan.unified,visits=goal,cap=cap)
            txt=lambda k:rd.label(cfg,k,name=user['name'],goal=goal,gifts=active)
            pref='<label><input type="checkbox" name="consent" value="yes" '+('checked' if user['consent'] else '')+'>'+txt('card_reminders')+'</label>'
            history=f'<div class="box"><h2>{txt("card_history")}</h2><ul>{hist or "<li>"+txt("card_empty")+"</li>"}</ul>'+form('/preferences',pref+'<button>'+txt('card_save')+'</button>',s['csrf'])+'</div>'
            self.page('My stamp card',card+history,'client',message=html.unescape(txt('card_success')) if self.query.get('stamp')=='1' else '',card_config=cfg);return
        if p.startswith('/staff'):
            s=self.session('staff')
            if not s:self.redirect('/staff/login');return
            if post:self.confirm(s)
            self.staff(p,s,post);return
        self.reply('Not found',404,'text/plain')
    def staff(self,p,s,post):
        db=self.db; who=s['actor']; cs=s['csrf']; f=self.f; owner=s['role']=='owner'
        if p.startswith('/staff/owner') and not owner:
            self.reply('Owner access is required.',403,'text/plain');return
        if p=='/staff' and not post:
            q=self.query.get('q','')[:60]
            rows=db.execute("""SELECT c.*,(SELECT COUNT(*) FROM receipts r WHERE r.phone=c.phone AND r.status='claimed') n,
            (SELECT MAX(claimed) FROM receipts r WHERE r.phone=c.phone AND r.status='claimed') last
            FROM customers c WHERE c.name LIKE ? OR c.phone LIKE ? ORDER BY c.created DESC LIMIT 100""",('%'+q+'%','%'+q+'%')).fetchall()
            table=''.join(f'<tr><td><a href="/staff/customer/{r["phone"]}">{e(r["name"])}</a></td><td>{r["phone"]}</td><td>{r["n"]}</td><td>{e(date(r["last"]))}</td></tr>' for r in rows)
            issue=form('/staff/issue',field('Customer WhatsApp number','mobile','tel',extra='required')+field('Paid bill reference','ref',extra='required maxlength="40"')+field('Paid amount in rupees','amount','text',extra='inputmode="decimal" required')+'<label><input type="checkbox" name="paid" value="yes" required> Payment received and invoice checked</label>'+btn('Create one-time QR'),cs)
            stafflinks='<a href="/staff/owner/brand">Brand settings</a> · <a href="/staff/owner/team">Staff accounts</a> · <a href="/staff/owner/export">Export purchase stamps CSV</a>' if owner else ''
            u=e(self.server.base+'/entry/nfc')
            v=e(self.server.base+'/entry/qr')
            tools=f'<div class="box"><h2>Counter QR and NFC</h2><img class="qr" src="/staff/joinqr" alt="Shop join QR"><p><a href="/staff/joinqr" download="NSN-Rewards-Join.svg">Download printable join QR</a></p><p>NFC link: <code>{u}</code></p><p>Join QR link: <code>{v}</code></p><p class="muted">These open the card; they do not issue a purchase stamp.</p></div>'
            self.page('Staff desk',f'<h1>Staff desk</h1><p>Signed in as {e(who)}. <a href="/staff/whatsapp">WhatsApp setup &amp; queue</a> · {stafflinks}</p><div class="grid"><div class="box"><h2>Issue purchase stamp</h2><p>₹2,000 minimum. Staff must check the actual bill.</p>{issue}</div>{tools}</div><section class="box"><h2>Customers</h2><form method="get" action="/staff">{field("Search name or number","q",value=q)}{btn("Search")}</form><div class="scroll"><table><tr><th>Name</th><th>WhatsApp number</th><th>Purchase stamps</th><th>Last stamp</th></tr>{table or "<tr><td colspan=4>No customers yet.</td></tr>"}</table></div></section>','staff');return
        if p=='/staff/joinqr' and not post:
            self.reply(qr_svg(self.server.base+'/entry/qr'),ctype='image/svg+xml');return
        if p=='/staff/issue' and post:
            code=st.issue(db,st.phone(f.get('mobile','')),f.get('ref',''),st.price(f.get('amount','')),who,f.get('paid')=='yes',self.now)
            self.redirect('/staff/ticket/'+code);return
        m=re.fullmatch(r'/staff/(ticket|qr)/([a-f0-9]{32})',p)
        if m and not post:
            cmd,code=m.groups()
            b=db.execute('SELECT * FROM receipts WHERE token=?',(code,)).fetchone()
            if not b:raise st.Problem('QR not found.')
            url=self.server.base+'/claim/'+code
            if cmd=='qr':self.reply(qr_svg(url),ctype='image/svg+xml');return
            action=form('/staff/void','<input type="hidden" name="ref" value="'+e(b['ref'])+'">'+btn('Void unclaimed QR'),cs) if b['status']=='issued' else ''
            self.page('Paid-bill QR',f'<div class="box"><h1>One-time bill QR</h1><p><b>{e(b["ref"])}</b> · ₹{b["amount"]/100:,.2f} · {e(b["status"])}</p><img class="qr" src="/staff/qr/{code}" alt="Customer claim QR"><p>For the registered customer only; expires {e(date(b["expiry"]))}.</p><p class="tiny"><a href="{e(url)}">Open claim link</a> (for testing or accessibility)</p><a href="{e(p)}">Refresh status</a>{action}</div>','staff');return
        if p=='/staff/void' and post:
            st.void(db,f.get('ref',''),who,self.now);self.redirect('/staff');return
        m=re.fullmatch(r'/staff/customer/([6-9][0-9]{9})',p)
        if m and not post:
            ph=m[1];u=db.execute('SELECT * FROM customers WHERE phone=?',(ph,)).fetchone()
            if not u:raise st.Problem('Customer not found.')
            log=db.execute('SELECT * FROM log WHERE phone=? ORDER BY id DESC LIMIT 100',(ph,)).fetchall()
            hist=''.join(f'<tr><td>{e(date(r["ts"]))}</td><td>{e(r["action"])}</td><td>{e(r["actor"])}</td><td>{e(r["detail"])}</td></tr>' for r in log)
            gift=db.execute('SELECT * FROM rewards WHERE phone=? ORDER BY cycle DESC',(ph,)).fetchall()
            tag=f'<input type="hidden" name="mobile" value="{ph}">'
            rewards=''
            for z in gift:
                limit=f'{st.gift_cap(db,ph,z["cycle"])/100:,.2f}'
                line=f'<p>Reward #{z["cycle"]}: '+(f'redeemed {e(date(z["redeemed"]))}.' if z['redeemed'] else f'one garment worth up to ₹{limit}.')+'</p>'
                if not z['redeemed']:line+=form('/staff/redeem',tag+f'<input type="hidden" name="cycle" value="{z["cycle"]}">'+field('Garment name or till reference','item',extra='required maxlength="100"')+field(f'Garment retail value (₹, up to {limit})','value',extra='required inputmode="decimal"')+btn('Confirm gift handed over'),cs)
                rewards+=line
            v='' if u['verified'] else form('/staff/verify',tag+'<label><input type="checkbox" name="checked" value="yes" required> I checked the number with this customer in person</label>'+btn('Verify customer'),cs)
            pins=form('/staff/owner/reset-pin',tag+field('New six-digit customer PIN','pin','password',extra='required pattern="[0-9]{6}" maxlength="6"')+btn('Reset PIN and sign out old sessions'),cs) if owner else ''
            self.page('Customer record',f'<section class="box"><h1>{e(u["name"])}</h1><p>+91 {ph} · {"Verified in person" if u["verified"] else "Not verified"} · WhatsApp {"opted in" if u["consent"] else "not enabled"}</p><p>Welcome {st.welcome(db,ph)}/{st.welcome(db,ph)} (separate) · {st.count(db,ph)} lifetime purchase stamps</p>{v}{pins}</section><section class="box"><h2>Rewards</h2>{rewards or "<p>No reward unlocked yet.</p>"}</section><section class="box scroll"><h2>Activity history</h2><table><tr><th>Date & time</th><th>Action</th><th>By</th><th>Details</th></tr>{hist}</table></section>','staff');return
        if p=='/staff/verify' and post:
            if f.get('checked')!='yes':raise st.Problem('Verify the number in person first.')
            ph=st.phone(f.get('mobile',''));st.verified(db,ph,who,self.now);self.redirect('/staff/customer/'+ph);return
        if p=='/staff/redeem' and post:
            ph=st.phone(f.get('mobile','')); cy=f.get('cycle','')
            if not cy.isdigit() or len(cy)>9:raise st.Problem('Choose a valid reward.')
            st.redeem(db,ph,int(cy),who,f.get('item',''),st.price(f.get('value','')),self.now);self.redirect('/staff/customer/'+ph);return
        if p=='/staff/owner/reset-pin' and post:
            ph=st.phone(f.get('mobile',''));pin=f.get('pin','')
            if not re.fullmatch(r'[0-9]{6}',pin) or pin in {'000000','111111','123456','654321'}:raise st.Problem('Choose a less predictable six-digit PIN.')
            with st.tx(db):
                if not db.execute('UPDATE customers SET pin=? WHERE phone=?',(st.secret(pin),ph)).rowcount:raise st.Problem('Customer not found.')
                db.execute("DELETE FROM sessions WHERE actor=? AND role='client'",(ph,))
                st.audit(db,self.now,who,'PIN reset',ph)
            self.redirect('/staff/customer/'+ph);return
        if p=='/staff/whatsapp' and not post:
            rows=db.execute('''SELECT f.*, c.name FROM followups f JOIN customers c ON f.phone=c.phone WHERE f.sent IS NULL AND c.consent=1 ORDER BY f.created DESC LIMIT 100''').fetchall()
            cfg=self.setting()
            r=''
            for z in rows:
                goal=st.followup_goal(db,z)
                if goal is None:continue
                if z['step']==goal:
                    reward=db.execute('SELECT redeemed FROM rewards WHERE phone=? AND cycle=?',(z['phone'],z['cycle'])).fetchone()
                    if not reward or reward['redeemed']:continue
                    message=f'Hi {z["name"]}, your {cfg["brand"]} gift is ready: one garment worth up to ₹{st.gift_cap(db,z["phone"],z["cycle"])/100:,.2f}. Show your rewards card in store.'
                else:
                    message=f'Hi {z["name"]}, you have {z["step"]}/{goal} purchase stamps at {cfg["brand"]}. Only {goal-z["step"]} more qualifying purchases to your gift!'
                url='https://wa.me/91'+z['phone']+'?text='+quote(message,safe='')
                r+=f'<tr><td>{e(z["name"])}</td><td>{z["step"]}/{goal}</td><td><a target="_blank" rel="noopener noreferrer" href="{e(url)}">Open draft in WhatsApp</a></td><td>'+form('/staff/mark-sent',f'<input type="hidden" name="id" value="{z["id"]}">'+btn('Mark sent'),cs)+'</td></tr>'
            self.page('WhatsApp setup',f'<section class="box"><h1>WhatsApp follow-ups</h1><p>Nothing sends automatically. On a laptop, open WhatsApp Web and link your WhatsApp Business account using the official Linked devices screen. On your phone, use the installed WhatsApp Business app.</p><p><a class="act" href="https://web.whatsapp.com/" target="_blank" rel="noopener noreferrer">Open official WhatsApp Web</a></p><p>Only opted-in customers enter the queue. Review the draft and press Send yourself. This page does not request or store WhatsApp credentials.</p></section><section class="box scroll"><h2>Ready to follow up</h2><table><tr><th>Customer</th><th>Milestone</th><th>Draft</th><th>After sending</th></tr>{r or "<tr><td colspan=4>No current drafts.</td></tr>"}</table></section>','staff');return
        if p=='/staff/mark-sent' and post:
            id=f.get('id','')
            if not id.isdigit() or len(id)>12:raise st.Problem('Invalid reminder.')
            db.execute('UPDATE followups SET sent=? WHERE id=? AND sent IS NULL AND phone IN (SELECT phone FROM customers WHERE consent=1)',(self.now,int(id)))
            self.redirect('/staff/whatsapp');return
        if p=='/staff/owner/brand':
            if post:
                brand=f.get('brand','').strip();tag=f.get('tagline','').strip();accent=f.get('accent','');surface=f.get('surface','');style=f.get('style','');mark=f.get('mark','')
                if not (2<=len(brand)<=50 and len(tag)<=100 and style in ('rounded','round','square') and mark in ('✓','★','◆','♥') and all(re.fullmatch('#[0-9a-fA-F]{6}',i) for i in (accent,surface))):
                    raise st.Problem('Check the brand name, stamp style, and colour values.')
                logo=f.get('logo','')
                if logo:
                    if not re.fullmatch(r'data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+',logo):raise st.Problem('Please choose a PNG or JPEG logo.')
                    try:data=base64.b64decode(logo.split(',',1)[1],validate=True)
                    except ValueError:raise st.Problem('Invalid logo selected.')
                    if len(data)>1500000 or not (data.startswith(b'\x89PNG\r\n\x1a\n') if logo.startswith('data:image/png') else data.startswith(b'\xff\xd8\xff')):
                        raise st.Problem('Invalid or oversized logo. Use a PNG or JPEG under 1.5 MB.')
                v=dict(brand=brand,tagline=tag,accent=accent,surface=surface,style=style,mark=mark)
                if logo or f.get('reset')=='yes':v['logo']=logo
                with st.tx(db):
                    db.executemany('UPDATE settings SET value=? WHERE key=?',[(y,x) for x,y in v.items()]);st.audit(db,self.now,who,'updated brand')
                self.redirect('/staff/owner/brand?saved=1');return
            cfg=self.setting()
            body=field('Brand name','brand',value=cfg['brand'],extra='required maxlength="50"')+field('Card tagline','tagline',value=cfg['tagline'],extra='maxlength="100"')+field('Stamp colour','accent','color',cfg['accent'])+field('Card background','surface','color',cfg['surface'])+'<label>Stamp shape'+opt('style',('rounded','round','square'),cfg['style'])+'</label><label>Stamp symbol'+opt('mark',('✓','★','◆','♥'),cfg['mark'])+'</label><label>Upload a logo you choose (PNG/JPEG)<input id="brandFile" type="file" accept="image/png,image/jpeg"></label><input id="logoData" name="logo" type="hidden"><label><input type="checkbox" name="reset" value="yes"> Use the built-in fox logo</label><button id="saveBrand">Save brand</button>'
            self.page('Brand settings','<section class="box"><h1>Brand & card design</h1><img id="logoPreview" src="/logo" alt="Current logo">'+form(p,body,cs)+'</section>','staff',message='Brand saved.' if self.query.get('saved') else '');return
        if p=='/staff/owner/team':
            if post:
                name=f.get('user','').strip().lower();pwd=f.get('password','')
                if not re.fullmatch('[a-z0-9][a-z0-9._-]{2,29}',name) or name=='owner' or not 12<=len(pwd)<=128:raise st.Problem('Use a unique staff username and a password of at least 12 characters.')
                db.execute("INSERT INTO users(name,hash,role) VALUES(?,?,'staff')",(name,st.secret(pwd)));self.redirect(p);return
            rr=db.execute("SELECT name,active FROM users WHERE role='staff' ORDER BY name").fetchall()
            lis=''.join('<li>'+e(x['name'])+' · '+('active' if x['active'] else 'disabled')+(form('/staff/owner/disable','<input type="hidden" name="user" value="'+e(x['name'])+'">'+btn('Disable'),cs) if x['active'] else '')+'</li>' for x in rr)
            self.page('Staff accounts','<section class="box"><h1>Manage staff</h1>'+form(p,field('New staff username','user',extra='required')+field('Staff password','password','password',extra='minlength="12" required')+btn('Create staff account'),cs)+'<ul>'+lis+'</ul></section>','staff');return
        if p=='/staff/owner/disable' and post:
            u=f.get('user','').strip().lower()
            with st.tx(db):
                db.execute("UPDATE users SET active=0 WHERE name=? AND role='staff'",(u,))
                if u!='owner':db.execute("DELETE FROM sessions WHERE actor=? AND role='staff'",(u,))
            self.redirect('/staff/owner/team');return
        if p=='/staff/owner/export' and not post:
            out=io.StringIO(newline='');w=csv.writer(out);w.writerow(['Bill ref','Customer name','Mobile','Paid INR','Claimed IST','Issuing staff'])
            for r in db.execute("SELECT r.*,c.name AS customer FROM receipts r JOIN customers c ON c.phone=r.phone WHERE r.status='claimed' ORDER BY claimed"):
                w.writerow([safe_csv(r['ref']),safe_csv(r['customer']),r['phone'],f'{r["amount"]/100:.2f}',date(r['claimed']),safe_csv(r['staff'])])
            self.reply(out.getvalue().encode('utf-8-sig'),ctype='text/csv',extra=(('Content-Disposition','attachment; filename="NSN-purchase-stamps.csv"'),));return
        self.reply('Not found',404,'text/plain')

def ip_guess():
    # A UDP connect selects an interface; it sends no data and is not needed for stamping.
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            s.connect(('192.0.2.1',9));return s.getsockname()[0]
    except OSError:return None

def main():
    a=argparse.ArgumentParser(description='NSN Rewards local shop application')
    a.add_argument('--port',type=int,default=8772);a.add_argument('--lan',action='store_true');a.add_argument('--lan-ip')
    a.add_argument('--db',default=str(ROOT/'data'/'rewards.sqlite3'));a.add_argument('--cert');a.add_argument('--key')
    a.add_argument('--host-name',help='Optional trusted HTTPS hostname, already mapped by your shop router.')
    a.add_argument('--reset-owner-password',action='store_true')
    cfg=a.parse_args()
    if bool(cfg.cert)!=bool(cfg.key):a.error('Provide both --cert and --key.')
    if cfg.host_name and not re.fullmatch(r'[a-zA-Z0-9.-]{1,100}',cfg.host_name):a.error('Enter a hostname without scheme or port.')
    ip=cfg.lan_ip or (ip_guess() if cfg.lan else None)
    if cfg.lan:
        import ipaddress
        try:
            if not ip or not ipaddress.IPv4Address(ip).is_private or ip.startswith('127.'):raise ValueError()
        except ValueError:a.error('Give your laptop’s private shop Wi-Fi address using --lan-ip.')
    Path(cfg.db).resolve().parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(cfg.db)) as db:
        st.init(db)
        if cfg.reset_owner_password or not db.execute("SELECT 1 FROM users WHERE name='owner'").fetchone():
            pw=getpass.getpass('Create owner password (12+ characters): ')
            if len(pw)<12 or len(pw)>128 or pw!=getpass.getpass('Confirm password: '):sys.exit('Passwords did not match or were outside 12–128 characters.')
            db.execute("INSERT OR REPLACE INTO users(name,hash,role) VALUES('owner',?,'owner')",(st.secret(pw),))
            db.execute("DELETE FROM sessions WHERE role='owner' AND actor='owner'")
            db.commit()
            if cfg.reset_owner_password:return
    server=Server((ip if cfg.lan else '127.0.0.1',cfg.port),Handler);server.tls=bool(cfg.cert);server.data=cfg.db;server.lan=cfg.lan
    listen=cfg.host_name or (ip if cfg.lan else '127.0.0.1')
    server.base=('https' if server.tls else 'http')+f'://{listen}:{cfg.port}'
    hostset={listen.lower()}|({ip} if cfg.lan else {'127.0.0.1','localhost'});server.hosts={f'{h}:{cfg.port}' for h in hostset}
    if server.tls:
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cfg.cert,cfg.key);server.socket=ctx.wrap_socket(server.socket,server_side=True)
    print(f'Open {server.base}\nStaff username: owner\nKeep this window open. Ctrl+C stops the app.',flush=True)
    if cfg.lan and not server.tls:print('HTTP shop Wi-Fi mode: use test data only until you set up trusted HTTPS.',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=='__main__':main()
