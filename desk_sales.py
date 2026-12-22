import json, os, secrets, time
from contextlib import closing
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, simpledialog, messagebox
from datetime import datetime, timedelta, timezone
import product_labels
import hosted_client
import hosted_sync
import consent_sync
import offer_picker
import pos, counter, receipt, ledger_bridge as bridge, store as st, coupon, campaign, theme, brand_logo, receipt_printer
from scan_input import add_to_cart, normalize_scan, ScannerBurst

DEFAULT={
 "receipt_footer":"Thank you for visiting", "receipt_fields":"size,color,discount,method",
 "receipt_width":"80", "receipt_font":"Helvetica", "receipt_font_size":"9", "ui_font":"Segoe UI",
 "receipt_auto":"0", "receipt_qr":"1", "reward_min":"200000", "receipt_printer":"","label_printer":"","printer_setup_done":"0",
 "coupon_enabled":"0", "mobile_rewards_host":"", "hosted_rewards_host":"", "hosted_rewards_key":"",
 **theme.DEFAULTS,
}

def init(db):
    counter.init(db);pos.init(db);bridge.init(db)
    db.execute("""CREATE TABLE IF NOT EXISTS billing_policy (
        ref TEXT PRIMARY KEY, min_paise INTEGER NOT NULL, member_checked INTEGER NOT NULL,
        offer_label TEXT NOT NULL DEFAULT ''
    )""")
    if not any(r[1]=='offer_label' for r in db.execute('PRAGMA table_info(billing_policy)')):
        db.execute("ALTER TABLE billing_policy ADD COLUMN offer_label TEXT NOT NULL DEFAULT ''")
    db.execute("""CREATE TABLE IF NOT EXISTS shop_item_offers(
        name TEXT PRIMARY KEY, kind TEXT NOT NULL, min_qty INTEGER NOT NULL, value INTEGER NOT NULL,
        skus TEXT NOT NULL, expires INTEGER NOT NULL, active INTEGER NOT NULL
    )""")
    db.execute("CREATE TABLE IF NOT EXISTS hosted_receipt_attempts (ref TEXT PRIMARY KEY, stamp_url TEXT NOT NULL DEFAULT '')")
    hosted_sync.init(db)
    consent_sync.init(db)
    campaign.init(db)
    db.executemany("INSERT OR IGNORE INTO settings VALUES(?,?)",DEFAULT.items())
    with st.tx(db):
        if db.execute("INSERT OR IGNORE INTO settings VALUES ('combined_brand_default_applied','1')").rowcount:
            db.execute("UPDATE settings SET value='NSN Textiles and Collections' WHERE key='brand' AND value='NSN TEXTILES'")
    try:
        import coupon
        coupon.init(db)
    except ImportError:pass

def capture(db, sale, actor, now):
    """Stage a bill QR only after paid-in-full and phone confirmed; same DB transaction."""
    if not sale["phone"] or sale["status"]!="paid":return None
    rule=db.execute("SELECT min_paise,member_checked FROM billing_policy WHERE ref=?",(sale["ref"],)).fetchone()
    if not rule or not rule['member_checked'] or sale["net"]<rule['min_paise']:return None
    old=db.execute("SELECT token FROM counter_bills WHERE ref=?",(sale["ref"],)).fetchone()
    if old:return old['token']
    # Existing members previously verified remain verified. First-time customers verify
    # using the paid bill QR plus the mobile number staff confirmed at checkout.
    u=db.execute("SELECT verified FROM customers WHERE phone=?",(sale["phone"],)).fetchone()
    if u and not u["verified"]:st.verified(db,sale["phone"],actor,now)
    return counter.record_payment(db,sale["ref"],sale["phone"],sale["net"],actor,True,now,rule['min_paise'])

def sale_checkout(db,ref,phone,lines,payments,actor,ts,*,tier,checked,minimum,coupon_code="",offer_label="",promotion=""):
    with pos.transaction(db):
        if promotion and coupon_code:
            raise st.Problem("Choose one promotion or coupon, not both.")
        coded=campaign.by_code(db,coupon_code)
        if promotion or coded:
            rule=coded if coded else db.execute("SELECT * FROM shop_item_offers WHERE name=?",(promotion,)).fetchone()
            lines,offer_label=campaign.apply(rule,lines,ts)
            coupon_code=""
        if coupon_code:
            import coupon
            subtotal=sum(x["qty"]*x["price"] for x in lines)
            if any(x.get("discount",0) for x in lines):raise st.Problem("Do not stack a coupon on another discount.")
            reduction=coupon.quote(db,coupon_code,phone,subtotal,ts)
            # Apply across item rows so printed amounts and returns remain deterministic.
            previous=0;running=0
            new=[]
            for i,x in enumerate(lines):
                amount=x["qty"]*x["price"]
                running+=amount
                share=reduction*running//subtotal
                cut=share-previous;previous=share
                new.append(dict(x,discount=cut))
            lines=new
        sale=bridge.save_sale(db,ref,phone,lines,payments,actor,ts,tier=tier)
        db.execute("INSERT OR IGNORE INTO billing_policy VALUES(?,?,?,?)",(sale["ref"],minimum,int(checked),offer_label or ("Coupon" if coupon_code else "")))
        if coupon_code:coupon.redeem(db,coupon_code,sale['ref'],phone,subtotal,ts)
        token=capture(db,sale,actor,ts)
        try:
            import coupon
            coupon.issue(db,sale["ref"],ts)
        except ImportError:pass
        return sale,token

def nextref(prefix="NSN"):
    return prefix+"-"+datetime.now().strftime("%y%m%d")+"-"+secrets.token_hex(3).upper()
def current():return int(time.time())
def checkqty(v):
    if not str(v).isdigit() or not 1<=int(v)<=100000:raise st.Problem("Enter a whole quantity greater than zero.")
    return int(v)

def remaining_bill_lines(db,sale,restock):
    returned=dict(db.execute("""SELECT l.line_no,SUM(l.qty) FROM pos_return_lines l
        JOIN pos_returns r ON r.ref=l.return_ref WHERE r.sale_ref=? GROUP BY l.line_no""",(sale['ref'],)))
    return [dict(line_no=x['line_no'],qty=x['qty']-returned.get(x['line_no'],0),restock=restock)
            for x in sale['lines'] if x['qty']>returned.get(x['line_no'],0)]

def bill_gross_profit(db,sale):
    # Restocked units reverse their cost; damaged returns do not.
    amounts={x['line_no']:[int(x['qty']),int(x['cost'])] for x in sale['lines']}
    for row in db.execute("""SELECT l.line_no,COALESCE(SUM(l.qty),0) n
          FROM pos_return_lines l JOIN pos_returns r ON r.ref=l.return_ref
          WHERE r.sale_ref=? AND l.restock=1 GROUP BY l.line_no""",(sale['ref'],)):
        amounts[row['line_no']][0]-=row['n']
    if any(n>0 and value<=0 for n,value in amounts.values()):return None
    return sale['net']-sum(n*value for n,value in amounts.values())

