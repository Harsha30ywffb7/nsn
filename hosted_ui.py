"""Local Windows owner connection and counter gift lookup."""
from contextlib import closing
import time
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog
from hosted_client import Client
import store as st

def client(desk):return Client(desk.cfg('hosted_rewards_host'),desk.cfg('hosted_rewards_key'))
def setup(desk):
    w=tk.Toplevel(desk.root);w.title('Hosted Rewards (laptop can be off)');w.transient(desk.root);w.geometry('660x395')
    p=ttk.Frame(w,padding=15);p.pack(fill='both',expand=True)
    desk.heading(p,'Hosted Rewards setup','Use a separate HTTPS deployment for fictional testing. Do not connect test and live modes to the same Rewards storage.')
    name,_=desk.entry(p,'Hosted Rewards HTTPS URL',desk.cfg('hosted_rewards_host'))
    key,_=desk.entry(p,'Private Rewards connection key',desk.cfg('hosted_rewards_key'),secret=True)
    ttk.Label(p,text='Only registered paid receipts get an online QR. The billing database stays here. Existing local stamp balances do not move automatically.',wraplength=605).pack(anchor='w',pady=8)
    def connect():
        c=Client(name.get(),key.get())
        old=desk.cfg('hosted_rewards_host')
        if desk.one('SELECT 1 FROM hosted_receipt_attempts LIMIT 1') and (old!=c.base or desk.cfg('hosted_rewards_key')!=c.key):
            raise st.Problem('This business has online receipt history. Keep its existing connection.')
        if not messagebox.askyesno('Connect hosted Rewards','Publish this business card design and Rewards rules to the given HTTPS server? No local billing records will be uploaded.',parent=w):return
        with closing(desk.db()) as db:data=dict(db.execute('SELECT key,value FROM settings'))
        c.publish(data,test=desk.test)
        desk.stop()
        with closing(desk.db()) as db,st.tx(db):
            db.executemany('INSERT OR REPLACE INTO settings VALUES(?,?)',(('hosted_rewards_host',c.base),('hosted_rewards_key',c.key)))
            st.audit(db,int(time.time()),desk.user,'connected hosted Rewards')
        name.set(c.base)
        messagebox.showinfo('Connected','Register an eligible receipt online, then scan it on mobile data with the Windows app closed.',parent=w)
    def sync():
        if not desk.cfg('hosted_rewards_host'):raise st.Problem('Connect hosted Rewards first.')
        with closing(desk.db()) as db:data=dict(db.execute('SELECT key,value FROM settings'))
        client(desk).publish(data,test=desk.test)
        messagebox.showinfo('Published','Saved owner design and rules are now available on the Rewards host for new cards.',parent=w)
    ttk.Button(p,text='Connect and publish…',command=connect).pack(anchor='w')
    ttk.Button(p,text='Publish saved card design and rules',command=sync).pack(anchor='w',pady=5)
def customer(desk):
    if not desk.cfg('hosted_rewards_host'):raise st.Problem('Connect hosted Rewards first.')
    w=tk.Toplevel(desk.root);w.title('Hosted customer rewards');w.transient(desk.root)
    p=ttk.Frame(w,padding=15);p.pack(fill='both',expand=True)
    desk.heading(p,'Hosted customer rewards','Look up an online card at the counter. Local card history is separate.')
    number,_=desk.entry(p,'Customer mobile', '')
    gift=tk.StringVar();details=tk.StringVar()
    pick=ttk.Combobox(p,textvariable=gift,state='readonly');pick.pack(anchor='w')
    ttk.Label(p,textvariable=details).pack(anchor='w',pady=4)
    snapshot={}
    def lookup():
        ph=st.phone(number.get())
        live=client(desk).status(ph)
        snapshot.clear();snapshot.update(mobile=ph,gifts={str(g['cycle']):g['cap'] for g in live['gifts']})
        pick['values']=tuple(snapshot['gifts']);gift.set(next(iter(snapshot['gifts']),''))
        details.set(f"{live['claimed_visits']} qualifying visits · {len(snapshot['gifts'])} gifts ready")
    def redeem():
        ph=st.phone(number.get());cycle=gift.get()
        if ph!=snapshot.get('mobile') or cycle not in snapshot.get('gifts',{}):raise st.Problem('Look up the card and select an earned gift.')
        cap=snapshot['gifts'][cycle]
        value=simpledialog.askstring('Gift value',f'Garment retail value in rupees (limit ₹{cap/100:,.2f}):',parent=w)
        if value is None:return
        if messagebox.askyesno('Redeem gift','Has the garment been given to the customer?',parent=w):
            if not client(desk).redeem(ph,int(cycle),st.price(value)):raise st.Problem('Redemption was not confirmed.')
            lookup()
    ttk.Button(p,text='Find online card',command=lookup).pack(anchor='w')
    ttk.Button(p,text='Redeem selected gift',command=redeem).pack(anchor='w',pady=4)
