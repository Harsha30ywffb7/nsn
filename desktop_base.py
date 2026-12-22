"""Native desktop counter for NSN Rewards. The phone listener is customer-only."""
import base64
import csv
import ipaddress
import os
from pathlib import Path
import re
import sqlite3
import ssl
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog, colorchooser
from urllib.parse import quote
import webbrowser
from contextlib import closing

import app as phone_app
import store as st
from qrencoder import QRCode, QRErrorCorrectLevel

HOME = Path(os.environ.get("LOCALAPPDATA", str(Path.home()/".local/share"))) / "NSN Rewards"
ROOT = Path(__file__).resolve().parent
GREEN="#152a43"; CREAM="#f6f1e6"; GOLD="#ebc790"
def now(): return int(time.time())

class CustomerHandler(phone_app.Handler):
    def route(self, post):
        if self.path0.startswith('/staff') or self.path0 == '/logout/staff':
            return self.reply('The staff desk is available in the Windows app.',404,'text/plain')
        return super().route(post)

def listener(db, ip, port, hostname="", cert="", key="", handler=CustomerHandler):
    n=ipaddress.IPv4Address(ip)
    if not (n in ipaddress.ip_network('10.0.0.0/8') or n in ipaddress.ip_network('192.168.0.0/16')
            or n in ipaddress.ip_network('172.16.0.0/12')):
        raise st.Problem('Use the laptop’s private Wi-Fi IPv4 address (for example, 192.168.1.20).')
    hostname = hostname.strip().lower() or ip
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,98}[a-z0-9])?",hostname):
        raise st.Problem('Use a hostname without spaces, scheme or port.')
    if bool(cert)!=bool(key): raise st.Problem('Select both certificate and private key.')
    srv=phone_app.Server((ip,port),handler)
    srv.tls=bool(cert);srv.data=str(db);srv.lan=True;srv.customer_only=True
    port=srv.server_port
    srv.base=f"{'https' if cert else 'http'}://{hostname}:{port}"
    srv.hosts={f'{x}:{port}' for x in {hostname,ip}}
    try:
        if cert:
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cert,key)
            srv.socket=ctx.wrap_socket(srv.socket, server_side=True)
    except Exception:
        srv.server_close()
        raise
    return srv

def matrix(url):
    q=QRCode(None,QRErrorCorrectLevel.M);q.addData(url);q.make()
    return q.modules

