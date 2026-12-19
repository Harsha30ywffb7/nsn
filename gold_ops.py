"""Local owner reminders, privacy-preserving drafts, alerts and CA review.

External messages are never sent here. CA exports are not filing documents.
"""
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import quote
import csv
import time
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
import pos

Problem=pos.Problem
IST=timezone(timedelta(hours=5,minutes=30))

def init(db):
    db.executescript("""
      CREATE TABLE IF NOT EXISTS ops_services(
        id INTEGER PRIMARY KEY, note TEXT NOT NULL, phone TEXT, due INTEGER NOT NULL,
        created INTEGER NOT NULL, actor TEXT NOT NULL, done INTEGER
      );
      CREATE TABLE IF NOT EXISTS ops_bill_reminders(
        bill TEXT PRIMARY KEY REFERENCES pos_sales(ref), due INTEGER NOT NULL, note TEXT NOT NULL,
        updated INTEGER NOT NULL, actor TEXT NOT NULL
      );
      CREATE TABLE IF NOT EXISTS ops_message_consent(
        phone TEXT NOT NULL, purpose TEXT NOT NULL CHECK(purpose IN('payment','service')),
        allowed INTEGER NOT NULL CHECK(allowed IN(0,1)), updated INTEGER NOT NULL, actor TEXT NOT NULL,
        PRIMARY KEY(phone,purpose)
      );
      CREATE TABLE IF NOT EXISTS ops_tax_review(
        id INTEGER PRIMARY KEY,bill TEXT NOT NULL REFERENCES pos_sales(ref),kind TEXT NOT NULL,
        amount INTEGER NOT NULL CHECK(amount>=0),memo TEXT NOT NULL,actor TEXT NOT NULL,created INTEGER NOT NULL
      );
    """)

def now():return int(time.time())

def due_date(text):
    try:return int(datetime.strptime(text,"%Y-%m-%d").replace(tzinfo=IST).timestamp())
    except (ValueError, TypeError):
        raise Problem("Enter a valid date as YYYY-MM-DD.") from None

def date_text(ts):
    return datetime.fromtimestamp(ts,IST).strftime("%d %b %Y")

def _today():return datetime.now(IST).strftime("%Y-%m-%d")

def _money(amount):return f"₹{amount/100:,.2f}"

def record_service(db,note,phone,due,actor,ts):
    args=(pos._txt(note,140,"service reminder",True),pos._phone(phone),
          pos._num(due,"due date"),pos._num(ts,"time"),pos._actor(actor))
    with pos.transaction(db):
        i=db.execute("INSERT INTO ops_services(note,phone,due,created,actor) VALUES(?,?,?,?,?)",args).lastrowid
        pos._audit(db,"service reminder",str(i),args[-1],ts)
    return i

def complete_service(db,i,actor,ts):
    pos._num(i,"service reminder",1);pos._actor(actor);pos._num(ts,"time")
    with pos.transaction(db):
        changed=db.execute("UPDATE ops_services SET done=? WHERE id=? AND done IS NULL",(ts,i)).rowcount
        if changed:pos._audit(db,"service completed",str(i),actor,ts)
        return bool(changed)

def schedule_bill(db,bill,due,note,actor,ts):
    bill=pos._ref(bill,"bill reference");due=pos._num(due,"due date")
    note=pos._txt(note,200,"payment reminder note");actor=pos._actor(actor);pos._num(ts,"time")
    with pos.transaction(db):
        if not pos.get_sale(db,bill)["balance"]:
            raise Problem("That bill has no outstanding balance.")
        db.execute("""INSERT INTO ops_bill_reminders VALUES(?,?,?,?,?)
           ON CONFLICT(bill) DO UPDATE SET due=excluded.due,note=excluded.note,updated=excluded.updated,
                 actor=excluded.actor""",(bill,due,note,ts,actor))
        pos._audit(db,"payment reminder scheduled",bill,actor,ts)

