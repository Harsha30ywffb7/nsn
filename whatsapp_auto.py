"""Owner-controlled Meta WhatsApp Cloud API reminder outbox (stdlib).

Configuration and API token are session-only. Nothing connects on app start.
No provider response body, message text, or token is written to logs.
"""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError
import json
import os
import queue
import re
import sqlite3
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
import pos
import store as st

Problem=pos.Problem
GRAPH="https://graph.facebook.com"
DAY=86400
SENDER_GAP=45
KINDS=("payment","service","reward_progress","reward_gift")
IST=timezone(timedelta(hours=5,minutes=30))

@dataclass(frozen=True)
class Settings:
    phone_id: str
    version: str
    language: str
    names: dict
    daily_limit: int=10

def configure(phone_id,version,language,names,daily_limit=10):
    if not re.fullmatch(r"[0-9]{5,32}",phone_id):
        raise Problem("Enter the Meta phone number ID, not the WhatsApp number.")
    if not re.fullmatch(r"v[1-9][0-9]{0,2}\.0",version):
        raise Problem("Enter the Graph API version from your Meta console, e.g. v27.0.")
    if not re.fullmatch(r"[a-z]{2,3}(?:_[A-Z]{2})?",language):
        raise Problem("Enter your approved template language code, e.g. en_US.")
    if set(names)-set(KINDS):raise Problem("Unsupported template purpose.")
    names={k:v.strip() for k,v in names.items() if v.strip()}
    if not names or any(not re.fullmatch(r"[a-z0-9_]{1,100}",v) for v in names.values()) or len(set(names.values()))!=len(names):
        raise Problem("Enter a different exact approved template name for each selected purpose.")
    return Settings(phone_id,version,language,names,pos._num(daily_limit,"daily reminder limit",1,25))

def init(db):
    db.executescript("""
      CREATE TABLE IF NOT EXISTS wa_outbox(
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('payment','service','reward_progress','reward_gift')),
        ref TEXT NOT NULL, phone TEXT NOT NULL, due INTEGER NOT NULL, created INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN('pending','sending','accepted','uncertain','rejected','skipped')),
        attempt_at INTEGER, done_at INTEGER, status TEXT NOT NULL DEFAULT '', provider_id TEXT NOT NULL DEFAULT ''
      );
      CREATE UNIQUE INDEX IF NOT EXISTS wa_outbox_one_source ON wa_outbox(
        CASE WHEN kind IN ('reward_progress','reward_gift') THEN 'reward' ELSE kind END,ref);
      CREATE INDEX IF NOT EXISTS wa_outbox_state ON wa_outbox(state,due,id);
      CREATE INDEX IF NOT EXISTS wa_outbox_attempts ON wa_outbox(attempt_at,phone);
    """)

def _has_consent(db,phone,purpose):
    row=db.execute("SELECT allowed FROM ops_message_consent WHERE phone=? AND purpose=?",(phone,purpose)).fetchone()
    return bool(row and row[0])

def _currency(amount):
    return f"INR {amount//100:,}.{amount%100:02d}"

def _date(ts):
    return datetime.fromtimestamp(ts,IST).strftime("%d %b %Y")

