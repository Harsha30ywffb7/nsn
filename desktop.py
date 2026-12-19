"""NSN Textiles and Collections desktop billing app (no web staff desk)."""
import os
import threading
import queue
from pathlib import Path
import sqlite3
from contextlib import closing
import tkinter as tk
from tkinter import ttk, simpledialog, filedialog, messagebox, font
import re
import desktop_base as base
import desk_sales as sales
import bill_phone
import public_rewards
import hosted_ui
import hosted_sync
import dashboard
import device_sync
import whatsapp_auto
import consent_sync
import gst_bridge
import bulk_items
import ledger_ui, gold_ops, local_mirror, theme, brand_logo

HOME=Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'.local/share')))/'NSN Billing and Rewards'
class Desk(sales.ShopPages,base.Desk):
    def __init__(self,root,home=HOME):
        self.family_home=Path(home)
        self.firm="main"
        super().__init__(root,self.family_home)
        self.apply_font()
        self.refresh_brand()
        root.minsize(940,640)
        root.geometry("1180x755")
        self.style.configure("TNotebook.Tab",padding=(7,7))
    def schedule_printer_setup(self):
        if self.role!="owner" or self.cfg("printer_setup_done")=="1": return
        seen=getattr(self,"_printer_setup_seen",set())
        if self.path in seen: return
        seen.add(self.path);self._printer_setup_seen=seen
        path=self.path
        def prompt():
            if self.role=="owner" and self.path==path and self.cfg("printer_setup_done")!="1":
                self.printer_setup()
        self.root.after_idle(prompt)

    def refresh_brand(self):
        title=self.cfg('brand')
        self.root.title(title+" • Billing + Rewards v1.3.6")
        if hasattr(self,'banner_title') and self.banner_title.winfo_exists():
            self.banner_title.configure(text=title)
            self.top_shop_logo=brand_logo.thumbnail(self.root,self.cfg('logo'),40)
            self.banner_logo.configure(image=self.top_shop_logo)
    def logout(self):
        whatsapp_auto.stop(self)
        super().logout()
    def close(self):
        whatsapp_auto.stop(self)
        super().close()
    def configure_db(self):
        self.home=self.family_home/self.firm
        self.home.mkdir(parents=True,exist_ok=True)
        self.path=self.home/("counter-test.sqlite3" if self.test else "counter.sqlite3")
        with closing(self.db()) as db:
            sales.init(db);gold_ops.init(db);whatsapp_auto.init(db)
    def mirror_file(self):
        return self.home/("NSN-Test-Sales.csv" if self.test else "NSN-Sales.csv")
    def refresh_sales_mirror(self):
        try:
            with closing(self.db()) as db:local_mirror.onedb(db,self.mirror_file())
            return True
        except (OSError,sqlite3.Error):
            # Invoice + stock are already committed; an unavailable mirror never rolls back a sale.
            return False

    def apply_font(self):
        p=theme.palette({k:self.cfg(k) for k in theme.DEFAULTS})
        theme.paint(self,p)
        f=self.cfg("ui_font")
        for name in ('TkDefaultFont','TkTextFont','TkMenuFont','TkHeadingFont'):
            font.nametofont(name).configure(family=f)
        self.style.configure("Title.TLabel",font=(f,20,"bold"),foreground=p[-1],background=p[1])
        self.style.configure("Head.TLabel",font=(f,12,"bold"))
    def phone_server(self,ip,*args):
        return base.listener(self.path,ip,8780,*args,handler=bill_phone.BillingPhone)
    def sync_online_claims(self,callback=lambda *_:None):
        host=self.cfg('hosted_rewards_host')
        if not host:
            callback(None,False,'Hosted Rewards is not connected.')
            return
        path=self.path
        job=(str(path),host)
        jobs=getattr(self,'claim_jobs',{})
        self.claim_jobs=jobs
        if job in jobs:
            jobs[job].append(callback);return
        jobs[job]=[callback]
        results=queue.SimpleQueue()
        try:c=hosted_ui.client(self)
        except ValueError as exc:
            del jobs[job];callback(None,False,str(exc));return
        def work():
            try:results.put((*hosted_sync.sync(path,c),''))
            except Exception as exc:results.put((None,False,str(exc) if isinstance(exc,ValueError) else 'Online Rewards is temporarily unavailable.'))
        def poll():
            try:n,more,error=results.get_nowait()
            except queue.Empty:
                self.root.after(140,poll);return
            completed=jobs.pop(job,[])
            if self.path!=path or not self.user:return
            self.online_claim_notice=(n,more,error)
            for done in completed:done(n,more,error)
        threading.Thread(target=work,daemon=True).start()
        self.root.after(140,poll)
    def draw(self):
        super().draw()
        self.schedule_printer_setup()
        if not self.cfg('hosted_rewards_host'):return
        badge=ttk.Label(self.body,text='Checking online Rewards…')
        badge.pack(fill='x',before=self.body.winfo_children()[0],pady=(0,3))
        def status(n,more,error):
            if not badge.winfo_exists():return
            badge.configure(text=('Online Rewards: '+error) if error else
                            f'{n} new online Rewards claim(s) since last sync.'+(' More available: open Customers and refresh.' if more else ''))
        self.sync_online_claims(status)
    def customers_page(self,p):
        if not self.cfg('hosted_rewards_host'):return super().customers_page(p)
        sections=ttk.Notebook(p);sections.pack(fill='both',expand=True)
        local=ttk.Frame(sections,padding=10);online=ttk.Frame(sections,padding=10)
        sections.add(local,text='Customer list');sections.add(online,text='Online stamp claims')
        self.heading(online,'Online stamp claims','Successful online claims only. Opening a QR does not add a stamp.')
        controls=ttk.Frame(online);controls.pack(fill='x')
        info=tk.StringVar(value='Showing the last saved online claims.')
        ttk.Label(online,textvariable=info).pack(anchor='w',pady=(5,0))
        t=self.table(online,('Bill','Customer','Mobile','Claimed time (IST)'),(125,205,137,205))
        def reload_cache():
            if not online.winfo_exists():return
            t.delete(*t.get_children())
            with closing(self.db()) as db:rows=hosted_sync.history(db,self.cfg('hosted_rewards_host'))
            for r in rows:
                t.insert('','end',values=(r['ref'] or 'Not matched on this counter',r['name'] or '—',r['phone'] or '—',base.st.local(r['claimed_at'])))
        def done(count,more,error):
            if not online.winfo_exists():return
            reload_cache()
            info.set(f'Could not refresh: {error} Showing the last saved list.' if error else
                     f'{count} new online claim(s).'+(' More available: press Refresh again.' if more else ' Up to date.'))
        def refresh_hosted():
            if not online.winfo_exists():return
            info.set('Checking for new online claims…')
            self.sync_online_claims(done)
        ttk.Button(controls,text='Refresh',command=refresh_hosted).pack(side='left')
        ttk.Button(controls,text='Find online card or redeem…',command=lambda:hosted_ui.customer(self)).pack(side='left',padx=6)
        super().customers_page(local,also_refresh=refresh_hosted)
        reload_cache()
        def show_status(_=None):
            if sections.select()==str(online):reload_cache()
        sections.bind('<<NotebookTabChanged>>',show_status)
    def whatsapp_page(self,p):
        tabs=ttk.Notebook(p);tabs.pack(fill='both',expand=True)
        reminders=ttk.Frame(tabs,padding=10);subscribers=ttk.Frame(tabs,padding=10)
        tabs.add(reminders,text='Rewards follow-ups')
        tabs.add(subscribers,text='WhatsApp Rewards list')
        super().whatsapp_page(reminders)
        def selected(_=None):
            if tabs.select()==str(subscribers) and not subscribers.winfo_children():
                consent_sync.show(self,subscribers)
        tabs.bind('<<NotebookTabChanged>>',selected)
    def network_page(self,p):
        if self.role=="owner":ttk.Button(p,text="Hosted Rewards setup…",command=lambda:hosted_ui.setup(self)).pack(anchor='w',pady=(0,6))
        ttk.Button(p,text="Find online card / redeem gift…",command=lambda:hosted_ui.customer(self)).pack(anchor='w',pady=(0,6))
        super().network_page(p)
        if self.role=="owner":
            def mobile_setup():
                dlg=tk.Toplevel(self.root);dlg.title("Customer rewards on mobile data")
                dlg.transient(self.root);dlg.geometry("640x360")
                body=ttk.Frame(dlg,padding=16);body.pack(fill="both",expand=True)
                self.heading(body,"Mobile-data rewards","Use an HTTPS hostname routed through a tunnel to http://127.0.0.1:8781. Do not open or forward this port on the router.")
                host,_=self.entry(body,"Public HTTPS rewards hostname",self.cfg("mobile_rewards_host"))
                message=tk.StringVar(value="No change to billing or stock. Only customer rewards routes are available on the public link.")
                ttk.Label(body,textvariable=message,wraplength=580).pack(anchor="w",pady=8)
                buttons=ttk.Frame(body);buttons.pack(anchor="w")
                def start_public():
                    if self.srv:raise ValueError("Stop existing phone access first.")
                    if not self.test and not messagebox.askyesno("Start customer rewards listener","The supplied hostname can reach customer rewards sign-in and paid bill claims. The proxy carries their traffic; records stay on this laptop. Start?",parent=dlg):return
                    server=public_rewards.listener(self.path,host.get(),self.test)
                    self.srv=server
                    threading.Thread(target=server.serve_forever,daemon=True).start()
                    with closing(self.db()) as db:db.execute("INSERT OR REPLACE INTO settings VALUES('mobile_rewards_host',?)",(server.public_host,))
                    message.set("Local origin running at http://127.0.0.1:8781. Route the tunnel, then Verify HTTPS link. No public bill QR yet.")
                def verify_public():
                    if not self.srv or not hasattr(self.srv,"public_ready"):raise ValueError("Start the mobile-data listener first.")
                    server=self.srv
                    message.set("Checking the HTTPS link…")
                    def check():
                        try:
                            public_rewards.check_live(server)
                            text="Verified. New eligible receipt QRs will use "+server.base
                        except Exception:
                            server.public_ready=False
                            text="Not verified. Confirm the tunnel route, TLS, and hostname. No public QR will be printed."
                        try:dlg.after(0,lambda:message.set(text) if dlg.winfo_exists() else None)
                        except (RuntimeError,tk.TclError):pass
                    threading.Thread(target=check,daemon=True).start()
                def stop_public():
                    self.stop();message.set("Mobile-data access is stopped.")
                for title,fn in (("Start listener",start_public),("Verify HTTPS link",verify_public),("Stop",stop_public)):
                    ttk.Button(buttons,text=title,command=fn).pack(side="left",padx=(0,7))
            ttk.Button(p,text="Mobile-data rewards setup…",command=mobile_setup).pack(anchor='w',pady=4)
            def copy():
                if not self.srv or not self.srv.tls or hasattr(self.srv,"public_ready"):
                    raise ValueError("Set up trusted shop HTTPS before using mobile owner reports.")
                self.root.clipboard_clear();self.root.clipboard_append(self.srv.base+"/owner-daily")
                messagebox.showinfo("Private owner report link","Copied. Same shop Wi-Fi, read-only totals, owner password required.",parent=self.root)
            ttk.Button(p,text="Copy private mobile daily report link",command=copy).pack(anchor="w",pady=4)
    def get_tabs(self):
        pp=[("New bill",self.quick),("Bills",self.history),("Items",self.stock),("Orders",self.orders),
            ("Customers",self.customers_page),("QR / NFC",self.network_page),("WhatsApp",self.whatsapp_page)]
        if self.role=="owner":
            pp.insert(0,("Dashboard",lambda p:dashboard.show(self,p)))
            pp.insert(4,("Bulk items",lambda p:bulk_items.show(self,p)))
            pp.extend([("Reports",self.reports),("Accounts",lambda p:ledger_ui.show(self,p)),("Offers",self.offers),("Receipt setup",self.settings_page),("Operations",lambda p:gold_ops.show(self,p)),("Device handover",lambda p:device_sync.show(self,p)),("Auto WhatsApp",lambda p:whatsapp_auto.show(self,p)),("GST drafts",lambda p:gst_bridge.show(self,p)),("Owner",self.owner_page)])
        return pp
    def draw_login(self):
        super().draw_login()
        box=ttk.Frame(self.body,padding=(12,6));box.pack(side='bottom',fill='x')
        firms=[p.name for p in sorted(self.family_home.glob('*')) if p.is_dir() and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,29}',p.name)]
        firm=tk.StringVar(value=self.firm)
        ttk.Label(box,text="Business file").pack(side='left',padx=8)
        ttk.Combobox(box,textvariable=firm,values=firms,state='readonly',width=20).pack(side='left')
        def switch():
            self.firm=firm.get();self.configure_db();self.apply_font();self.draw_login()
        ttk.Button(box,text="Switch business",command=switch).pack(side='left',padx=4)
    def owner_page(self,p):
        bar=ttk.Frame(p);bar.pack(fill="x")
        import portable_backup;portable_backup.add_buttons(self,p)
        import reward_owner
        ttk.Button(bar,text="Customer card themes…",command=lambda:reward_owner.start(self)).pack(side="left",padx=(0,6))
        def new():
            value=simpledialog.askstring("New business","Name key (e.g. second-store; lowercase letters, numbers or hyphens):",parent=self.root)
            if value is None:return
            value=value.strip().lower()
            if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,29}',value) or (self.family_home/value).exists():
                raise ValueError("Choose a new business key, without spaces.")
            if not messagebox.askyesno("Create new business","Switch to an empty business file? Existing data stays in this firm.",parent=self.root):return
            self.stop();self.user=None;self.role=None;self.firm=value;self.configure_db();self.draw_login()
        ttk.Button(bar,text="Create separate business file…",command=new).pack(side="left")
        def restore_copy():
            fname=filedialog.askopenfilename(parent=self.root,title="Open a backup made by NSN Billing + Rewards",filetypes=[("SQLite database","*.sqlite3")])
            if not fname:return
            key=simpledialog.askstring("Restore into new business","New business key (lowercase letters, digits or hyphens):",parent=self.root)
            if key is None:return
            key=key.strip().lower()
            home=self.family_home/key
            if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,29}',key) or home.exists():
                raise ValueError("Use a new business key. The current data won't be overwritten.")
            original=Path(fname).resolve()
            with closing(sqlite3.connect(original.as_uri()+"?mode=ro",uri=True)) as source:
                names={r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not {"pos_sales","pos_items","billing_policy","users","customers"}<=names:
                    raise ValueError("This is not a Billing + Rewards backup.")
                if source.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("The backup file is damaged.")
                if not messagebox.askyesno("Restore copy","Create a separate business file from this backup? This is not live sync.",parent=self.root):return
                home.mkdir(exist_ok=False)
                dest=home/("counter-test.sqlite3" if self.test else "counter.sqlite3")
                try:
                    with closing(sqlite3.connect(dest)) as target:source.backup(target)
                except Exception:
                    dest.unlink(missing_ok=True);home.rmdir();raise
            messagebox.showinfo("Restored a copy","Sign out and choose the new business key. Use that backup's own password.",parent=self.root)
        ttk.Button(bar,text="Restore backup to a new file…",command=restore_copy).pack(side="left",padx=5)
        def migration():
            fname=filedialog.askopenfilename(parent=self.root,title="Choose your own Rewards backup SQLite file",filetypes=[("SQLite database","*.sqlite3")])
            if not fname:return
            with closing(self.db()) as target:
                if target.execute("SELECT COUNT(*) FROM customers").fetchone()[0] or target.execute("SELECT COUNT(*) FROM pos_sales").fetchone()[0]:
                    raise ValueError("Import is only allowed into a fresh business with no customers or sales.")
                if self.srv:raise ValueError("Stop phone access first.")
                if not messagebox.askyesno("Import local Rewards history","Use this backup in this business file? The standalone app and backup are untouched.",parent=self.root):return
                pth=Path(fname).resolve()
                if pth==self.path.resolve():raise ValueError("Choose a backup from the old app, not this file.")
                tables={
                    "customers": "phone,name,pin,consent,created,verified",
                    "receipts": "ref,phone,amount,issued,staff,token,expiry,status,claimed",
                    "rewards": "phone,cycle,created,redeemed,staff,note",
                    "log": "ts,actor,action,phone,detail",
                    "followups": "phone,cycle,step,created,sent",
                }
                import pos
                with closing(sqlite3.connect(pth.as_uri()+"?mode=ro",uri=True)) as source,pos.transaction(target):
                    for tab,cols in tables.items():
                        query=f"SELECT {cols} FROM {tab}"
                        if tab=="receipts":query+=" WHERE status='claimed'"
                        target.executemany(f"INSERT INTO {tab}({cols}) VALUES ({','.join('?' for c in cols.split(','))})",source.execute(query))
                    available={r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    for tab,count in (("reward_cycle_targets",3),("reward_welcome",2),("reward_cycle_rules",5)):
                        if tab in available:
                            target.executemany(f"INSERT INTO {tab} VALUES ({','.join(['?']*count)})",source.execute(f"SELECT * FROM {tab}"))
                    if {"reward_design_versions","reward_card_designs"}<=available:
                        target.executemany("INSERT OR IGNORE INTO reward_design_versions VALUES(?,?)",source.execute("SELECT * FROM reward_design_versions"))
                        target.executemany("INSERT OR IGNORE INTO reward_card_designs VALUES(?,?,?)",source.execute("SELECT * FROM reward_card_designs"))
                    for (ph,) in target.execute("SELECT phone FROM customers").fetchall():
                        cycle,step,_=st.progress(target,ph)
                        if step or cycle==1:st.pin_card_design(target,ph,cycle)
                        for (gift_cycle,) in target.execute("SELECT cycle FROM rewards WHERE phone=? AND redeemed IS NULL",(ph,)).fetchall():
                            st.pin_card_design(target,ph,gift_cycle)
                messagebox.showinfo("Import complete","Saved customers and claimed rewards copied. Sign-in sessions and unclaimed QR codes were not copied.",parent=self.root)
        ttk.Button(bar,text="Import Rewards history from backup…",command=migration).pack(side="left",padx=5)
        super().owner_page(p)

if __name__=="__main__":
    root=tk.Tk();Desk(root);root.mainloop()