def reminders(db,ts,limit=300):
    pos._num(ts,"time");pos._num(limit,"results limit",1,5000)
    out=[]
    rows=db.execute("""SELECT s.ref,s.phone,r.due,r.note,s.ts,
         s.net-COALESCE((SELECT SUM(p.amount) FROM pos_payments p WHERE p.sale_ref=s.ref),0)
              -COALESCE((SELECT SUM(n.net-n.refund) FROM pos_returns n WHERE n.sale_ref=s.ref),0) balance
       FROM pos_sales s LEFT JOIN ops_bill_reminders r ON r.bill=s.ref
       ORDER BY COALESCE(r.due,s.ts),s.ref""")
    for x in rows:
        if x["balance"]>0:
            out.append(dict(kind="payment",key=x["ref"],phone=x["phone"],due=x["due"],
                            note=x["note"] or "",amount=x["balance"]))
    for x in db.execute("SELECT * FROM ops_services WHERE done IS NULL ORDER BY due,id"):
        out.append(dict(kind="service",key=str(x["id"]),phone=x["phone"],due=x["due"],
                        note=x["note"],amount=None))
    return [dict(x,state="No due date" if x["due"] is None else
                  ("Due" if x["due"]<=ts else "Scheduled")) for x in
            sorted(out,key=lambda x:(x["due"] is None,x["due"] or 0,x["key"]))[:limit]]

def record_consent(db,phone,purpose,allowed,actor,ts):
    phone=pos._phone(phone)
    if not phone or purpose not in ("payment","service") or type(allowed) is not bool:
        raise Problem("Choose a valid mobile number and message purpose.")
    actor=pos._actor(actor);pos._num(ts,"time")
    with pos.transaction(db):
        db.execute("""INSERT INTO ops_message_consent VALUES(?,?,?,?,?)
          ON CONFLICT(phone,purpose) DO UPDATE SET allowed=excluded.allowed,updated=excluded.updated,actor=excluded.actor""",
          (phone,purpose,int(allowed),ts,actor))
        # The audit note records the purpose without spreading contact data.
        pos._audit(db,"reminder consent","OPT-IN" if allowed else "OPT-OUT",actor,ts,purpose)

def whatsapp_draft(db,kind,key,*,test=False):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='wa_outbox'").fetchone():
        claimed=db.execute("SELECT 1 FROM wa_outbox WHERE kind=? AND ref=? AND state IN ('pending','sending','accepted','uncertain')",
                           (kind,str(key))).fetchone()
        if claimed:raise Problem("This reminder is already in the Auto WhatsApp outbox. Check it there before sending manually.")
    if test: raise Problem("External messaging is disabled in Wi-Fi test mode.")
    if kind=="payment":
        sale=pos.get_sale(db,key); phone=sale["phone"]
        if sale["balance"]<=0:raise Problem("The bill is already settled.")
        msg=f"Hello, this is NSN Textiles and Collections. Bill {sale['ref']} has a balance of {_money(sale['balance'])}. Please contact the shop if you have questions."
    elif kind=="service":
        try:i=int(key)
        except (ValueError, TypeError): raise Problem("Choose a valid reminder.") from None
        item=db.execute("SELECT * FROM ops_services WHERE id=? AND done IS NULL",(i,)).fetchone()
        if not item:raise Problem("This service reminder is not open.")
        phone=item["phone"]
        msg=f"Hello, this is NSN Textiles and Collections. Please contact us about the service reminder due {date_text(item['due'])}."
    else:raise Problem("Choose a reminder.")
    if not phone:raise Problem("No mobile number was recorded.")
    consent=db.execute("SELECT allowed FROM ops_message_consent WHERE phone=? AND purpose=?",(phone,kind)).fetchone()
    if not consent or not consent[0]:
        raise Problem("Specific WhatsApp permission for this reminder has not been recorded.")
    return "https://wa.me/91"+phone+"?text="+quote(msg,safe="")

def tax_memo(db,bill,kind,amount,memo,actor,ts):
    bill=pos._ref(bill,"bill reference");kind=pos._txt(kind,10,"tax type",True).upper()
    if kind not in {"TDS","TCS"}:raise Problem("Choose TDS or TCS.")
    amount=pos._num(amount,"review amount")
    memo=pos._txt(memo,250,"reason for review",True);actor=pos._actor(actor);pos._num(ts,"time")
    with pos.transaction(db):
        pos.get_sale(db,bill)
        i=db.execute("INSERT INTO ops_tax_review(bill,kind,amount,memo,actor,created) VALUES(?,?,?,?,?,?)",
                     (bill,kind,amount,memo,actor,ts)).lastrowid
        pos._audit(db,"tax review memo",bill,actor,ts,kind)
    return i