def _current(db,kind,ref,now):
    if kind=="payment":
        r=db.execute("SELECT due FROM ops_bill_reminders WHERE bill=?",(ref,)).fetchone()
        if not r or not 0<=now-r["due"]<DAY:return
        try: sale=pos.get_sale(db,ref)
        except pos.Problem:return
        p=sale["phone"]
        if p and sale["balance"]>0 and _has_consent(db,p,"payment"):
            return p,[ref,_currency(sale["balance"])],r["due"]
    elif kind=="service":
        r=db.execute("SELECT * FROM ops_services WHERE id=? AND done IS NULL",(ref,)).fetchone()
        if r and r["phone"] and 0<=now-r["due"]<DAY and _has_consent(db,r["phone"],"service"):
            return r["phone"],[_date(r["due"])],r["due"]
    else:
        r=db.execute("""SELECT f.* FROM followups f JOIN customers c ON c.phone=f.phone
                   WHERE f.id=? AND f.sent IS NULL AND c.consent=1""",(ref,)).fetchone()
        if not r or not 0<=now-r["created"]<DAY:return
        # Hosted choices are checked by the hosted-list flow. Never let older local
        # Rewards consent send an automatic reminder for the same online member.
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='hosted_receipt_attempts'").fetchone() and db.execute(
           "SELECT 1 FROM hosted_receipt_attempts a JOIN counter_bills b ON b.ref=a.ref WHERE b.phone=? LIMIT 1",(r["phone"],)).fetchone():
            return
        goal=st.followup_goal(db,r)
        if goal is None:return
        if int(r["step"])==goal:
            if kind=="reward_gift" and db.execute("SELECT 1 FROM rewards WHERE phone=? AND cycle=? AND redeemed IS NULL",(r["phone"],r["cycle"])).fetchone():
                return r["phone"],[_currency(st.gift_cap(db,r["phone"],r["cycle"]))],r["created"]
        elif kind=="reward_progress":
            return r["phone"],[str(r["step"]),str(goal),str(goal-r["step"])],r["created"]

def _matching(db,cfg,now):
    start=now-DAY
    for kind in cfg.names:
        if kind=="payment":
            ids=db.execute("SELECT bill FROM ops_bill_reminders WHERE due>? AND due<=? ORDER BY due,bill",(start,now))
        elif kind=="service":
            ids=db.execute("SELECT id FROM ops_services WHERE due>? AND due<=? AND done IS NULL ORDER BY due,id",(start,now))
        else:
            ids=db.execute("SELECT id FROM followups WHERE created>? AND created<=? AND sent IS NULL ORDER BY created DESC,id",(start,now))
        for ix in ids:
            ref=str(ix[0]);r=_current(db,kind,ref,now)
            if r:yield kind,ref,*r

def review(db,cfg,now):
    """Prospective counts, no database writes or API calls."""
    counts={k:0 for k in cfg.names}
    for kind,ref,p,_values,_due in _matching(db,cfg,now):
        key="reward" if kind.startswith("reward_") else kind
        row=db.execute("""SELECT state FROM wa_outbox WHERE
            (CASE WHEN kind IN ('reward_progress','reward_gift') THEN 'reward' ELSE kind END)=? AND ref=?""",
            (key,ref)).fetchone()
        if row is None or row[0]=="pending":counts[kind]+=1
    return counts

def enqueue(db,cfg,now):
    with pos.transaction(db):
        for kind,ref,phone,_values,due in _matching(db,cfg,now):
            db.execute("""INSERT OR IGNORE INTO wa_outbox(kind,ref,phone,due,created,state)
                        VALUES(?,?,?,?,?,'pending')""",(kind,ref,phone,due,now))

def list_outbox(db,limit=150):
    limit=pos._num(limit,"row limit",1,500)
    return [dict(x) for x in db.execute("SELECT * FROM wa_outbox ORDER BY id DESC LIMIT ?",(limit,))]

def manual_blocked(db,kind,ref):
    '''Use before opening a manual draft for the same reminder.'''
    key="reward" if kind.startswith("reward") else kind
    return db.execute('''SELECT 1 FROM wa_outbox WHERE
       (CASE WHEN kind IN ('reward_progress','reward_gift') THEN 'reward' ELSE kind END)=?
       AND ref=? AND state IN ('pending','sending','accepted','uncertain')''',(key,str(ref))).fetchone() is not None

def _payload(config,kind,phone,values):
    phone=pos._phone(phone)
    if not phone or kind not in config.names:raise Problem("Recipient or approved template is missing.")
    if not all(re.fullmatch(r"[A-Za-z0-9 ,./_-]{1,90}",v) for v in values):
        raise Problem("Unexpected data for an approved reminder template.")
    return {"messaging_product":"whatsapp","recipient_type":"individual","to":"91"+phone,
      "type":"template","template":{"name":config.names[kind],"language":{"code":config.language},
      "components":[{"type":"body","parameters":[{"type":"text","text":v} for v in values]}]}}

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None

