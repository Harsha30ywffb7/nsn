"""Read-only hosted preference sync and owner list; phone matching happens only on this counter."""
from contextlib import closing
import queue,re,sqlite3,threading,webbrowser
from urllib.parse import quote
import tkinter as tk
from tkinter import ttk,messagebox
import hosted_client
import store as st

ALIAS=re.compile(r'[a-f0-9]{64}')
FEED=re.compile(r'[a-f0-9]{32}')

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hosted_wa_cursor (
       host TEXT PRIMARY KEY, feed TEXT NOT NULL, seq INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hosted_wa_cache (
       host TEXT NOT NULL, member TEXT NOT NULL, allowed INTEGER NOT NULL, changed INTEGER NOT NULL, seq INTEGER NOT NULL,
       PRIMARY KEY(host,member))""")

def refresh(path,client,max_pages=30):
    with closing(sqlite3.connect(path,timeout=8,isolation_level=None)) as db:
        init(db)
        base=client.base
        feed,seq=db.execute("SELECT feed,seq FROM hosted_wa_cursor WHERE host=?",(base,)).fetchone() or ('',0)
        restarted=False
        for _ in range(max_pages):
            page=client.optins(seq,feed)
            epoch=page.get('feed_id','')
            if not isinstance(epoch,str) or not FEED.fullmatch(epoch):
                raise st.Problem('Upgrade the hosted Rewards server to refresh WhatsApp preferences.')
            if page.get('reset'):
                if restarted:raise st.Problem('Preferences changed during refresh; please try again.')
                with st.tx(db):
                    db.execute('DELETE FROM hosted_wa_cache WHERE host=?',(base,))
                    db.execute('DELETE FROM hosted_wa_cursor WHERE host=?',(base,))
                restarted=True;feed=epoch;seq=0;continue
            entries=page.get('events');more=page.get('more')
            if (feed and epoch!=feed) or not isinstance(entries,list) or len(entries)>100 or type(more)!=bool or (more and not entries):
                raise st.Problem('The hosted server returned an invalid Preferences page.')
            data=[]
            for event in entries:
                if not isinstance(event,dict):raise st.Problem('Not a valid preference event.')
                n=event.get('seq');alias=event.get('member');on=event.get('allowed');ts=event.get('updated')
                if (type(n)!=int or not seq<n<=2**53-1 or not isinstance(alias,str) or not ALIAS.fullmatch(alias)
                   or type(on)!=int or on not in (0,1) or type(ts)!=int or not 0<ts<4102444800):
                    raise st.Problem('Not a valid preference event.')
                seq=n
                data.append((base,alias,on,ts,n))
            with st.tx(db):
                db.executemany("""INSERT INTO hosted_wa_cache VALUES(?,?,?,?,?) ON CONFLICT(host,member) DO UPDATE SET
                   allowed=excluded.allowed,changed=excluded.changed,seq=excluded.seq WHERE excluded.seq>hosted_wa_cache.seq""",data)
                db.execute("""INSERT INTO hosted_wa_cursor VALUES(?,?,?) ON CONFLICT(host) DO UPDATE SET
                   feed=excluded.feed,seq=excluded.seq WHERE excluded.seq>=hosted_wa_cursor.seq""",(base,epoch,seq))
            feed=epoch
            if not more:return False
        return True

def rows(db,client=None):
    # Leave raw phone numbers in the local database; the hosted feed contains only its opaque member IDs.
    output={row[0]:(row[1],row[0],'Local Rewards','—') for row in db.execute("SELECT phone,name FROM customers WHERE consent=1")}
    if client:
        subscribed={r[0]:(bool(r[1]),r[2]) for r in db.execute("SELECT member,allowed,changed FROM hosted_wa_cache WHERE host=?",(client.base,))}
        for ph,name in db.execute("""SELECT b.phone,coalesce(c.name,'Online member')
              FROM hosted_receipt_attempts a JOIN counter_bills b ON b.ref=a.ref
              LEFT JOIN customers c ON c.phone=b.phone WHERE b.phone IS NOT NULL GROUP BY b.phone"""):
            alias=client.member(ph)
            # Do not fall back to a possible older local 'yes' for an online member.
            output.pop(ph,None)
            on,when=subscribed.get(alias,(False,None))
            if on:output[ph]=(name,ph,'Hosted Rewards',st.local(when))
    return sorted(output.values(),key=lambda row:(row[0].lower(),row[1]))

def show(desk,p):
    desk.heading(p,'WhatsApp Rewards list','Only customers who confirmed Rewards reminders. This is not a contacts or marketing list.')
    controls=ttk.Frame(p);controls.pack(fill='x')
    status=tk.StringVar(value='No messages are sent from this list.')
    ttk.Label(p,textvariable=status,wraplength=780).pack(anchor='w',pady=5)
    table=desk.table(p,('Customer','Mobile','Consent source','Last change'),(192,130,150,220))
    mapping={}
    base=desk.cfg('hosted_rewards_host')
    client=hosted_client.Client(base,desk.cfg('hosted_rewards_key')) if base else None
    path=desk.path;user=desk.user
    inflight=[False]
    def render():
        if not p.winfo_exists():return
        table.delete(*table.get_children());mapping.clear()
        with closing(desk.db()) as db:values=rows(db,client)
        for name,phone,source,when in values:
            mapping[phone]=source
            table.insert('','end',iid=phone,values=(name,'+91 '+phone,source,when))
    def work(fn,done):
        results=queue.SimpleQueue()
        def task():
            try:results.put((fn(),None))
            except Exception:results.put((None,'Could not reach the hosted service. Check the connection and try again.'))
        def poll():
            if not p.winfo_exists() or desk.path!=path or desk.user!=user:return
            try:val,err=results.get_nowait()
            except queue.Empty:desk.root.after(100,poll);return
            done(val,err)
        threading.Thread(target=task,daemon=True).start();desk.root.after(100,poll)
    def sync():
        if not client:
            render();status.set('Local Rewards opt-ins only. Hosted Rewards is not connected.');return
        if inflight[0]:return
        inflight[0]=True;status.set('Checking hosted WhatsApp preferences…')
        def done(more,error):
            inflight[0]=False;render()
            status.set(error or ('Refresh again for the rest of the list.' if more else 'Preferences are up to date. Nothing was sent.'))
        work(lambda:refresh(path,client),done)
    def open_chat():
        if desk.test:raise st.Problem('WhatsApp chat is disabled in Test mode.')
        if not table.selection():raise st.Problem('Select a customer first.')
        phone=table.selection()[0]
        def proceed(allowed,error):
            if not allowed:
                status.set(error or 'This customer has turned off WhatsApp Rewards reminders.')
                sync();return
            if messagebox.askyesno('Open WhatsApp chat','Open this customer’s chat for a Rewards reminder? Nothing is sent automatically.',parent=desk.root):
                webbrowser.open('https://wa.me/91'+quote(phone,safe=''))
        if mapping.get(phone)=='Hosted Rewards' and client:
            status.set('Checking that this opt-in is still active…')
            work(lambda:client.active_optin(phone),proceed)
        else:
            with closing(desk.db()) as db:r=db.execute("SELECT consent FROM customers WHERE phone=?",(phone,)).fetchone()
            proceed(bool(r and r[0]),None)
    ttk.Button(controls,text='Refresh WhatsApp list',command=sync).pack(side='left')
    ttk.Button(controls,text='Open selected WhatsApp chat…',command=open_chat).pack(side='left',padx=6)
    render();sync()
