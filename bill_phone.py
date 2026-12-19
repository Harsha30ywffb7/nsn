"""Private-network customer checkout. No staff admin pages exposed to phones."""
import re
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
import app
from desktop_base import CustomerHandler
import store as st
import counter
import pos

def eligible(db,row):
    sale=pos.get_sale(db,row['ref'])
    return sale and sale['status']=='paid' and sale['net']>=row['minimum_paise']

class BillingPhone(CustomerHandler):
    def route(self,post):
        p=self.path0
        if p=="/owner-daily":return self.owner_daily(post)
        m=re.fullmatch(r'/bill/([a-f0-9]{32})',p)
        if not m:
            return super().route(post)
        code=m[1]
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='hosted_receipt_attempts'").fetchone() and self.db.execute(
           "SELECT 1 FROM hosted_receipt_attempts h JOIN counter_bills b ON b.ref=h.ref WHERE b.token=?",(code,)).fetchone():
            return self.page("Use the online QR","<p>This bill is registered with online Rewards. Use the QR printed for that service.</p>",status=409)
        try:
            if post and self.f.get('action')=='claim':
                member=self.session('client')
                self.confirm(member)
                with pos.transaction(self.db):
                    row=counter._ticket(self.db,code,self.now)
                    if not eligible(self.db,row):
                        raise st.Problem("This bill is not eligible for a stamp.")
                    counter.claim_for_signed_in_member(self.db,code,member['actor'],self.now)
                return self.redirect('/card?stamp=1')
            row=counter._ticket(self.db,code,self.now)
            if not eligible(self.db,row):raise st.Problem("This bill is not eligible for a stamp.")
            member=self.session('client')
            if post:
                mobile=st.phone(self.f.get('mobile',''))
                k=self.timeout_auth('bill-' + self.f.get('action','')[:10],self.client_address[0])
                k2=self.timeout_auth('bill-member',mobile)
                if mobile!=row['phone']:raise st.Problem("Enter the mobile number you gave at the counter.")
                if self.f.get('action')=='join':
                    with pos.transaction(self.db):
                        check=counter._ticket(self.db,code,self.now)
                        if not eligible(self.db,check):raise st.Problem("This bill is no longer eligible.")
                        mobile=counter.join_from_bill(self.db,code,self.f.get('name',''),mobile,self.f.get('pin',''),self.f.get('consent')=='yes',self.now)
                        # Staff expressly confirmed the bill and member phone at checkout.
                        st.verified(self.db,mobile,check['staff'],self.now)
                elif self.f.get('action')=='login':
                    u=self.db.execute("SELECT pin FROM customers WHERE phone=?",(mobile,)).fetchone()
                    if not u or not st.verify(self.f.get('pin',''),u['pin']):raise st.Problem("Mobile number or PIN did not match.")
                else:raise st.Problem("Choose Join or Sign in.")
                self.db.execute("DELETE FROM attempts WHERE key IN (?,?)",(k,k2))
                return self.sign('client',mobile,'client',p)
            line=f'<p>Paid bill {app.e(row["ref"])} · ₹{row["amount_paise"]/100:,.2f}</p>'
            if member and member['actor']==row['phone']:
                return self.page('Claim purchase stamp','<section class="box"><h1>Claim one stamp</h1>'+line+
                    app.form(p,'<input type="hidden" name="action" value="claim"><button data-auto-claim>Claim my stamp</button>',member['csrf'])+'</section>','client')
            is_login=self.query.get('mode')=='login'
            heading='Sign in and claim' if is_login else 'Join rewards'
            body='<input type="hidden" name="action" value="'+('login' if is_login else 'join')+'">'
            if not is_login:body+=app.field('Your name','name',extra='required maxlength="60" autocomplete="name"')
            body+=app.field('Mobile number on your bill','mobile','tel',extra='required autocomplete="tel"')
            body+=app.field('Six-digit PIN','pin','password',extra='required inputmode="numeric" pattern="[0-9]{6}" maxlength="6"')
            if not is_login:body+='<label><input type="checkbox" name="consent" value="yes"> Send me optional WhatsApp reward reminders</label>'
            other=p+('' if is_login else '?mode=login')
            return self.page(heading,'<section class="box"><h1>'+heading+'</h1>'+line+
                   app.form(p,body+app.btn(heading))+f'<p><a href="{other}">'+('New here? Join' if is_login else 'Already joined? Sign in')+'</a></p></section>')
        except (st.Problem, pos.Problem) as e:
            self.page("Check the bill",f'<div class="box"><h1>{app.e(str(e))}</h1><p><a href="{p}">Try again</a> · <a href="{p}?mode=login">Sign in</a> · <a href="/card">My card</a></p></div>',status=400)

    def owner_daily(self,post):
        # Keep live owner credentials off plaintext shop Wi-Fi.
        if not self.server.tls:
            return self.reply("Owner mobile reports require trusted shop HTTPS.",403,'text/plain')
        p="/owner-daily"
        if post:
            uid=self.timeout_auth("owner-daily",self.client_address[0])
            if self.f.get('action')=='logout':
                s=self.session('owner_mobile')
                self.confirm(s)
                self.db.execute("DELETE FROM sessions WHERE id=?",(s['id'],))
                return self.redirect(p,('Set-Cookie',self.cookie('owner_mobile','',0)))
            u=self.db.execute("SELECT hash FROM users WHERE role='owner' AND name='owner' AND active=1").fetchone()
            if not u or not st.verify(self.f.get('password',''),u[0]):
                return self.page("Owner only","<p>Owner password did not match. <a href='/owner-daily'>Try again</a></p>",status=403)
            self.db.execute("DELETE FROM attempts WHERE key=?",(uid,))
            return self.sign('owner_mobile','owner','owner-mobile',p)
        s=self.session('owner_mobile')
        if not s or s['role']!='owner-mobile':
            return self.page("Owner daily report","<section class='box'><h1>Owner only</h1>"+
                   app.form(p,app.field("Owner password","password","password",extra='required')+app.btn("Sign in"))+"</section>")
        tz=timezone(timedelta(hours=5,minutes=30))
        today=datetime.now(tz).strftime("%Y-%m-%d")
        day=self.query.get('date',today)
        try:d=datetime.strptime(day,"%Y-%m-%d").replace(tzinfo=tz)
        except ValueError:return self.reply("Date must be YYYY-MM-DD.",400,'text/plain')
        if d.year<2000:return self.reply("Date out of range.",400,'text/plain')
        totals=pos.day_summary(self.db,int(d.timestamp()),int((d+timedelta(days=1)).timestamp()))
        payments="".join(f"<li>{app.e(k.upper())} · ₹{z/100:,.2f}</li>" for k,z in totals['payments'].items())
        rows=f"<p>Bills: {totals['sales_count']}</p><p>Net sales: ₹{totals['net_sales']/100:,.2f}</p><p>Collected less refunds: ₹{totals['collected_net']/100:,.2f}</p>"
        date=f'<form method="get" action="{p}">{app.field("Business date","date","date",day)}<button>Show day</button></form>'
        logoff=app.form(p,'<input name="action" type="hidden" value="logout">'+app.btn("Sign out owner"),s["csrf"])
        self.page("Owner daily totals",f"<section class='box'><h1>Daily totals</h1>{date}{rows}<ul>{payments}</ul>{logoff}</section>")