def alerts(db,limit=250):
    pos._num(limit,"results limit",1,5000)
    return [dict(r) for r in db.execute("SELECT * FROM pos_audit ORDER BY id DESC LIMIT ?",(limit,))]

def _sheet(value):
    if not isinstance(value,str):return value
    return "'"+value if value.lstrip().startswith(("=","+","-","@")) else value

def export_ca_draft(db,destination,start,end,*,eway=False):
    """No personally identifying customer fields, no official schema or government submission."""
    pos._num(start,"start date");pos._num(end,"end date",start+1)
    with open(Path(destination),"w",encoding="utf-8-sig",newline="") as out:
        w=csv.writer(out)
        w.writerow(["NSN INTERNAL REVIEW ONLY — NOT AN OFFICIAL E-WAY BILL OR TAX RETURN"])
        w.writerow(["Bill","Bill date IST","SKU","Item","Qty","Unit","Billed line value INR","Current balance INR",
                    "Return total INR","Review type","Review amount INR","Review notes"])
        bills=db.execute("SELECT ref FROM pos_sales WHERE ts>=? AND ts<? ORDER BY ts,ref",(start,end)).fetchall()
        for ref, in bills:
            sale=pos.get_sale(db,ref)
            for line in sale["lines"]:
                w.writerow([_sheet(ref),date_text(sale["ts"]),_sheet(line["sku"]),_sheet(line["name"]),line["qty"],
                            _sheet(line["unit"]),f'{line["net"]/100:.2f}',f'{sale["balance"]/100:.2f}',
                            f'{sale["returned_net"]/100:.2f}',"E-way review" if eway else "Invoice","",""])
            if not eway:
                for x in db.execute("SELECT * FROM ops_tax_review WHERE bill=? ORDER BY id",(ref,)):
                    w.writerow([_sheet(ref),date_text(sale["ts"]),"","","","","","","",
                                _sheet(x["kind"]),f'{x["amount"]/100:.2f}',_sheet(x["memo"])])
    return len(bills)