class ShopPages:
    def printer_setup(self):
        path=self.path
        win=tk.Toplevel(self.root);win.title("Choose printers");win.transient(self.root)
        body=ttk.Frame(win,padding=18);body.pack(fill="both",expand=True)
        ttk.Label(body,text="Choose installed printers for receipts and barcode labels. Leave unused types blank. You can change these in Settings.",wraplength=480).pack(anchor="w")
        fields={};boxes=[]
        for key,title in (("receipt_printer","Receipt printer"),("label_printer","Barcode label printer")):
            ttk.Label(body,text=title).pack(anchor="w",pady=(10,0))
            v=tk.StringVar(value=self.cfg(key));fields[key]=v
            box=ttk.Combobox(body,textvariable=v,state="readonly",width=45);box.pack(fill="x");boxes.append(box)
        status=tk.StringVar()
        ttk.Label(body,textvariable=status,wraplength=480).pack(anchor="w",pady=8)
        def refresh():
            try:
                names=receipt_printer.printers()
                status.set("Select printers from the list." if names else "No installed printers found. Connect and install one, then refresh.")
            except Exception as e:
                names=[];status.set(f"Could not list printers: {e}")
            for box in boxes: box["values"]=("",*names)
        refresh()
        buttons=ttk.Frame(body);buttons.pack(fill="x")
        ttk.Button(buttons,text="Refresh",command=refresh).pack(side="left")
        def save():
            if self.path!=path or self.role!="owner":
                messagebox.showerror("Business changed","Open printer settings for the current business.",parent=win);win.destroy();return
            try: names=receipt_printer.printers()
            except Exception as e:
                messagebox.showerror("Printers unavailable",str(e),parent=win);return
            if any(v.get() and v.get() not in names for v in fields.values()):
                messagebox.showerror("Printer unavailable","Refresh and select an installed printer, or leave it blank.",parent=win);return
            with closing(self.db()) as db, pos.transaction(db):
                db.executemany("UPDATE settings SET value=? WHERE key=?",[(v.get(),k) for k,v in fields.items()]+[("1","printer_setup_done")])
                st.audit(db,current(),self.user,"selected printers")
            win.destroy()
        ttk.Button(buttons,text="Save choices",command=save).pack(side="left",padx=6)
        ttk.Button(buttons,text="Later",command=win.destroy).pack(side="right")

    def cfg(self,key):
        return self.one("SELECT value FROM settings WHERE key=?",(key,))[0]
    def n_prompt(self,title,label,initial=""):
        return simpledialog.askstring(title,label,initialvalue=initial,parent=self.root)
    def money_prompt(self,title,label,default=""):
        value=self.n_prompt(title,label,default)
        return None if value is None else st.price(value)
    def quick(self,p):
        self.heading(p,"New sale","Scan a barcode or enter a SKU. Optional customer mobile for rewards; no name required.")
        row=ttk.Frame(p);row.pack(fill="x")
        mobile=tk.StringVar();name=tk.StringVar(value="Walk-in sale")
        ttk.Label(row,text="Mobile").pack(side="left")
        ttk.Entry(row,textvariable=mobile,width=16).pack(side="left",padx=5)
        ttk.Label(row,textvariable=name).pack(side="left",padx=(0,12))
        tier=tk.StringVar(value="retail")
        ttk.Combobox(row,textvariable=tier,values=("retail","wholesale"),width=10,state="readonly").pack(side="left")
        checked=tk.BooleanVar()
        ttk.Checkbutton(row,text="Confirmed this mobile at the counter",variable=checked).pack(side="left",padx=12)
        def lookup(*_):
            checked.set(False)
            m=mobile.get().strip()
            try:
                with closing(self.db()) as db:r=counter.customer_for_bill(db,m)
                name.set(r["name"] or ("New rewards member" if r["phone"] else "Walk-in sale"))
            except st.Problem:name.set("Enter a full mobile number")
        mobile.trace_add("write",lookup)
        # Fixed action strip before the expanding item grid, including on scaled displays.
        lead=ttk.Frame(p);lead.pack(fill='x',pady=(9,1))
        scan=tk.StringVar(); bar=ttk.Frame(p); bar.pack(fill="x",pady=7)
        ttk.Label(bar,text="Barcode / SKU").pack(side="left",padx=(0,5))
        inp=ttk.Entry(bar,textvariable=scan,width=25);inp.pack(side="left",padx=(0,5))
        qty=tk.StringVar(value="1")
        ttk.Label(bar,text="Qty").pack(side="left")
        ttk.Entry(bar,textvariable=qty,width=5).pack(side="left",padx=4)
        buttons=ttk.Frame(p);buttons.pack(fill="x")
        offerline=ttk.Frame(p);offerline.pack(fill="x",pady=(2,1))
        tree=self.table(p,("SKU","Item / variant","Qty","Rate ₹","Discount ₹","Total ₹"),(95,205,49,85,87,96))
        cart={};applied=tk.StringVar(value="");total=tk.StringVar(value="Total ₹0.00")
        status=tk.StringVar()
        ttk.Label(bar,textvariable=status,foreground="#176b35").pack(side="left",padx=8)
        def total_paise():return sum(x['qty']*x['price']-x['discount'] for x in cart.values())
        def refresh():
            tree.delete(*tree.get_children())
            for sku,x in cart.items():
                tree.insert('','end',iid=sku,values=(sku,x['name'],x['qty'],receipt.money(x['price']),receipt.money(x['discount']),receipt.money(x['qty']*x['price']-x['discount'])))
            preview_offer()
            refresh_offers()
        def add(item):
            n=checkqty(qty.get())
            with closing(self.db()) as db:price=pos.item_price(db,item['sku'],mobile.get().strip() or None,tier.get())
            line=add_to_cart(cart,item,price,n)
            scan.set("");qty.set("1");refresh();inp.focus_set()
            status.set(f"Added {item['name']} · {item['sku']} · quantity {line['qty']}")
        def addscan(e=None):
            value=normalize_scan(scan.get())
            if not value:return "break"
            burst.reset()
            with closing(self.db()) as db:item=pos.find_item(db,value)
            if not item:raise st.Problem("No barcode or SKU found. Search items or add stock first.")
            add(item)
            return "break"
        def burst_submit(value):
            if scan.get()==value:addscan()
        burst=ScannerBurst(burst_submit)
        def detect(*_):
            value=scan.get(); now=int(time.monotonic()*1000)
            if burst.character(value,now) and burst.pending is None:
                burst.pending=True
                self.root.after(250,lambda:(setattr(burst,'pending',None),burst.idle(scan.get())))
        scan.trace_add("write",detect)
        def picker():
            q=self.n_prompt("Find product","Enter part of the item name, barcode or SKU:",scan.get())
            if q is None:return
            with closing(self.db()) as db:items=pos.search_items(db,q)
            if len(items)==1:return add(items[0])
            w=tk.Toplevel(self.root);w.geometry("720x390");w.title("Select a product");w.transient(self.root)
            t=self.table(w,("SKU","Name","Size","Color","Stock"),(130,210,75,100,60))
            for i in items:t.insert('','end',iid=i['sku'],values=[i[k] for k in ('sku','name','size','color','stock')])
            def pick(e=None):
                if not t.selection():return
                item=next(i for i in items if i['sku']==t.selection()[0]);add(item);w.destroy()
            t.bind('<Double-1>',pick);ttk.Button(w,text="Add selected",command=pick).pack()
        def change():
            if not tree.selection():return
            x=cart[tree.selection()[0]]
            amt=self.money_prompt("Line discount","Total discount for this line in rupees:",receipt.money(x['discount']).replace(',',''))
            if amt is not None:
                if amt>=x['qty']*x['price']:raise st.Problem("Discount must be less than the line total.")
                x['discount']=amt;refresh()
        def remove():
            if tree.selection():del cart[tree.selection()[0]];refresh()
        promo=tk.StringVar()
        offer=tk.StringVar(value="None")
        ttk.Label(buttons,text="Coupon").pack(side="left")
        ttk.Entry(buttons,textvariable=promo,width=14).pack(side="left",padx=4)
        ttk.Label(buttons,text="Item offer").pack(side="left",padx=(8,0))
        pick_offer=ttk.Combobox(buttons,textvariable=offer,values=("None",),state="readonly",width=21)
        pick_offer.pack(side='left',padx=4)
        available=tk.StringVar(value="Scan items to see matching offers")
        matching_text=ttk.Label(offerline,textvariable=available,wraplength=675)
        def refresh_offers():
            with closing(self.db()) as db:eligible=campaign.matches(db,list(cart.values()),current())
            names=("None", *[a for a,b,_ in eligible if not b])
            pick_offer.configure(values=names)
            if offer.get() not in names:offer.set("None")
            available.set(" • ".join(f"{a}{' ['+b+']' if b else ''}: ₹{receipt.money(d)} off" for a,b,d in eligible[:4])+
                           (f" • +{len(eligible)-4} more" if len(eligible)>4 else "") if eligible else "No matching offers")
        def choose_match():
            with closing(self.db()) as db:eligible=campaign.matches(db,list(cart.values()),current())
            if not eligible:raise st.Problem("No current offers match this cart.")
            w=tk.Toplevel(self.root);w.title("Matching offers");w.transient(self.root);w.grab_set();w.geometry("540x315")
            action=ttk.Frame(w,padding=(10,6));action.pack(fill="x")
            ttk.Label(action,text="Select one row, then Apply.").pack(side="left")
            t=None
            def select(event=None):
                if not t or not t.selection():return
                name,code,_=eligible[int(t.selection()[0])]
                promo.set(code);offer.set("None" if code else name)
                preview_offer();w.destroy();inp.focus_set()
            apply=ttk.Button(action,text="Apply selected offer",style="Primary.TButton",command=select)
            apply.pack(side="right",padx=5)
            t=self.table(w,("Offer","Public code","Discount ₹"),(235,135,105))
            t.configure(selectmode="browse")
            for i,(name,code,amount) in enumerate(eligible):
                t.insert('','end',iid=str(i),values=(name,code or "—",receipt.money(amount)))
            t.selection_set("0");t.focus("0");t.focus_set()
            t.bind("<Double-1>",select);w.bind("<Return>",select);w.bind("<Escape>",lambda e:w.destroy())
        ttk.Button(buttons,text="Matching offers…",command=choose_match).pack(side='left',padx=4)
        matching_text.pack(side='left',padx=5)
        def display_total():
            items=list(cart.values())
            base=total_paise()
            code=promo.get().strip()
            pick=offer.get() if offer.get()!="None" else ""
            if code and pick:raise st.Problem("Choose either an item offer or a coupon, not both.")
            if not pick and not code:return base,""
            with closing(self.db()) as db:
                rule=campaign.by_code(db,code) if code else self.one("SELECT * FROM shop_item_offers WHERE name=?",(pick,))
                if rule or pick:
                    changed,label=campaign.apply(rule,items,current())
                    total=sum(x['qty']*x['price']-x['discount'] for x in changed)
                    return total,label
                return base-coupon.quote(db,code,mobile.get(),base,current()),"Coupon"
        def preview_offer(*_):
            base=total_paise()
            if not cart or (not promo.get().strip() and offer.get()=="None"):
                applied.set("");total.set("Total ₹"+receipt.money(base));return
            try:payable,label=display_total()
            except (st.Problem,pos.Problem):
                total.set("Total ₹"+receipt.money(base))
                applied.set("Offer not applied")
                return
            total.set("Payable ₹"+receipt.money(payable))
            applied.set("Discount ₹"+receipt.money(base-payable))
        promo.trace_add("write",preview_offer);offer.trace_add("write",preview_offer)
        def checkout():
            if not cart:raise st.Problem("Add at least one item.")
            amount,label=display_total()
            current_code=promo.get().strip()
            chosen=offer.get() if offer.get()!="None" else ""
            if amount<=0:raise st.Problem("The final total must be positive.")
            w=tk.Toplevel(self.root);w.title("Record payment and save");w.transient(self.root);w.grab_set()
            f=ttk.Frame(w,padding=18);f.pack(fill="both")
            ttk.Label(f,text="Payable ₹"+receipt.money(amount),style="Title.TLabel").pack(anchor="w")
            if label:ttk.Label(f,text=label).pack(anchor="w",pady=4)
            amt,_=self.entry(f,"Amount actually received (₹)",receipt.money(amount).replace(",",""))
            mode=tk.StringVar(value="cash");ttk.Combobox(f,textvariable=mode,values=("cash","upi","card","bank","other"),state="readonly").pack(fill='x',pady=8)
            notify=tk.BooleanVar(value=self.cfg("receipt_auto")=="1")
            ttk.Checkbutton(f,text="Print automatically after saving",variable=notify).pack(anchor="w")
            ref=nextref()
            def finish():
                final_amount,final_label=display_total()
                if final_amount!=amount or final_label!=label:raise st.Problem("Offer changed. Close payment and reopen to check the new total.")
                got=st.price(amt.get())
                if got>amount:raise st.Problem("Received amount must not exceed the bill total.")
                if got<amount and not mobile.get().strip():raise st.Problem("Baki sales require a customer mobile.")
                if got and not messagebox.askyesno("Confirm payment",f"Confirm ₹{receipt.money(got)} received by {mode.get().upper()}?",parent=w):return
                with closing(self.db()) as db:
                    sale,_=sale_checkout(db,ref,mobile.get(),list(cart.values()),[dict(mode=mode.get(),amount=got)] if got else [],
                             self.user,current(),tier=tier.get(),checked=checked.get(),minimum=int(self.cfg("reward_min")),coupon_code=current_code,promotion=chosen)
                w.destroy();cart.clear();promo.set("");applied.set("");mobile.set("");checked.set(False);refresh()
                self.reprint(sale,send=notify.get())
            ttk.Button(f,text="Save bill and payment",command=finish).pack(pady=9)
        for title,fn in (("Scan / add",addscan),("Find item",picker)):
            ttk.Button(bar,text=title,command=fn).pack(side="left",padx=3)
        inp.bind('<Return>',addscan);inp.bind('<KP_Enter>',addscan);inp.bind('<Tab>',addscan)
        inp.bind('<FocusOut>',lambda e:burst.reset())
        ttk.Button(lead,text="Payment / Save",style="Primary.TButton",command=checkout).pack(side="left",padx=(0,12))
        ttk.Label(lead,textvariable=total,style="Title.TLabel").pack(side='left')
        ttk.Label(lead,textvariable=applied).pack(side='left',padx=8)
        for title,fn in (("Line discount",change),("Remove line",remove)):
            ttk.Button(lead,text=title,command=fn).pack(side="left",padx=3)
        def reprice(*_):
            with closing(self.db()) as db:
                for line in cart.values():
                    line['price']=pos.item_price(db,line['sku'],mobile.get() if len(mobile.get().strip())>=10 else None,tier.get())
            refresh()
        tier.trace_add("write",reprice)
        inp.focus_set()
        p._barcode_input=inp
    def reprint(self,sale,send=False):
        self.refresh_sales_mirror()
        row=self.one("SELECT * FROM counter_bills WHERE ref=?",(sale["ref"],))
        link=None
        active=row and row['expires_at']>=current() and row['rewards_linked_at'] is None and sale['status']=='paid' and sale['net']>=row['minimum_paise']
        remote_problem=''
        hosted=self.cfg("hosted_rewards_host")
        online_eligible=row and row['token'] and row['rewards_linked_at'] is None and sale['status']=='paid' and sale['net']>=row['minimum_paise'] and not sale.get('returns')
        if hosted and online_eligible and self.cfg("receipt_qr")=="1":
            try:
                c=hosted_client.Client(hosted,self.cfg("hosted_rewards_key"))
                with closing(self.db()) as db:
                    db.execute("INSERT OR IGNORE INTO hosted_receipt_attempts(ref) VALUES(?)",(sale['ref'],))
                    hosted_sync.register_ref(db,c,sale['ref'])
                link=c.issue(row['phone'],sale['ref'])
                with closing(self.db()) as db:db.execute("UPDATE hosted_receipt_attempts SET stamp_url=? WHERE ref=?",(link,sale['ref']))
            except st.Problem as ex:remote_problem=str(ex)
        elif not hosted and self.srv and getattr(self.srv,"public_ready",True) and active and self.cfg("receipt_qr")=="1":
            link=self.srv.base+"/bill/"+row['token']
        policy=self.one("SELECT offer_label FROM billing_policy WHERE ref=?",(sale['ref'],))
        if policy and policy[0]:sale=dict(sale,offer_label=policy[0])
        with closing(self.db()) as db:sale=dict(sale,date=st.local(sale['ts']),customer_name=counter.customer_for_bill(db,sale['phone'] or '')['name'])
        if sale.get("returns"):
            sale=dict(sale,adjustment_text=f"Returned: INR {receipt.money(sale['returned_net'])}; refunded: INR {receipt.money(sale['refunded'])}",
                      net=sale['original_net'],paid=sale['paid']+sale['refunded'],
                      balance=sale['original_net']-sale['paid']-sale['refunded'])
        try:
            import coupon
            with closing(self.db()) as db:offer=coupon.for_source(db,sale['ref'])
            if offer and not offer.get("revoked_at") and not offer.get("redeemed_ref") and offer["expires_at"]>=current():sale["coupon_text"]="Coupon "+offer["code"]
        except ImportError: pass
        amount_profit=None
        if self.role=="owner":
            with closing(self.db()) as db:amount_profit=bill_gross_profit(db,pos.get_sale(db,sale['ref']))
        cfg=[self.cfg(k) for k in ("brand","receipt_footer","receipt_fields","receipt_width","receipt_font","receipt_font_size")]
        fields=[x for x in cfg[2].split(',') if x]
        if link and (hosted or getattr(self.srv,'public_ready',False)):sale['mobile_data_qr']=True
        def pdf():return receipt.render(sale,cfg[0],cfg[1],fields,link,int(cfg[3]),cfg[4],int(cfg[5]),brand_logo.thermal(self.root,self.cfg("logo")))
        def save():
            f=filedialog.asksaveasfilename(parent=self.root,initialfile=sale['ref'].replace("/","-")+".pdf",defaultextension=".pdf")
            if f:Path(f).write_bytes(pdf())
        def fileout():
            d=self.home/"receipt-cache";d.mkdir(exist_ok=True)
            f=d/(sale["ref"].replace("/","-")+".pdf");f.write_bytes(pdf());return f
        def printing():
            try:
                receipt_printer.print_pdf(fileout(), self.cfg("receipt_printer"))
            except Exception as exc:
                messagebox.showerror("Print failed", str(exc), parent=self.root)
                        
        w=tk.Toplevel(self.root);w.title("Receipt • "+sale['ref']);w.geometry("490x615");w.transient(self.root)
        p=ttk.Frame(w,padding=14);p.pack(fill="both",expand=True)
        ttk.Label(p,text="Saved • "+sale['ref'],style="Head.TLabel").pack(anchor="w")
        ttk.Label(p,text="Total ₹"+receipt.money(sale['net'])+"   Paid ₹"+receipt.money(sale['paid'])+"   Due ₹"+receipt.money(sale['balance'])).pack(anchor="w",pady=4)
        if self.role=="owner":
            text=("Gross profit before expenses: cost missing" if amount_profit is None else
                  f"Gross profit before expenses: ₹{amount_profit/100:,.2f}")
            ttk.Label(p,text=text).pack(anchor="w",pady=(0,4))
        ss=tk.Text(p,height=13,width=44,wrap='word',font=('TkFixedFont',10))
        ss.pack(fill="both",expand=True)
        for t,_,bold in receipt.lines_for(sale,cfg[0],cfg[1],fields):ss.insert("end",t+"\n")
        ss.configure(state="disabled")
        if row and not link and (active or (hosted and online_eligible)):
            if hosted:msg=remote_problem or "No hosted QR is available for this receipt. Check Rewards setup and reopen the receipt."
            elif not self.srv:msg="Start Phone QR / NFC and reopen this bill to print with its QR."
            elif not getattr(self.srv,"public_ready",True):msg="Verify the public HTTPS link before printing a mobile-data rewards QR."
            else:msg="The receipt QR is off under Receipt setup."
            ttk.Label(p,text=msg,wraplength=430).pack(anchor='w')
        if not hosted and row and not active and not row['rewards_linked_at'] and self.srv and self.role=='owner' and not sale.get('returns'):
            def refresh_qr():
                ts=current()
                with closing(self.db()) as db,pos.transaction(db):
                    original=pos.get_sale(db,sale['ref'])
                    current_row=db.execute("SELECT * FROM counter_bills WHERE ref=?",(sale['ref'],)).fetchone()
                    redeemed=db.execute("SELECT 1 FROM receipts WHERE ref=? AND status='claimed'",(sale['ref'],)).fetchone()
                    if (not current_row or current_row['rewards_linked_at'] is not None or redeemed or original['returns']
                            or original['status']!='paid' or original['net']<current_row['minimum_paise']):
                        raise st.Problem("This bill cannot generate another rewards QR.")
                    if current_row['expires_at']<ts:
                        db.execute("UPDATE counter_bills SET token=?,expires_at=? WHERE ref=?",
                                   (secrets.token_hex(16),ts+counter.QR_SECONDS,sale['ref']))
                w.destroy();self.reprint(original)
            ttk.Button(p,text="Refresh expired Rewards QR",command=refresh_qr).pack(anchor='w',pady=4)
        if link:
            ttk.Label(p,text="The Rewards QR is included at the bottom of the receipt.").pack(anchor='w')
        bar=ttk.Frame(p);bar.pack(fill='x',pady=8)
        for title,fn in (("Print Bill",printing),("Save PDF",save),("Close",w.destroy)):
            ttk.Button(bar,text=title,command=fn).pack(side="left",padx=3)
        if link:ttk.Button(bar,text="Show Rewards QR",command=lambda:self.qr(p,link,"Scan this paid bill on shop Wi-Fi. One stamp per bill.")).pack(side="left",padx=3)
        if send:printing()
    def history(self,p):
        self.heading(p,"Bills & collections","Reprint a bill, collect a balance, or record a return without rewriting posted invoices.")
        bar=ttk.Frame(p);bar.pack(fill="x")
        tree=self.table(p,("Bill","Date","Net ₹","Paid ₹","Due ₹","Status"),(136,180,95,95,95,96))
        def refresh():
            tree.delete(*tree.get_children())
            with closing(self.db()) as db:
                for item in pos.list_sales(db):
                    tree.insert("","end",iid=item['ref'],values=(item['ref'],st.local(item['ts']),receipt.money(item['net']),receipt.money(item['paid']),receipt.money(item['balance']),item['status']))
        def sel():
            if not tree.selection():raise st.Problem("Select a bill first.")
            with closing(self.db()) as db:return pos.get_sale(db,tree.selection()[0])
        def collect():
            sale=sel()
            if sale['balance']<=0:raise st.Problem("Nothing is due on this bill.")
            amount=self.money_prompt("Collect balance","Received in ₹:",receipt.money(sale['balance']).replace(",",""))
            if amount is None:return
            mode=self.n_prompt("Payment mode","cash, upi, card, bank or other","cash")
            if not mode:return
            if not messagebox.askyesno("Confirm","Did you receive this payment?",parent=self.root):return
            with closing(self.db()) as db,pos.transaction(db):
                sale=bridge.pay_sale(db,sale['ref'],nextref("PAY"),amount,mode,self.user,current())
                capture(db,sale,self.user,current())
                coupon.issue(db,sale['ref'],current())
            refresh();self.reprint(sale)
        def returns(full=False):
            if self.role!="owner":raise st.Problem("An owner must authorize a return.")
            sale=sel()
            rule=self.one("SELECT offer_label FROM billing_policy WHERE ref=?",(sale["ref"],))
            if rule and "Buy/Get" in rule[0] and not full:
                raise st.Problem("This Buy/Get bill needs bundle-return review. Use Cancel remaining bill for the full bundle only.")
            if not full:
                desc=" / ".join(str(x['line_no'])+" "+x["name"] for x in sale['lines'])
                ln=self.n_prompt("Return item","Enter the original item line number. "+desc)
                if not ln:return
                n=self.n_prompt("Return quantity","Enter pieces to return:",'1')
                if not n:return
            mode=self.n_prompt("Refund method","cash, upi, card, bank or other","cash")
            if not mode:return
            restock=messagebox.askyesnocancel("Stock condition","Yes = saleable, put back into stock. No = damaged, do not restock.",parent=self.root)
            if restock is None:return
            with closing(self.db()) as db:
                remaining=remaining_bill_lines(db,sale,restock)
            if full:
                if not remaining:raise st.Problem("This bill has already been fully returned.")
                change=remaining
                check_title="Cancel remaining bill"
                check_message="Return all remaining pieces and record any refund? The original bill stays in the audit history."
            else:
                no=checkqty(ln);qty=checkqty(n)
                if qty<=0 or not any(x['line_no']==no and qty<=x['qty'] for x in remaining):
                    raise st.Problem("That line or quantity is not available to return.")
                change=[dict(line_no=no,qty=qty,restock=restock)]
                check_title="Confirm return"
                check_message="Record this return and its refund, if due?"
            if not messagebox.askyesno(check_title,check_message,parent=self.root):return
            hosted_claimed=False
            if self.one("SELECT 1 FROM hosted_receipt_attempts WHERE ref=?",(sale['ref'],)):
                old=self.one("SELECT phone FROM counter_bills WHERE ref=?",(sale['ref'],))
                result=hosted_client.Client(self.cfg("hosted_rewards_host"),self.cfg("hosted_rewards_key")).void(old["phone"],sale["ref"])
                if result not in ('void','already claimed'):raise st.Problem("Hosted Rewards could not confirm the return. No changes recorded.")
                hosted_claimed=result=='already claimed'
            with closing(self.db()) as db,pos.transaction(db):
                out=bridge.return_sale(db,sale['ref'],nextref("RET"),change,self.user,current(),mode=mode)
                qr=db.execute("SELECT token,rewards_linked_at FROM counter_bills WHERE ref=?",(sale['ref'],)).fetchone()
                if qr and qr['rewards_linked_at'] is None:db.execute("UPDATE counter_bills SET expires_at=0 WHERE ref=?",(sale['ref'],))
            self.refresh_sales_mirror();refresh()
            msg="Refund recorded: ₹"+receipt.money(out['refund'])
            if hosted_claimed:msg+="\nThe hosted stamp was already claimed. Review this return as owner."
            if qr and qr['rewards_linked_at']:msg+="\nThis purchase had a claimed stamp. Review the reward manually."
            messagebox.showinfo("Return registered",msg,parent=self.root)
        tree.bind('<Double-1>',lambda _:self.reprint(sel()))
        for text,fn in (("Receipt / reprint",lambda:self.reprint(sel())),("Collect balance",collect),("Record return",returns),("Cancel remaining bill",lambda:returns(True)),("Refresh",refresh)):
            ttk.Button(bar,text=text,command=fn).pack(side="left",padx=4)
        refresh()
    def stock(self,p):
        self.heading(p,"Inventory","Each size and colour gets a SKU and scan code. Leave Barcode blank to generate one. Ctrl-click to select sticker items.")
        q=tk.StringVar();bar=ttk.Frame(p);bar.pack(fill='x')
        ttk.Entry(bar,textvariable=q,width=24).pack(side="left",padx=4)
        t=self.table(p,("SKU","Barcode","Name","Size","Color","Stock","Retail ₹","Wholesale ₹"),(104,97,180,64,82,69,96,96))
        def refresh(*_):
            t.delete(*t.get_children())
            with closing(self.db()) as db:
                for x in pos.search_items(db,q.get()):
                    t.insert('','end',iid=x['sku'],values=(x['sku'],x['barcode'] or '',x['name'],x['size'],x['color'],x['stock'],receipt.money(x['retail']),receipt.money(x['wholesale'])))
        def selected():
            if not t.selection():raise st.Problem("Select an item first.")
            with closing(self.db()) as db:return pos.find_item(db,t.selection()[0])
        def edit(existing=False):
            if self.role!="owner":raise st.Problem("Owner access is required.")
            item=selected() if existing else {}
            w=tk.Toplevel(self.root);w.title("Item and variant");w.transient(self.root);w.grab_set()
            f=ttk.Frame(w,padding=12);f.pack(fill='both')
            pairs={}
            specs=[('sku','SKU'),('name','Item name'),('barcode','Barcode (optional)'),('size','Size'),('color','Colour'),('retail','Retail ₹'),
                   ('wholesale','Wholesale ₹'),('cost','Opening unit cost ₹'),('low_stock','Low-stock threshold'),('batch','Batch'),('serial','Serial')]
            for i,(key,label) in enumerate(specs):
                box=ttk.Frame(f);box.grid(row=i//3,column=i%3,padx=6,pady=4,sticky="ew")
                ttk.Label(box,text=label).pack(anchor='w')
                value=item.get(key,'') or ''
                if key in ('cost','retail','wholesale'):value=receipt.money(int(value or 0)).replace(',','')
                var=tk.StringVar(value=value);pairs[key]=var
                ttk.Entry(box,width=22,textvariable=var,state='readonly' if existing and key=='sku' else 'normal').pack()
            x=ttk.Frame(f);x.grid(row=4,column=0,columnspan=3,sticky='ew')
            custom,_=self.entry(x,"Custom fields (JSON; e.g. {\"fabric\":\"cotton\"})",json.dumps(item.get('custom',{})))
            def save():
                data={k:v.get() for k,v in pairs.items()}
                for a in ('cost','retail','wholesale'):data[a]=st.price(data[a] or '0')
                data['low_stock']=int(data['low_stock'] or '0');data['custom']=json.loads(custom.get() or '{}')
                with closing(self.db()) as db:pos.upsert_item(db,**data)
                w.destroy();refresh()
            ttk.Button(x,text="Save variant",command=save).pack(pady=8,anchor='w')
        def purchase():
            if self.role!="owner":raise st.Problem("Owner access is required.")
            item=selected();n=self.n_prompt("Receive stock","Quantity to add:")
            if not n:return
            cost=self.money_prompt("Receive stock","Cost per piece in ₹",receipt.money(item['cost']).replace(",",""))
            if cost is None:return
            supplier=self.n_prompt("Receive stock","Supplier name (optional):")
            if supplier is None:return
            mode=self.n_prompt("Supplier payment","Leave blank for payable, or enter cash, upi, card, bank, other:","")
            if mode is None:return
            with closing(self.db()) as db:
                bridge.stock_purchase(db,nextref("PUR"),[dict(sku=item['sku'],qty=checkqty(n),cost=cost)],self.user,current(),supplier=supplier,paid_mode=mode.strip() or None)
            refresh()
        def upload():
            if self.role!="owner":raise st.Problem("Owner access is required.")
            import csv
            fn=filedialog.askopenfilename(parent=self.root,filetypes=[("CSV","*.csv")])
            if not fn:return
            with open(fn,encoding="utf-8-sig",newline="") as fh:
                updates=[]
                for row in csv.DictReader(fh):
                    if not row.get('sku'):raise st.Problem("CSV must include the sku column.")
                    x={'sku':row['sku']}
                    for key in ('name','barcode','size','color','unit','batch','serial'):
                        if row.get(key):x[key]=row[key]
                    for key in ('retail','wholesale','cost'):
                        if row.get(key):x[key]=st.price(row[key])
                    if row.get('low_stock'):x['low_stock']=int(row['low_stock'])
                    updates.append(x)
            if messagebox.askyesno("Bulk update",f"Update {len(updates)} saved SKU rows?",parent=self.root):
                with closing(self.db()) as db:pos.bulk_update_items(db,updates)
                refresh()
        def barcode_label():
            item=selected()
            # QR label works with 2-D scanners. Keep existing 1-D barcodes usable via USB scanner.
            with closing(self.db()) as db:label=pos.find_item(db,item["sku"])
            import app
            content=app.qr_svg(label["barcode"] or label["sku"])
            f=filedialog.asksaveasfilename(parent=self.root,initialfile=label["sku"]+".svg",defaultextension=".svg")
            if f:Path(f).write_text(content,encoding="utf-8")
        def print_barcodes():
            keys=set(t.selection())
            if not keys:raise st.Problem("Select product rows first. Ctrl-click for multiple items.")
            with closing(self.db()) as db:
                rows=[pos.find_item(db,sku) for sku in t.get_children() if sku in keys]
            product_labels.show(self,[x for x in rows if x])
        for text,fn in (("Add variant",edit),("Edit",lambda:edit(True)),("Receive stock",purchase),("Bulk CSV update",upload),("Print Barcodes",print_barcodes),("Save 2-D SVG",barcode_label)):
            ttk.Button(bar,text=text,command=fn).pack(side="left",padx=3)
        q.trace_add("write",refresh);refresh()
    def settings_page(self,p):
        self.heading(p,"Receipt and rewards settings","Defaults: navy/ivory desktop, clean black-and-white thermal receipt, and the QR below the total.")
        ttk.Button(p,text="App theme…",command=lambda:theme.dialog(self)).pack(anchor="w",pady=(0,4))
        f=ttk.Frame(p);f.pack(fill='x')
        l=ttk.Frame(f);l.pack(side='left',fill='both',expand=True,padx=(0,20))
        r=ttk.Frame(f);r.pack(side='left',fill='both',expand=True)
        footer,_=self.entry(l,"Receipt footer",self.cfg("receipt_footer"))
        minimum,_=self.entry(l,"Minimum paid bill for a stamp (₹)",receipt.money(int(self.cfg("reward_min"))).replace(",",""))
        old=set(self.cfg("receipt_fields").split(","))
        vars={}
        for key in ("size","color","sku","discount","method","customer"):
            vars[key]=tk.BooleanVar(value=key in old)
            ttk.Checkbutton(l,text="Show "+key,variable=vars[key]).pack(anchor="w",pady=1)
        boxes={}
        for key,title,values in (("receipt_width","Paper width (mm)",("58","80")),("receipt_font","Receipt font",("Helvetica","Times","Courier")),
             ("receipt_font_size","Receipt font size",("8","9","10","11")),("ui_font","App font",("Segoe UI","Arial","Tahoma","Calibri"))):
            ttk.Label(r,text=title).pack(anchor="w",pady=(7,0))
            v=tk.StringVar(value=self.cfg(key));boxes[key]=v
            ttk.Combobox(r,textvariable=v,values=values,state='readonly').pack(fill='x')
        try:
            names=receipt_printer.printers()
        except Exception:
            names=[]
        ttk.Label(r,text="Receipt printer (connect/install first)").pack(anchor="w",pady=(7,0))
        v=tk.StringVar(value=self.cfg("receipt_printer"));boxes["receipt_printer"]=v
        ttk.Combobox(r,textvariable=v,values=names,state="readonly").pack(fill="x")
        
        ttk.Label(r,text="Label printer (connect/install first)").pack(anchor="w",pady=(7,0))
        v=tk.StringVar(value=self.cfg("label_printer"));boxes["label_printer"]=v
        ttk.Combobox(r,textvariable=v,values=names,state="readonly").pack(fill="x")
        auto=tk.BooleanVar(value=self.cfg("receipt_auto")=="1")
        qr=tk.BooleanVar(value=self.cfg("receipt_qr")=="1")
        ttk.Checkbutton(r,text="Send to selected receipt printer after payment",variable=auto).pack(anchor="w",pady=5)
        ttk.Checkbutton(r,text="Show eligible bill QR on receipt",variable=qr).pack(anchor="w",pady=5)
        def save():
            amount=st.price(minimum.get())
            if not amount:raise st.Problem("Enter a positive minimum bill.")
            if len(footer.get())>100:raise st.Problem("Keep the footer under 100 characters.")
            v={k:x.get() for k,x in boxes.items()}
            v.update(receipt_footer=footer.get().strip(),receipt_fields=",".join(a for a,b in vars.items() if b.get()),
                     reward_min=str(amount),receipt_auto=str(int(auto.get())),receipt_qr=str(int(qr.get())))
            with closing(self.db()) as db,pos.transaction(db):
                db.executemany("UPDATE settings SET value=? WHERE key=?",[(y,k) for k,y in v.items()])
                st.audit(db,current(),self.user,"updated receipt and rewards settings")
            self.apply_font()
            messagebox.showinfo("Saved","Receipt settings saved. Bill threshold changes apply to new bills only.",parent=self.root)
        ttk.Button(r,text="Save settings",command=save).pack(anchor="w",pady=8)
        ttk.Label(r,text="Test a real print before enabling auto-print.\nQRs need the shop phone service running.",wraplength=330).pack(anchor="w")
    def offers(self,p):
        self.heading(p,"Offers and coupons","Item offers apply only to selected SKUs. Printed coupons give a separate, one-use discount on a later bill.")
        n=ttk.Notebook(p);n.pack(fill="both",expand=True)
        a=ttk.Frame(n,padding=8);b=ttk.Frame(n,padding=8);n.add(a,text="Selected items");n.add(b,text="Next-bill coupon")
        bar=ttk.Frame(a);bar.pack(fill='x')
        tree=self.table(a,("Offer","Code","Type","Buy qty","Get / %","Ends","Enabled"),(146,90,85,60,68,130,67))
        def read():
            tree.delete(*tree.get_children())
            for x in self.rows("SELECT * FROM shop_item_offers ORDER BY name"):
                tree.insert('','end',iid=x['name'],values=(x['name'],x['code'],x['kind'],x['min_qty'],x['value'],st.local(x['expires']),"Yes" if x['active'] else "No"))
        def change(edit=False):
            r=self.one("SELECT * FROM shop_item_offers WHERE name=?",(tree.selection()[0],)) if edit and tree.selection() else None
            w=tk.Toplevel(self.root);w.title("Item promotion");w.transient(self.root);w.grab_set()
            p0=ttk.Frame(w,padding=12);p0.pack(fill='both')
            name,e=self.entry(p0,"Offer name",r['name'] if r else "")
            if r:e.configure(state='readonly')
            typ=tk.StringVar(value=r['kind'] if r else 'percent')
            ttk.Combobox(p0,textvariable=typ,values=("percent","buy-get"),state="readonly").pack(fill='x')
            code,_=self.entry(p0,"Public coupon code (optional)",r['code'] if r else "")
            minbill,_=self.entry(p0,"Minimum cart total (₹)",receipt.money(r['min_bill']).replace(",","") if r else "0")
            ttk.Label(p0,text="Buy quantity before discount").pack(anchor='w',pady=(5,0))
            q=tk.StringVar(w,value=str(r['min_qty']) if r else "1")
            ttk.Entry(p0,textvariable=q).pack(fill='x')
            v_label=tk.StringVar(w)
            ttk.Label(p0,textvariable=v_label).pack(anchor='w',pady=(5,0))
            value=tk.StringVar(w,value=str(r['value']) if r else "10")
            ttk.Entry(p0,textvariable=value).pack(fill='x')
            hint=tk.StringVar(w)
            ttk.Label(p0,textvariable=hint,wraplength=435).pack(anchor='w',pady=(3,4))
            def explain(*_):
                if typ.get()=='buy-get':
                    v_label.set("Free units")
                    hint.set("Buy 1 Get 1: enter 1 paid + 1 free; put both eligible pieces in the cart. The cheapest eligible piece is free.")
                else:
                    v_label.set("Percent off")
                    hint.set("Enter a percent. Discount applies to the selected items only.")
            typ.trace_add('write',explain);explain()
            examples=ttk.Frame(p0);examples.pack(fill='x',pady=(0,3))
            def buy_get_preset(n):
                typ.set('buy-get');q.set(str(n));value.set(str(n))
            ttk.Button(examples,text="Buy 1 Get 1",command=lambda:buy_get_preset(1)).pack(side='left',padx=(0,6))
            ttk.Button(examples,text="Buy 2 Get 2",command=lambda:buy_get_preset(2)).pack(side='left')
            selected=set(json.loads(r['skus'])) if r else set()
            item_summary=tk.StringVar(w)
            def render_selection():
                keys=sorted(selected)
                item_summary.set((f'{len(keys)} selected: '+', '.join(keys[:3])+(' …' if len(keys)>3 else '')) if keys else 'No eligible items selected')
            def items_applied(keys):
                selected.clear();selected.update(keys);render_selection()
            chosen_row=ttk.Frame(p0);chosen_row.pack(fill='x',pady=5)
            ttk.Button(chosen_row,text="Choose eligible items…",command=lambda:offer_picker.choose(self,w,selected,items_applied)).pack(side='left')
            ttk.Label(chosen_row,textvariable=item_summary,wraplength=260).pack(side='left',padx=7)
            render_selection()
            days,_=self.entry(p0,"Active for days from now","7")
            active=tk.BooleanVar(value=bool(r['active']) if r else False)
            ttk.Checkbutton(p0,text="Enable this offer",variable=active).pack(anchor="w")
            def save():
                label=name.get().strip()
                if not 2<=len(label)<=50:raise st.Problem("Use an offer name of 2–50 characters.")
                keys=sorted(selected)
                if not keys:raise st.Problem("Choose eligible item SKUs.")
                buy=checkqty(q.get());v=checkqty(value.get());d=checkqty(days.get())
                if buy>100 or d>365 or v>(99 if typ.get()=='percent' else 100):raise st.Problem("Check the quantity, discount and expiry.")
                with closing(self.db()) as db,pos.transaction(db):
                    _,missing=offer_picker.checked_items(db,keys)
                    if missing and (active.get() or not r):raise st.Problem('One or more chosen items is no longer active. Reopen Choose eligible items.')
                    token=campaign.normalize(code.get())
                    if token and db.execute("SELECT 1 FROM shop_item_offers WHERE code=? AND name<>?",(token,label)).fetchone():
                        raise st.Problem("This offer code is already assigned.")
                    db.execute("INSERT INTO shop_item_offers(name,kind,min_qty,value,skus,expires,active,code,min_bill) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET kind=excluded.kind,min_qty=excluded.min_qty,value=excluded.value,skus=excluded.skus,expires=excluded.expires,active=excluded.active,code=excluded.code,min_bill=excluded.min_bill",
                        (label,typ.get(),buy,v,json.dumps(keys),current()+d*86400,int(active.get()),token,st.price(minbill.get() or '0')))
                w.destroy();read()
            ttk.Button(p0,text="Save promotion",command=save).pack(anchor='w',pady=6)
        ttk.Button(bar,text="New offer",command=change).pack(side='left',padx=4)
        ttk.Button(bar,text="Edit or turn off",command=lambda:change(True)).pack(side='left',padx=4)
        read()
        with closing(self.db()) as db:r=coupon.settings(db)
        enabled=tk.BooleanVar(value=r["enabled"]);typ=tk.StringVar(value=r['kind'])
        ttk.Checkbutton(b,text="Issue a coupon on eligible paid bills",variable=enabled).pack(anchor="w")
        ttk.Combobox(b,textvariable=typ,values=("flat","percent"),state='readonly').pack(anchor='w',pady=4)
        value,_=self.entry(b,"Discount value (₹ for flat / whole number for percent)",str(r['value']) if r['kind']=='percent' else receipt.money(r['value']).replace(',',''))
        days,_=self.entry(b,"Coupon validity (days)",str(r['days']))
        after,_=self.entry(b,"Minimum next bill (₹)",receipt.money(r['min_bill']).replace(',',''))
        rule,_=self.entry(b,"Minimum source bill (₹)",receipt.money(r['min_source']).replace(',',''))
        def save_coupon():
            with closing(self.db()) as db:coupon.configure(db,enabled=enabled.get(),kind=typ.get(),
                value=int(value.get()) if typ.get()=="percent" else st.price(value.get()),days=int(days.get()),
                min_bill=st.price(after.get()),min_source=st.price(rule.get()))
            messagebox.showinfo("Coupon rule saved","New coupons use these settings. Old coupons keep their original terms.",parent=self.root)
        ttk.Button(b,text="Save coupon rule",command=save_coupon).pack(anchor="w",pady=10)
    def reports(self,p):
        self.heading(p,"Reports and audit","Track sales, stock, cost and collections. Accounting statements are in Accounts.")
        prefs=['Daily totals','Bill profit','Party profit','Stock / batch','Low stock','Audit','Due bills']
        v=tk.StringVar(value=prefs[0]);bar=ttk.Frame(p);bar.pack(fill='x')
        ttk.Combobox(bar,textvariable=v,values=prefs,state='readonly').pack(side='left')
        datevar=tk.StringVar(value=datetime.now(timezone(timedelta(hours=5,minutes=30))).strftime("%Y-%m-%d"))
        ttk.Entry(bar,textvariable=datevar,width=11).pack(side='left',padx=4)
        ttk.Button(bar,text="Load date",command=lambda:refresh()).pack(side='left',padx=4)
        box=ttk.Frame(p);box.pack(fill='both',expand=True)
        cache={}
        def refresh(*_):
            for w in box.winfo_children():w.destroy()
            key=v.get()
            with closing(self.db()) as db:
                if key=='Daily totals':
                    dt=datetime.strptime(datevar.get().strip(),'%Y-%m-%d').replace(tzinfo=timezone(timedelta(hours=5,minutes=30)))
                    day=pos.day_summary(db,int(dt.timestamp()),int((dt+timedelta(days=1)).timestamp()))
                    cols=('Measure','Amount')
                    rows=[("Bills",day["sales_count"]),("Net sales ₹",receipt.money(day["net_sales"])),("Received after refunds ₹",receipt.money(day["collected_net"]))]+[(k.upper()+" ₹",receipt.money(val)) for k,val in day["payments"].items()]
                elif key in ("Bill profit","Party profit"):
                    cols=(('Party' if key=="Party profit" else "Bill"),"Sales ₹","Cost ₹","Gross profit ₹")
                    rows=[(x.get('ref') or x['phone'] or "Walk-in",receipt.money(x['net']),receipt.money(x['cost']),receipt.money(x['profit'])) for x in pos.profit_report(db,partywise=key=="Party profit")]
                elif key in ("Stock / batch","Low stock"):
                    cols=("SKU","Name","Size","Colour","Batch","Serial","Stock")
                    items=pos.search_items(db,'',limit=200) if key=="Stock / batch" else pos.low_stock_items(db)
                    rows=[tuple(x.get(k,'') for k in ('sku','name','size','color','batch','serial','stock')) for x in items]
                elif key=="Due bills":
                    cols=("Bill","Mobile","Due ₹");rows=[(x['ref'],x['phone'] or '',receipt.money(x['balance'])) for x in pos.list_sales(db) if x['balance']]
                else:
                    cols=("Time","Event","Bill","Operator")
                    rows=[(st.local(x['ts']),x['action'],x['ref'],x['actor']) for x in db.execute("SELECT * FROM pos_audit ORDER BY id DESC LIMIT 500")]
            t=self.table(box,cols,[130]*len(cols))
            for x in rows:t.insert('','end',values=x)
            cache.update(cols=cols,rows=rows)
        def export():
            import csv, app
            dest=filedialog.asksaveasfilename(parent=self.root,initialfile="NSN-report.csv",defaultextension=".csv")
            if not dest:return
            with open(dest,'w',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f);w.writerow(cache["cols"]);w.writerows([app.safe_csv(z) for z in x] for x in cache["rows"])
        def rates():
            m=self.n_prompt("Party pricing", "Mobile number:")
            if not m:return
            a=self.n_prompt("Party pricing","SKU:")
            if not a:return
            n=self.money_prompt("Party pricing","Price per piece (₹):")
            if n is not None:
                with closing(self.db()) as db:pos.set_party_price(db,m,a,n)
        def limit():
            m=self.n_prompt("Party credit limit","Mobile number:")
            if not m:return
            n=self.money_prompt("Party credit limit","Maximum outstanding ₹ (0 disables credit):")
            if n is not None:
                with closing(self.db()) as db:
                    old=db.execute("SELECT name FROM pos_parties WHERE phone=?",(st.phone(m),)).fetchone()
                    pos.set_party(db,m,old['name'] if old else '',n)
        ttk.Button(bar,text="Export displayed CSV",command=export).pack(side="left",padx=5)
        ttk.Button(bar,text="Party price",command=rates).pack(side="left",padx=5)
        ttk.Button(bar,text="Credit limit",command=limit).pack(side="left",padx=5)
        def current_file():
            if not self.refresh_sales_mirror():raise st.Problem("Close an open CSV and retry. Your bills are safely saved.")
            f=self.mirror_file()
            if os.name=='nt':os.startfile(str(f))
            else:messagebox.showinfo("Local sales file",f.name,parent=self.root)
        ttk.Button(bar,text="Open local sales file",command=current_file).pack(side="left",padx=4)

        v.trace_add('write',refresh);refresh()
    def orders(self,p):
        self.heading(p,"Orders and challan drafts","Drafts don't deduct stock. Select open drafts for one customer and combine them into a bill.")
        bar=ttk.Frame(p);bar.pack(fill='x')
        mode=tk.StringVar(value="open")
        ttk.Combobox(bar,textvariable=mode,values=("open","archived","billed"),state='readonly',width=9).pack(side="left")
        t=self.table(p,("Reference","Kind","Phone","Status","Bill"),(140,110,110,90,120))
        def refresh(*_):
            t.delete(*t.get_children())
            with closing(self.db()) as db:
                for x in pos.list_source_docs(db,status=mode.get()):
                    t.insert('','end',iid=x['ref'],values=[x.get(k) or "" for k in ("ref","kind","phone","status","sale_ref")])
        def draft():
            m=self.n_prompt("Order customer","Mobile number (optional):")
            if m is None:return
            kind=self.n_prompt("Draft type","order or challan_draft","order")
            if kind is None:return
            items=self.n_prompt("Draft items","Enter SKU:quantity separated by commas, e.g. KUR-M-01:2")
            if not items:return
            lines=[]
            for token in items.split(","):
                if ':' not in token:raise st.Problem("Use SKU:quantity pairs.")
                a,b=token.rsplit(':',1);lines.append(dict(sku=a.strip(),qty=checkqty(b.strip())))
            with closing(self.db()) as db:pos.save_source_doc(db,nextref("ORD"),kind,m,lines,self.user,current())
            mode.set("open")
        def archive():
            if len(t.selection())!=1:raise st.Problem("Select one draft.")
            with closing(self.db()) as db:pos.archive_source_doc(db,t.selection()[0],self.user,current(),restore=mode.get()=="archived")
            refresh()
        def combine():
            if not t.selection():raise st.Problem("Select at least one open draft.")
            value=self.money_prompt("Combine into one bill","Payment received (₹), or 0 for due:","0")
            if value is None:return
            method=self.n_prompt("Payment method","cash, upi, card, bank or other","cash")
            if not method:return
            if value and not messagebox.askyesno("Confirm","Confirm the stated payment was received?",parent=self.root):return
            with closing(self.db()) as db,pos.transaction(db):
                sale=bridge.combine_source_docs(db,list(t.selection()),nextref(),[dict(mode=method,amount=value)] if value else [],self.user,current())
                verified=bool(sale['phone'] and messagebox.askyesno("Rewards","Was the customer's mobile confirmed at the counter?",parent=self.root))
                db.execute("INSERT INTO billing_policy (ref,min_paise,member_checked) VALUES(?,?,?)",(sale['ref'],int(self.cfg("reward_min")),int(verified)))
                capture(db,sale,self.user,current());coupon.issue(db,sale['ref'],current())
            refresh();self.reprint(sale)
        for title,fn in (("New draft",draft),("Archive / restore",archive),("Combine and bill",combine)):
            ttk.Button(bar,text=title,command=fn).pack(side='left',padx=4)
        mode.trace_add("write",refresh);refresh()