class Rejected(Exception):
    def __init__(self,code):self.code=code

class UnknownSend(Exception):
    pass

def cloud_send(config,token,body):
    """Only the HTTPS Graph messages endpoint; no redirects, no raw diagnostic content."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]{8,4096}",token):
        raise Problem("Enter a valid Meta access token for this session.")
    req=Request(f"{GRAPH}/{config.version}/{config.phone_id}/messages",method="POST",
        data=json.dumps(body,separators=(",",":")).encode("utf-8"),
        headers={"Content-Type":"application/json","Authorization":"Bearer "+token})
    opener=build_opener(ProxyHandler({}),_NoRedirect())
    try:
        with opener.open(req,timeout=12) as res:
            response=json.loads(res.read(200_000))
            ident=response["messages"][0]["id"]
            if not isinstance(ident,str) or not re.fullmatch(r"wamid\.[A-Za-z0-9+/=_-]{1,480}",ident):
                raise UnknownSend()
            return ident
    except HTTPError as e:
        # Even a structural failure is terminal locally; review in Meta before any manual send.
        if 400<=e.code<500:raise Rejected(e.code) from None
        raise UnknownSend() from None
    except Exception:
        raise UnknownSend() from None

def _recover(db,now):
    db.execute("""UPDATE wa_outbox SET state='uncertain',done_at=?,status='Attempt interrupted; review with Meta'
           WHERE state='sending' AND attempt_at<=?""",(now,now-120))

def dispatch_one(db,cfg,token,now,*,active=lambda:False,transport=None,test=False):
    """Send at most one due reminder. Every attempted source is terminal; never retry.

    The active gate is false by default and must be provided by the owner session.
    Single writer reserves an eligible per-recipient slot before any network call.
    """
    if test or not active():return None
    if not re.fullmatch(r"[A-Za-z0-9_.-]{8,4096}",token):
        raise Problem("Set an access token for this owner session.")
    transport=transport or cloud_send
    enqueue(db,cfg,now)
    row=None;values=None;body=None
    with pos.transaction(db):
        _recover(db,now)
        if db.execute("SELECT COUNT(*) FROM wa_outbox WHERE attempt_at>?",(now-DAY,)).fetchone()[0]>=cfg.daily_limit:
            return None
        if db.execute("SELECT 1 FROM wa_outbox WHERE state='sending' OR attempt_at>? LIMIT 1",(now-SENDER_GAP,)).fetchone():
            return None
        # Pending can be deferred by daily recipient cap, but may not outlive the source window.
        choices=db.execute("""SELECT w.* FROM wa_outbox w WHERE w.state='pending' AND NOT EXISTS (
           SELECT 1 FROM wa_outbox prior WHERE prior.phone=w.phone AND prior.attempt_at>?)
           ORDER BY w.due,w.id""",(now-DAY,)).fetchall()
        for r in choices:
            if r["kind"] not in cfg.names:continue
            current=_current(db,r["kind"],r["ref"],now)
            if not current or current[0]!=r["phone"] or current[2]!=r["due"]:
                db.execute("UPDATE wa_outbox SET state='skipped',done_at=?,status=? WHERE id=?",
                           (now,"No longer due or consent changed",r["id"]))
                continue
            values=current[1]
            body=_payload(cfg,r["kind"],r["phone"],values)
            if not active():return None
            db.execute("UPDATE wa_outbox SET state='sending',attempt_at=? WHERE id=?",(now,r["id"]))
            row=r;break
    if row is None:return None
    state,status,provider="uncertain","No confirmation; check Meta before contacting again",""
    try:
        current=_current(db,row["kind"],row["ref"],now)
        if not active() or not current or current!=(row["phone"],values,row["due"]):
            state,status="skipped","Session stopped or reminder changed before send"
        else:
            provider=transport(cfg,token,body)
            if isinstance(provider,str) and re.fullmatch(r"wamid\.[A-Za-z0-9+/=_-]{1,480}",provider):
                state,status="accepted","Meta accepted; delivery not verified"
            else:provider=""
    except Rejected as err:
        state,status,provider="rejected",f"Meta rejected request (HTTP {int(err.code)})",""
    except Exception:
        pass
    with pos.transaction(db):
        db.execute("""UPDATE wa_outbox SET state=?,done_at=?,status=?,provider_id=?
            WHERE id=? AND state='sending'""",(state,now,status,provider,row["id"]))
        if state=="accepted" and row["kind"].startswith("reward_"):
            db.execute("UPDATE followups SET sent=? WHERE id=? AND sent IS NULL",(now,row["ref"]))
    return state

class Session:
    def __init__(self,desk,cfg,token):
        self.desk=desk;self.cfg=cfg;self.token=token
        self.path=str(desk.path);self.user=desk.user
        self.halt=threading.Event();self.results=queue.SimpleQueue()
        self.status="Active; checking eligible reminders…"

    def stop(self,reason="Stopped. Nothing else will start sending."):
        self.halt.set();self.token="";self.status=reason

    def _same_owner(self):
        return (self.desk.role=="owner" and self.desk.user==self.user
                and str(self.desk.path)==self.path and not self.desk.test)

    def tick(self):
        if self.halt.is_set():return
        if not self._same_owner():
            self.stop("Paused because the owner, shop, or mode changed.");return
        if not self.token:
            self.stop("No session token.");return
        token=self.token
        def work():
            try:
                with closing(sqlite3.connect(self.path,timeout=4,isolation_level=None)) as db:
                    db.row_factory=sqlite3.Row
                    db.execute("PRAGMA foreign_keys=ON")
                    result=dispatch_one(db,self.cfg,token,int(time.time()),
                         active=lambda:not self.halt.is_set() and self._same_owner())
            except Exception:result="local_error"
            self.results.put(result)
        threading.Thread(target=work,daemon=True).start()
        self.desk.root.after(250,self.poll)

    def poll(self):
        if self.halt.is_set():return
        if not self._same_owner():
            self.stop("Paused because the owner, shop, or mode changed.");return
        try: result=self.results.get_nowait()
        except queue.Empty:
            self.desk.root.after(250,self.poll);return
        if result in {"rejected","uncertain","local_error"}:
            self.stop("Paused after a send or local error. Review the outbox before restarting.");return
        self.status=("Meta accepted a reminder; delivery not verified." if result=="accepted"
          else "Active. No eligible reminder sent on the last check.")
        self.desk.root.after(SENDER_GAP*1000,self.tick)

def stop(desk):
    current=getattr(desk,"wa_auto_session",None)
    if current:current.stop()

def show(self,pane):
    if self.role!="owner":raise Problem("Owner access is required.")
    self.heading(pane,"WhatsApp automation","Optional paid Meta Cloud API • Off until activated by the owner • No sends in Wi-Fi Test.")
    form=ttk.Frame(pane);form.pack(fill="x",pady=(0,4))
    form.columnconfigure(1,weight=1);form.columnconfigure(3,weight=1)
    previous=getattr(self,"wa_ui_settings",None)
    if previous and previous[0]==str(self.path):prev=previous[1]
    else:prev=None
    def field(row,col,title,value="",mask=False):
        var=tk.StringVar(value=value)
        ttk.Label(form,text=title).grid(row=row,column=col,sticky="w",padx=(3,6),pady=2)
        entry=ttk.Entry(form,textvariable=var,show="•" if mask else "")
        entry.grid(row=row,column=col+1,sticky="ew",padx=(0,10),pady=2)
        return var
    pid=field(0,0,"Meta phone number ID",prev.phone_id if prev else "")
    ver=field(0,2,"Graph API version",prev.version if prev else "")
    lan=field(1,0,"Template language",prev.language if prev else "en_US")
    rate=field(1,2,"Daily attempt limit",str(prev.daily_limit) if prev else "10")
    pa=field(2,0,"Payment template",prev.names.get("payment","") if prev else "")
    sv=field(2,2,"Service template",prev.names.get("service","") if prev else "")
    pr=field(3,0,"Reward progress template",prev.names.get("reward_progress","") if prev else "")
    gi=field(3,2,"Reward gift template",prev.names.get("reward_gift","") if prev else "")
    pw=field(4,0,"Session token (or env)",mask=True)
    ttk.Label(form,text="Names must match Meta-approved positional templates. Blank = off.").grid(row=4,column=2,columnspan=2,sticky="w")
    msg=tk.StringVar(value="No automatic sending enabled.")
    ttk.Label(pane,textvariable=msg,wraplength=680).pack(anchor="w",pady=(3,3))
    note=tk.BooleanVar(value=False)
    ttk.Checkbutton(pane,variable=note,text="I verified purpose, parameter order, language and fees in Meta").pack(anchor="w",pady=(2,4))
    controls=ttk.Frame(pane);controls.pack(fill="x")
    table=self.table(pane,("Purpose","Reference","Mobile","State","Last result"),(100,100,70,105,300))
    def settings_in():
        try: n=int(rate.get())
        except ValueError:raise Problem("Use a whole-number daily limit, 1–25.") from None
        return configure(pid.get().strip(),ver.get().strip(),lan.get().strip(),
                        dict(zip(KINDS,(pa.get(),sv.get(),pr.get(),gi.get()))),n)
    def refresh():
        if not pane.winfo_exists():return
        existing=getattr(self,"wa_auto_session",None)
        if existing and existing.path==str(self.path):msg.set(existing.status)
        with closing(self.db()) as db: rows=list_outbox(db)
        table.delete(*table.get_children())
        for r in rows:
            table.insert("","end",values=(r["kind"].replace("_"," "),r["ref"],"••••"+r["phone"][-4:],
                      r["state"],r["status"]))
    def preview():
        cfg=settings_in()
        with closing(self.db()) as db:counts=review(db,cfg,int(time.time()))
        messagebox.showinfo("No messages sent",
            "Potential reminders from the past 24 hours, before recipient and send limits:\n"+
            "\n".join(f"{k.replace('_',' ')}: {n}" for k,n in counts.items()),parent=self.root)
    def start():
        if self.test:raise Problem("Automatic sends are disabled in Wi-Fi Test.")
        if self.role!="owner":raise Problem("Owner access is required.")
        prev_session=getattr(self,"wa_auto_session",None)
        if prev_session and not prev_session.halt.is_set():raise Problem("Stop the active owner session first.")
        cfg=settings_in()
        if not note.get():raise Problem("Verify the Meta templates, consent and fees first.")
        token=pw.get().strip() or os.environ.get("NSN_WHATSAPP_TOKEN","").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]{8,4096}",token):raise Problem("Enter a Meta access token or provide NSN_WHATSAPP_TOKEN for this session.")
        with closing(self.db()) as db: counts=review(db,cfg,int(time.time()))
        if not messagebox.askyesno("Start paid Meta sends?",
            f"Authorize actual WhatsApp reminders while this owner session stays open? "
            f"There are {sum(counts.values())} current candidates; future eligible reminders may also send. "
            f"At most {cfg.daily_limit} attempts per 24 hours. Meta may charge. Nothing retries automatically.",
            parent=self.root):return
        pw.set("")
        self.wa_ui_settings=(str(self.path),cfg)
        self.wa_auto_session=Session(self,cfg,token);self.wa_auto_session.tick();refresh()
    def halt():stop(self);refresh()
    for title,fn in (("Preview counts",preview),("Start automatic sends…",start),("Stop",halt),("Refresh outbox",refresh)):
        ttk.Button(controls,text=title,command=fn).pack(side="left",padx=4)
    def watch():
        if pane.winfo_exists():
            active_session=getattr(self,"wa_auto_session",None)
            if active_session and active_session.path==str(self.path):msg.set(active_session.status)
            pane.after(1250,watch)
    refresh();watch()