def show(self,pane):
    if self.role!="owner":raise Problem("Owner access is required.")
    self.heading(pane,"Owner operations","Local reminders, business activity and accountant review. No automatic sends or filings.")
    tabs=ttk.Notebook(pane);tabs.pack(fill="both",expand=True)
    r,a,t=[ttk.Frame(tabs,padding=8) for _ in range(3)]
    for p,name in ((r,"Reminders"),(a,"Transaction alerts"),(t,"Tax / CA draft")):tabs.add(p,text=name)
    def ask(title,label,initial=""):
        return simpledialog.askstring(title,label,initialvalue=initial,parent=self.root)
    def load(fn,*args,**kwargs):
        with closing(self.db()) as db:return fn(db,*args,**kwargs)
    def bar(p):
        x=ttk.Frame(p);x.pack(fill="x",pady=4);return x
    def buttons(p,entries):
        for name,fn in entries:ttk.Button(p,text=name,command=fn).pack(side="left",padx=3)
    def fill(table,rows):
        table.delete(*table.get_children())
        for values in rows:table.insert("","end",values=values)
    def selected(table):
        s=table.selection()
        if not s:raise Problem("Select a row first.")
        return table.item(s[0],"values")
    rb=bar(r);ra=bar(r)
    rt=self.table(r,("Type","Bill / ID","Date","Status","Detail"),(75,120,95,100,320))
    def refresh_reminders():
        fill(rt,[(x["kind"],x["key"],date_text(x["due"]) if x["due"] is not None else "—",x["state"],
              (_money(x["amount"])+" due. " if x["amount"] is not None else "")+x["note"])
              for x in load(reminders,now())])
    def service():
        msg=ask("New service reminder","Short private reminder:")
        if not msg:return
        day=ask("New service reminder","Due date (YYYY-MM-DD)",_today())
        if not day:return
        phone=ask("New service reminder","Mobile (optional):")
        if phone is None:return
        load(record_service,msg,phone,due_date(day),self.user,now());refresh_reminders()
    def set_due():
        kind,ref,*_=selected(rt)
        if kind!="payment":raise Problem("Select a payment reminder.")
        day=ask("Payment reminder","Due date (YYYY-MM-DD)",_today())
        if not day:return
        msg=ask("Payment reminder","Private note (optional):")
        if msg is None:return
        load(schedule_bill,ref,due_date(day),msg,self.user,now());refresh_reminders()
    def done():
        kind,key,*_=selected(rt)
        if kind!="service":raise Problem("A payment reminder clears automatically when paid.")
        load(complete_service,int(key),self.user,now());refresh_reminders()
    def consent(allow):
        phone=ask("WhatsApp consent","Customer mobile number:")
        if not phone:return
        purpose=ask("WhatsApp consent","Purpose: payment or service","payment")
        if purpose not in ("payment","service"):raise Problem("Enter payment or service.")
        question=(f"Did the customer specifically agree to WhatsApp {purpose} reminders?" if allow
                  else f"Stop WhatsApp {purpose} reminders for this customer?")
        if messagebox.askyesno("Confirm",question,parent=self.root):
            load(record_consent,phone,purpose,allow,self.user,now())
    def draft():
        kind,key,*_=selected(rt)
        url=load(whatsapp_draft,kind,key,test=self.test)
        if messagebox.askyesno("Open WhatsApp draft","Open on WhatsApp? Nothing sends until you press Send there.",parent=self.root):
            webbrowser.open(url)
    buttons(rb,(("New service reminder",service),("Set payment due date",set_due),
                ("Complete service",done),("Refresh",refresh_reminders)))
    buttons(ra,(("Record opt-in",lambda:consent(True)),("Record opt-out",lambda:consent(False)),
                ("Open WhatsApp draft…",draft)))
    ab=bar(a)
    at=self.table(a,("Time IST","Change","Ref","Operator","Details"),(138,145,105,90,205))
    def refresh_alerts():
        fill(at,[(datetime.fromtimestamp(x["ts"],IST).strftime("%d %b %H:%M"),x["action"],
                  x["ref"],x["actor"],x["details"]) for x in load(alerts)])
    buttons(ab,(("Refresh transaction activity",refresh_alerts),))
    tb=bar(t);ttk.Label(t,text="Internal review only. These notes do not change invoices or file tax forms.",
                         wraplength=650).pack(pady=4,anchor="w")
    memo_table=self.table(t,("Bill","Type","Review amount","Notes","Operator"),(90,65,110,310,80))
    def refresh_tax():
        def entries(db):return [tuple(x) for x in db.execute("SELECT bill,kind,amount,memo,actor FROM ops_tax_review ORDER BY id DESC LIMIT 250")]
        fill(memo_table,[(a,b,_money(k),d,f) for a,b,k,d,f in load(entries)])
    def memo():
        ref=ask("Tax review note","Bill reference:")
        if not ref:return
        kind=ask("Tax review note","Type: TDS or TCS","TDS")
        if not kind:return
        amount=simpledialog.askinteger("Tax review note","Review amount in paise (₹1 = 100):",
                                       minvalue=0,parent=self.root)
        if amount is None:return
        reason=ask("Tax review note","Reason or accountant instructions:")
        if not reason:return
        load(tax_memo,ref,kind,amount,reason,self.user,now());refresh_tax()
    def export(eway):
        start=ask("Local draft export","Start date (YYYY-MM-DD)",_today())
        if not start:return
        end=ask("Local draft export","End date (inclusive, YYYY-MM-DD)",_today())
        if not end:return
        date1,date2=due_date(start),due_date(end)+86400
        target=filedialog.asksaveasfilename(parent=self.root,defaultextension=".csv",
           initialfile="NSN-E-WAY-REVIEW-DRAFT.csv" if eway else "NSN-CA-REVIEW-DRAFT.csv")
        if target:
            n=load(export_ca_draft,target,date1,date2,eway=eway)
            messagebox.showinfo("Draft saved",f"{n} bills exported. Nothing was filed.",parent=self.root)
    buttons(tb,(("Add TDS/TCS review",memo),("Export CA draft…",lambda:export(False)),
                ("Export E-way review draft…",lambda:export(True))))
    refresh_reminders();refresh_alerts();refresh_tax()