class Desk:
    def __init__(self, root, home=HOME):
        self.root=root;self.home=Path(home);self.home.mkdir(parents=True,exist_ok=True)
        self.test=False;self.srv=None;self.user=None;self.role=None;self.failed=0;self.wait_until=0
        self.configure_db()
        root.title("NSN Rewards 1.1 • Windows counter")
        root.geometry("1030x715");root.minsize(830,595);root.configure(bg=CREAM)
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.style=ttk.Style()
        self.style.configure("TNotebook.Tab", padding=(15,8))
        self.style.configure("Treeview", rowheight=26)
        self.style.configure("TButton",padding=(8,5))
        self.style.configure("Title.TLabel",font=("Segoe UI",21,"bold"),foreground=GREEN)
        self.style.configure("Head.TLabel",font=("Segoe UI",13,"bold"))
        if os.name=="nt":
            try:root.iconbitmap(str(ROOT/"nsn.ico"))
            except tk.TclError:pass
        self.root.report_callback_exception=self.report_error
        self.draw_login()
    def configure_db(self):
        self.path=self.home/("wifi-test.sqlite3" if self.test else "rewards.sqlite3")
        with closing(self.db()) as db:st.init(db)
    def db(self):
        db=sqlite3.connect(self.path,timeout=8,isolation_level=None)
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db
    def one(self,q,args=()):
        with closing(self.db()) as db:return db.execute(q,args).fetchone()
    def rows(self,q,args=()):
        with closing(self.db()) as db:return db.execute(q,args).fetchall()
    def report_error(self,typ,error,_trace):
        if isinstance(error,(st.Problem,ValueError,sqlite3.IntegrityError,OSError,tk.TclError)):
            messagebox.showwarning("NSN Rewards",str(error),parent=self.root)
        else:
            messagebox.showerror("NSN Rewards","That action could not finish. Your saved data was not cleared.",parent=self.root)
    def stop(self):
        if self.srv:
            self.srv.shutdown();self.srv.server_close();self.srv=None
    def close(self):
        self.stop();self.root.destroy()
    def clear(self):
        for w in self.root.winfo_children():w.destroy()
        header=tk.Frame(self.root,bg=GREEN,padx=22,pady=13)
        self.banner=header
        header.pack(fill="x")
        self.banner_logo=tk.Label(header,bg=GREEN)
        self.banner_logo.pack(side='left',padx=(0,9))
        self.banner_title=tk.Label(header,text="NSN  /  BILLING + REWARDS",fg=GOLD,bg=GREEN,font=("Segoe UI",16,"bold"))
        self.banner_title.pack(side="left")
        if hasattr(self,'refresh_brand'):self.refresh_brand()
        tk.Label(header,text="WI-FI TEST  •  DUMMY DATA ONLY" if self.test else "SHOP COUNTER  •  LOCAL DATA",
                 fg="white",bg=GREEN,font=("Segoe UI",10,"bold")).pack(side="right",padx=5)
        self.body=ttk.Frame(self.root,padding=(19,15));self.body.pack(fill='both',expand=True)
        if hasattr(self,"apply_font"):self.apply_font()
    def entry(self,p,label,value='',secret=False):
        ttk.Label(p,text=label).pack(anchor="w",pady=(7,2))
        var=tk.StringVar(value=value)
        box=ttk.Entry(p,textvariable=var,show='•' if secret else '',width=40)
        box.pack(fill="x",pady=(0,2))
        return var,box
    def draw_login(self):
        self.clear()
        panel=ttk.Frame(self.body,padding=(34,28));panel.place(relx=.5,rely=.44,anchor="center",width=515)
        exists=self.one("SELECT 1 FROM users WHERE name='owner'")
        ttk.Label(panel,text="Staff sign in" if exists else "Set up the owner account",style="Title.TLabel").pack(anchor="w")
        ttk.Label(panel,text="Saved on this PC. No account or website required." if exists else
                  "Create a private password with 12–128 characters.",wraplength=435).pack(anchor="w",pady=(0,10))
        u,ub=self.entry(panel,"Username","owner")
        if not exists:ub.configure(state="readonly")
        p,pb=self.entry(panel,"Password",secret=True)
        if not exists:r,rb=self.entry(panel,"Confirm password",secret=True)
        def enter():
            if time.monotonic()<self.wait_until:raise st.Problem("Wait 30 seconds before trying again.")
            user=u.get().strip().lower();pw=p.get()
            with closing(self.db()) as db:
                if not exists:
                    if not 12<=len(pw)<=128 or r.get()!=pw:raise st.Problem("Use matching passwords of 12–128 characters.")
                    db.execute("INSERT INTO users(name,hash,role) VALUES('owner',?,'owner')",(st.secret(pw),))
                record=db.execute("SELECT * FROM users WHERE name=? AND active=1",(user,)).fetchone()
                if not record or not st.verify(pw,record['hash']):
                    self.failed+=1
                    if self.failed>=5:self.wait_until=time.monotonic()+30;self.failed=0
                    p.set('')
                    raise st.Problem("Username or password is incorrect.")
                self.failed=0;self.user=user;self.role=record['role']
            self.draw()
        ttk.Button(panel,text="Sign in" if exists else "Create owner password",command=enter).pack(anchor="w",pady=14)
        pb.bind("<Return>",lambda e:enter())
        if not exists:rb.bind("<Return>",lambda e:enter())
        def switch():
            self.test=not self.test; self.configure_db();self.draw_login()
        ttk.Button(panel,text="Back to shop mode" if self.test else "Use separate Wi-Fi test mode",command=switch).pack(anchor="w")
        pb.focus_set()
    def logout(self):
        self.stop();self.user=None;self.role=None;self.draw_login()
    def heading(self, pane, title, sub=''):
        ttk.Label(pane,text=title,style="Title.TLabel").pack(anchor="w",pady=(0,4))
        if sub:ttk.Label(pane,text=sub,wraplength=800).pack(anchor="w",pady=(0,12))
    def get_tabs(self):
        tabs=[("Issue stamp",self.issue_page),("Customers",self.customers_page),("Phone QR / NFC",self.network_page),("WhatsApp",self.whatsapp_page)]
        if self.role=="owner":tabs.append(("Owner settings",self.owner_page))
        return tabs
    def phone_server(self,ip,*args):
        return listener(self.path,ip,8772,*args)
    def draw(self):
        self.clear()
        bar=ttk.Frame(self.body);bar.pack(fill="x",pady=(0,10))
        ttk.Label(bar,text="Signed in · "+self.user+" ("+self.role+")").pack(side="left")
        ttk.Button(bar,text="Sign out",command=self.logout).pack(side="right")
        work=ttk.Frame(self.body);work.pack(fill="both",expand=True)
        sidebar=ttk.Frame(work,style="Side.TFrame",padding=(7,10));sidebar.pack(side='left',fill='y',padx=(0,12))
        ttk.Label(sidebar,text="COUNTER MENU",style="SideTitle.TLabel").pack(anchor='w',padx=8,pady=(0,5))
        listbox=ttk.Frame(sidebar,style='Side.TFrame');listbox.pack(fill='both',expand=True)
        sb=ttk.Scrollbar(listbox,orient='vertical');sb.pack(side='right',fill='y')
        bg=self.style.lookup('Side.TFrame','background') or GREEN
        can=tk.Canvas(listbox,width=146,highlightthickness=0,yscrollcommand=sb.set,background=bg)
        can.pack(side='left',fill='y',expand=True);sb.configure(command=can.yview)
        menu=ttk.Frame(can,style='Side.TFrame')
        window=can.create_window((0,0),window=menu,anchor='nw')
        menu.bind('<Configure>',lambda _:can.configure(scrollregion=can.bbox('all')))
        can.bind('<Configure>',lambda event:can.itemconfigure(window,width=event.width))
        def menu_wheel(event):
            if event.delta:can.yview_scroll(-1 if event.delta>0 else 1,'units')
        can.bind('<MouseWheel>',menu_wheel)
        menu.bind('<MouseWheel>',menu_wheel)
        book=ttk.Notebook(work,style="Sidebar.TNotebook");book.pack(side='left',fill="both",expand=True);self.book=book
        tabs=self.get_tabs()
        callbacks={};nav={}
        for title,fn in tabs:
            t=ttk.Frame(book,padding=(7,9));book.add(t,text=title);callbacks[str(t)]=fn
            btn=ttk.Button(menu,text=title,style="Nav.TButton",width=14,command=lambda z=t:book.select(z))
            btn.pack(fill='x',pady=0)
            btn.bind('<MouseWheel>',menu_wheel)
            nav[str(t)]=btn
        self.panels=callbacks
        def show(event=None):
            t=book.nametowidget(book.select())
            for key,b in nav.items():b.configure(style="NavSelected.TButton" if key==str(t) else "Nav.TButton")
            if book.tab(t,'text')=='New bill' and t.winfo_children():
                field=getattr(t,'_barcode_input',None)
                if field and field.winfo_exists(): field.focus_set()
                return  # Keep an unsaved in-memory cart when changing tabs.
            for w in t.winfo_children():w.destroy()
            callbacks[str(t)](t)
        book.bind('<<NotebookTabChanged>>',show)
        show()
    def qr(self,parent,url,desc,actions=None):
        win=tk.Toplevel(self.root);win.title("NSN Rewards • QR");win.configure(bg=CREAM)
        ttk.Label(win,text=desc,padding=12,wraplength=390).pack()
        m=matrix(url); n=len(m); scale=max(3,360//(n+8)); side=(n+8)*scale
        canvas=tk.Canvas(win,width=side,height=side,background="white",highlightthickness=0)
        canvas.pack(padx=20,pady=8)
        for y,row in enumerate(m):
            for x,dark in enumerate(row):
                if dark:
                    a=(x+4)*scale;b=(y+4)*scale
                    canvas.create_rectangle(a,b,a+scale,b+scale,fill='black',outline='')
        bar=ttk.Frame(win,padding=10);bar.pack()
        def copy():
            self.root.clipboard_clear();self.root.clipboard_append(url)
        ttk.Button(bar,text="Copy link",command=copy).pack(side="left",padx=4)
        if actions:actions(win,bar)
        ttk.Button(bar,text="Close",command=win.destroy).pack(side="left",padx=4)
        win.transient(self.root);win.grab_set()
        return win
    def issue_page(self,p):
        self.heading(p,"Issue a purchase stamp","Enter a paid bill of ₹2,000 or more. One QR per invoice; the customer claims it on their phone.")
        panel=ttk.Frame(p);panel.pack(anchor="nw",fill="x")
        mobile,_=self.entry(panel,"Customer mobile"); ref,_=self.entry(panel,"Bill reference")
        amount,_=self.entry(panel,"Paid amount (₹)")
        paid=tk.BooleanVar()
        ttk.Checkbutton(panel,text="I checked the bill and received payment",variable=paid).pack(anchor="w",pady=10)
        status=tk.StringVar(value="Phone access: "+(self.srv.base if self.srv else "not started. Open the Phone QR / NFC tab first."))
        ttk.Label(panel,textvariable=status,wraplength=720).pack(anchor="w",pady=(4,8))
        def issue():
            if not self.srv:raise st.Problem("Start phone access in the Phone QR / NFC tab first.")
            ph=st.phone(mobile.get());paid_amount=st.price(amount.get());rn=ref.get().strip().upper()
            row=self.one("SELECT verified FROM customers WHERE phone=?",(ph,))
            if not row:raise st.Problem("The customer must join first. Show them the Join QR.")
            if not paid.get():raise st.Problem("Confirm that payment was received.")
            if paid_amount<st.MINIMUM:raise st.Problem("Paid bill must be ₹2,000 or more.")
            if not row["verified"]:
                if not messagebox.askyesno("Verify customer","Have you checked this mobile number with the customer in person?",parent=self.root):return
                with closing(self.db()) as db:st.verified(db,ph,self.user,now())
            with closing(self.db()) as db:
                code=st.issue(db,ph,rn,paid_amount,self.user,paid.get(),now())
            b=self.one("SELECT expiry FROM receipts WHERE token=?",(code,))
            def actions(w,bar):
                def refresh():
                    record=self.one("SELECT status,expiry FROM receipts WHERE token=?",(code,))
                    state=(record["status"] if record else "replaced")
                    if record and state=="issued" and record["expiry"]<now():state="expired"
                    messagebox.showinfo("Claim status",state.capitalize(),parent=w)
                def void():
                    if messagebox.askyesno("Void QR","Cancel this unclaimed bill QR?",parent=w):
                        with closing(self.db()) as db:st.void(db,rn,self.user,now())
                        w.destroy()
                ttk.Button(bar,text="Check status",command=refresh).pack(side="left",padx=4)
                ttk.Button(bar,text="Void",command=void).pack(side="left",padx=4)
            self.qr(p,self.srv.base+"/claim/"+code,f"{rn} · ₹{paid_amount/100:,.2f}\nScan on shop Wi-Fi. Expires {st.local(b['expiry'])}.",actions)
            paid.set(False)
        ttk.Button(panel,text="Create one-time bill QR",command=issue).pack(anchor="w",pady=8)
    def table(self,p,cols,widths):
        box=ttk.Frame(p);box.pack(fill="both",expand=True,pady=8)
        v=ttk.Scrollbar(box,orient='vertical');v.pack(side='right',fill='y')
        t=ttk.Treeview(box,columns=cols,show="headings",yscrollcommand=v.set,height=10)
        t.pack(fill="both",expand=True);v.configure(command=t.yview)
        for c,w in zip(cols,widths):t.heading(c,text=c);t.column(c,width=w,stretch=True)
        return t
    def customers_page(self,p,also_refresh=None):
        self.heading(p,"Customers","Find a member by name or mobile number to review their purchases and rewards.")
        query,_=self.entry(p,"Search")
        buttons=ttk.Frame(p);buttons.pack(fill="x",pady=5)
        t=self.table(p,("Name","Mobile","Purchases","Last stamp","Verified"),(210,130,90,200,90))
        def refresh(*_):
            t.delete(*t.get_children())
            a='%'+query.get().strip()[:60]+'%'
            rows=self.rows("""SELECT c.*,COUNT(r.ref) n,MAX(r.claimed) last FROM customers c
                LEFT JOIN receipts r ON c.phone=r.phone AND r.status='claimed'
                WHERE c.name LIKE ? OR c.phone LIKE ? GROUP BY c.phone ORDER BY c.created DESC LIMIT 150""",(a,a))
            for r in rows:t.insert('','end',iid=r['phone'],values=(r['name'],r['phone'],r['n'],st.local(r['last']) if r['last'] else '—','Yes' if r['verified'] else 'No'))
        def open_record(e=None):
            if not t.selection():return
            self.record(t.selection()[0],refresh)
        ttk.Button(buttons,text="Open selected customer",command=open_record).pack(side="left")
        def refresh_all():
            refresh()
            if also_refresh:also_refresh()
        ttk.Button(buttons,text="Refresh",command=refresh_all).pack(side="left",padx=8)
        t.bind('<Double-1>',open_record);query.trace_add("write",refresh);refresh()
    def record(self,ph,refresh):
        w=tk.Toplevel(self.root);w.title("NSN Rewards • Customer record");w.geometry("850x560")
        p=ttk.Frame(w,padding=16);p.pack(fill='both',expand=True)
        w.transient(self.root);w.grab_set()
        def draw():
            for x in p.winfo_children():x.destroy()
            u=self.one("SELECT * FROM customers WHERE phone=?",(ph,))
            with closing(self.db()) as db:welcome=st.welcome(db,ph)
            self.heading(p,u["name"],
                         f"+91 {ph} · Welcome {welcome}/{welcome} (separate) · WhatsApp consent: {'yes' if u['consent'] else 'no'}")
            bar=ttk.Frame(p);bar.pack(fill='x')
            def check():
                if messagebox.askyesno("Verify customer","Did you verify this number in person?",parent=w):
                    with closing(self.db()) as db:st.verified(db,ph,self.user,now())
                    draw();refresh()
            def pin():
                v=simpledialog.askstring("Reset PIN","New 6-digit PIN:",show='•',parent=w)
                if v is None:return
                if not re.fullmatch('[0-9]{6}',v) or v in ('000000','111111','123456','654321'):
                    raise st.Problem("Choose a less predictable six-digit PIN.")
                with closing(self.db()) as db, st.tx(db):
                    db.execute("UPDATE customers SET pin=? WHERE phone=?",(st.secret(v),ph))
                    db.execute("DELETE FROM sessions WHERE actor=? AND role='client'",(ph,))
                    st.audit(db,now(),self.user,'PIN reset',ph)
                draw()
            if not u['verified']:ttk.Button(bar,text="Verify customer",command=check).pack(side='left',padx=3)
            if self.role=='owner':ttk.Button(bar,text="Reset customer PIN",command=pin).pack(side='left',padx=3)
            rewards=self.rows("SELECT cycle FROM rewards WHERE phone=? AND redeemed IS NULL ORDER BY cycle",(ph,))
            if rewards:
                reward=tk.StringVar(value=str(rewards[0]['cycle']))
                ttk.Combobox(bar,textvariable=reward,values=[r['cycle'] for r in rewards],state="readonly",width=6).pack(side="left",padx=5)
                def give():
                    item=simpledialog.askstring("Redeem gift","Garment name or reference:",parent=w)
                    if item is None:return
                    with closing(self.db()) as db:cap=st.gift_cap(db,ph,int(reward.get()))
                    amt=simpledialog.askstring("Redeem gift",f"Garment value in ₹ (maximum {cap/100:,.2f}):",parent=w)
                    if amt is None:return
                    if messagebox.askyesno("Confirm redemption","Has the gift been handed to the customer?",parent=w):
                        with closing(self.db()) as db:st.redeem(db,ph,int(reward.get()),self.user,item,st.price(amt),now())
                        draw();refresh()
                ttk.Button(bar,text="Redeem selected gift",command=give).pack(side='left',padx=3)
            ttk.Label(p,text="History",style="Head.TLabel").pack(anchor='w',pady=(12,0))
            t=self.table(p,("Date","Action","By","Details"),(187,155,90,245))
            for r in self.rows("SELECT * FROM log WHERE phone=? ORDER BY id DESC LIMIT 150",(ph,)):
                t.insert('','end',values=(st.local(r['ts']),r['action'],r['actor'],r['detail']))
        draw()
    def network_page(self,p):
        self.heading(p,"Phone access on shop Wi-Fi",
                     "The Windows counter works without a browser. Phones still use the local rewards page. No public website.")
        panel=ttk.Frame(p);panel.pack(fill='x')
        ip,_=self.entry(panel,"Laptop Wi-Fi IPv4 address", phone_app.ip_guess() or "")
        if not self.test:
            host,_=self.entry(panel,"Trusted HTTPS hostname (or leave blank for an IP certificate)")
            cert,_=self.entry(panel,"Trusted certificate file (PEM)")
            ttk.Button(panel,text="Choose certificate…",command=lambda:self.pick(cert,"Choose certificate")).pack(anchor='w')
            key,_=self.entry(panel,"Private key file (PEM)")
            ttk.Button(panel,text="Choose key…",command=lambda:self.pick(key,"Choose private key")).pack(anchor='w')
        text=tk.StringVar(value=self.srv.base if self.srv else "Phone access is off.")
        ttk.Label(panel,textvariable=text,wraplength=730).pack(anchor='w',pady=(12,5))
        row=ttk.Frame(panel);row.pack(anchor='w')
        def start():
            if self.srv:raise st.Problem("Stop phone access before changing settings.")
            if self.test:arguments=()
            else:
                if not cert.get() or not key.get():raise st.Problem("Live customer phones require trusted HTTPS. For a dummy test, sign out and use Wi-Fi test mode.")
                arguments=(host.get(),cert.get(),key.get())
            s=self.phone_server(ip.get().strip(),*arguments)
            self.srv=s
            threading.Thread(target=s.serve_forever,daemon=True).start()
            text.set(s.base)
        def stop():
            self.stop();text.set("Phone access is off.")
        def get():
            if not self.srv:raise st.Problem("Start phone access first.")
            return self.srv.base
        def nfc():
            url=get()+"/entry/nfc"
            self.root.clipboard_clear();self.root.clipboard_append(url)
            messagebox.showinfo("NFC link copied","Write the copied link to the NFC card. It opens the join page, not a purchase stamp.",parent=self.root)
        def save_qr():
            url=get()+"/entry/qr"
            out=filedialog.asksaveasfilename(parent=self.root,initialfile="NSN-Join-QR.svg",defaultextension=".svg")
            if out:Path(out).write_text(phone_app.qr_svg(url),encoding="utf-8")
        for label,fn in (("Start phone access",start),("Stop",stop),("Show join QR",lambda:self.qr(panel,get()+"/entry/qr","Join rewards · Scan on the same shop Wi-Fi")),
                         ("Copy NFC link",nfc),("Save join QR",save_qr)):
            ttk.Button(row,text=label,command=fn).pack(side="left",padx=(0,5),pady=6)
        ttk.Label(p,text=("Dummy data only. Allow the Windows firewall on Private networks only." if self.test else
                          "For live use, the hostname must resolve within your shop and customer phones must trust its certificate. Do not expose this port to the internet."),
                  wraplength=780).pack(anchor="w",pady=10)
    def pick(self,var,title):
        f=filedialog.askopenfilename(parent=self.root,title=title)
        if f:var.set(f)
    def whatsapp_page(self,p):
        self.heading(p,"WhatsApp follow-ups","Only opted-in customers appear here. Review and send messages yourself. Nothing is sent automatically.")
        bar=ttk.Frame(p);bar.pack(fill='x')
        def official():
            if self.test:raise st.Problem("External messaging is disabled in Wi-Fi Test mode.")
            webbrowser.open("https://web.whatsapp.com/")
        ttk.Button(bar,text="Open official WhatsApp Web to link your account",command=official).pack(side='left')
        t=self.table(p,("Name","Milestone","Draft"),(200,95,520));drafts={}
        def refresh():
            t.delete(*t.get_children());drafts.clear()
            brand=self.one("SELECT value FROM settings WHERE key='brand'")[0]
            with closing(self.db()) as db:
                rs=db.execute("""SELECT f.*,c.name FROM followups f JOIN customers c ON c.phone=f.phone
                    WHERE c.consent=1 AND f.sent IS NULL """+(
                    """ AND NOT EXISTS (SELECT 1 FROM wa_outbox w WHERE w.kind IN ('reward_progress','reward_gift')
                    AND w.ref=CAST(f.id AS TEXT) AND w.state IN ('pending','sending','accepted','uncertain')) """
                    if db.execute("SELECT 1 FROM sqlite_master WHERE name='wa_outbox'").fetchone() else '')+
                    (""" AND NOT EXISTS (SELECT 1 FROM hosted_receipt_attempts a 
                         JOIN counter_bills b ON b.ref=a.ref WHERE b.phone=f.phone) """
                     if db.execute("SELECT 1 FROM sqlite_master WHERE name='hosted_receipt_attempts'").fetchone() else '')+
                    " ORDER BY f.created DESC LIMIT 150").fetchall()
                for r in rs:
                    step=r['step'];goal=st.followup_goal(db,r)
                    if goal is None:continue
                    if step==goal:
                        if not db.execute("SELECT 1 FROM rewards WHERE phone=? AND cycle=? AND redeemed IS NULL",(r['phone'],r['cycle'])).fetchone():continue
                        msg=f"Hi {r['name']}, your {brand} gift is ready: one garment worth up to ₹{st.gift_cap(db,r['phone'],r['cycle'])/100:,.2f}."
                    else:
                        msg=f"Hi {r['name']}, you have {step}/{goal} purchase stamps at {brand}. Only {goal-step} more qualifying purchases to your gift!"
                    drafts[str(r["id"])]=(r["phone"],msg)
                    t.insert('','end',iid=str(r["id"]),values=(r["name"],f'{step}/{goal}',msg))
        def selected():
            sel=t.selection()
            if not sel:raise st.Problem("Select a reminder first.")
            ident=sel[0];refresh()
            if ident not in drafts:raise st.Problem("This reminder is no longer current or consent was withdrawn.")
            t.selection_set(ident)
            return ident,drafts[ident]
        def open_draft():
            if self.test:raise st.Problem("External messaging is disabled in Wi-Fi Test mode.")
            i,(num,msg)=selected()
            webbrowser.open("https://wa.me/91"+num+"?text="+quote(msg,safe=""))
        def sent():
            i,_=selected()
            if messagebox.askyesno("Mark sent","Did you send this reminder yourself?",parent=self.root):
                with closing(self.db()) as db:db.execute("UPDATE followups SET sent=? WHERE id=? AND sent IS NULL AND phone IN(SELECT phone FROM customers WHERE consent=1)",(now(),i))
                refresh()
        foot=ttk.Frame(p);foot.pack(anchor='w')
        for label,fn in (("Refresh",refresh),("Open draft",open_draft),("Mark sent",sent)):
            ttk.Button(foot,text=label,command=fn).pack(side="left",padx=(0,7))
        refresh()
    def owner_page(self,p):
        self.heading(p,"Owner settings","Change the rewards card, manage access, export purchase history and back up data.")
        grid=ttk.Frame(p);grid.pack(fill='both',expand=True)
        left=ttk.LabelFrame(grid,text="Brand and stamp design",padding=12);left.pack(side='left',fill='both',expand=True,padx=(0,8))
        right=ttk.LabelFrame(grid,text="Staff and records",padding=12);right.pack(side='left',fill='both',expand=True)
        cfg=dict(self.rows("SELECT key,value FROM settings"))
        brand,_=self.entry(left,"Brand name",cfg['brand']);tag,_=self.entry(left,"Tagline",cfg['tagline'])
        accent,_=self.entry(left,"Stamp colour (#RRGGBB)",cfg['accent']);surface,_=self.entry(left,"Card colour (#RRGGBB)",cfg['surface'])
        def choose(var):
            c=colorchooser.askcolor(parent=self.root)[1]
            if c:var.set(c)
        bar=ttk.Frame(left);bar.pack(anchor="w",pady=4)
        ttk.Button(bar,text="Pick stamp colour",command=lambda:choose(accent)).pack(side='left')
        ttk.Button(bar,text="Pick card colour",command=lambda:choose(surface)).pack(side='left',padx=4)
        row=ttk.Frame(left);row.pack(anchor='w',pady=5)
        style=tk.StringVar(value=cfg['style']);mark=tk.StringVar(value=cfg['mark'])
        ttk.Label(row,text="Shape").pack(side='left')
        ttk.Combobox(row,textvariable=style,values=('rounded','round','square'),state='readonly',width=10).pack(side='left',padx=4)
        ttk.Label(row,text="Symbol").pack(side='left')
        ttk.Combobox(row,textvariable=mark,values=('✓','★','◆','♥'),state='readonly',width=5).pack(side='left',padx=4)
        logo_path=tk.StringVar();reset=tk.BooleanVar()
        ttk.Button(left,text="Choose PNG or JPEG logo…",command=lambda:self.pick(logo_path,"Choose your logo")).pack(anchor='w')
        ttk.Label(left,textvariable=logo_path,wraplength=325).pack(anchor='w')
        ttk.Checkbutton(left,text="Use original fox logo",variable=reset).pack(anchor='w')
        def save():
            data=dict(brand=brand.get().strip(),tagline=tag.get().strip(),accent=accent.get().strip(),surface=surface.get().strip(),style=style.get(),mark=mark.get())
            if not (2<=len(data['brand'])<=50 and len(data['tagline'])<=100 and all(re.fullmatch('#[a-fA-F0-9]{6}',data[x]) for x in ('accent','surface'))):
                raise st.Problem("Check the brand length, tagline and two colour codes.")
            if reset.get():data['logo']=''
            elif logo_path.get():
                path=Path(logo_path.get())
                if path.stat().st_size>1500000:raise st.Problem('Use a PNG or JPEG under 1.5 MB.')
                raw=path.read_bytes()
                mime='png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else 'jpeg' if raw.startswith(b'\xff\xd8\xff') else None
                if not mime:raise st.Problem('Use a valid PNG or JPEG logo.')
                data['logo']=f'data:image/{mime};base64,'+base64.b64encode(raw).decode('ascii')
            with closing(self.db()) as db, st.tx(db):
                db.executemany("UPDATE settings SET value=? WHERE key=?",[(v,k) for k,v in data.items()])
                st.audit(db,now(),self.user,'updated brand')
            logo_path.set('');reset.set(False)
            messagebox.showinfo("Brand saved","Customers will see the new design when the rewards page reloads.",parent=self.root)
        ttk.Button(left,text="Save design",command=save).pack(anchor="w",pady=5)
        name,_=self.entry(right,"New staff username");pw,_=self.entry(right,"Staff password (12–128 chars)",secret=True)
        who=tk.StringVar()
        picker=ttk.Combobox(right,textvariable=who,state='readonly');picker.pack(fill='x',pady=7)
        def staff_list():
            picker['values']=[r['name'] for r in self.rows("SELECT name FROM users WHERE role='staff' AND active=1 ORDER BY name")]
            who.set('')
        def add():
            n=name.get().strip().lower();v=pw.get()
            if not re.fullmatch('[a-z0-9][a-z0-9._-]{2,29}',n) or n=='owner' or not 12<=len(v)<=128:raise st.Problem("Choose a unique username and a 12–128 character password.")
            with closing(self.db()) as db:db.execute("INSERT INTO users(name,hash,role) VALUES(?,?,'staff')",(n,st.secret(v)))
            name.set('');pw.set('');staff_list()
        def disable():
            n=who.get()
            if n and messagebox.askyesno("Disable staff",f"Disable {n}?",parent=self.root):
                with closing(self.db()) as db, st.tx(db):
                    db.execute("UPDATE users SET active=0 WHERE name=? AND role='staff'",(n,))
                    db.execute("DELETE FROM sessions WHERE actor=? AND role='staff'",(n,))
                staff_list()
        def export():
            f=filedialog.asksaveasfilename(parent=self.root,initialfile="NSN-purchase-stamps.csv",defaultextension=".csv")
            if not f:return
            with open(f,"w",encoding="utf-8-sig",newline='') as out:
                writer=csv.writer(out);writer.writerow(('Bill ref','Customer','Mobile','Paid INR','Claimed IST','Staff'))
                for r in self.rows("""SELECT r.*,c.name n FROM receipts r JOIN customers c ON c.phone=r.phone WHERE status='claimed' ORDER BY claimed"""):
                    writer.writerow([phone_app.safe_csv(r['ref']),phone_app.safe_csv(r['n']),r['phone'],f"{r['amount']/100:.2f}",st.local(r['claimed']),phone_app.safe_csv(r['staff'])])
        def backup():
            f=filedialog.asksaveasfilename(parent=self.root,initialfile="NSN-Rewards-backup.sqlite3",defaultextension=".sqlite3")
            if not f:return
            out=Path(f).resolve()
            if out==self.path.resolve() or out.parent==self.home.resolve():raise st.Problem("Choose a backup folder outside the app’s live data folder.")
            if out.exists():raise st.Problem("Choose a new filename for this backup.")
            with closing(self.db()) as source, closing(sqlite3.connect(out)) as target:source.backup(target)
            messagebox.showinfo("Backup saved","Keep this local backup private. It contains customer records.",parent=self.root)
        for label,fn in (("Create staff account",add),("Disable selected staff",disable),("Export purchase stamps CSV…",export),("Save database backup…",backup)):
            ttk.Button(right,text=label,command=fn).pack(anchor="w",pady=4)
        staff_list()

def main():
    root=tk.Tk()
    Desk(root)
    root.mainloop()
if __name__=="__main__":main()
