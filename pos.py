"""Local POS and stock ledger. All currency is integer paise; writes are transactional."""
import json
import re
import secrets
from contextlib import contextmanager
from collections import defaultdict
from collections.abc import Mapping
import store as rewards

Problem = rewards.Problem
MODES = {"cash", "upi", "card", "bank", "other"}
LIMIT = 10**12

@contextmanager
def transaction(db):
    """Own transaction or a savepoint if the caller needs an atomic larger change."""
    nested=db.in_transaction
    name="pos_"+secrets.token_hex(10)
    db.execute(f"SAVEPOINT {name}" if nested else "BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        if nested:
            db.execute(f"ROLLBACK TO {name}")
            db.execute(f"RELEASE {name}")
        else:
            db.rollback()
        raise
    else:
        if nested: db.execute(f"RELEASE {name}")
        else: db.commit()

def init(db):
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS pos_items(
       sku TEXT PRIMARY KEY, name TEXT NOT NULL, barcode TEXT UNIQUE, size TEXT NOT NULL,
       color TEXT NOT NULL, unit TEXT NOT NULL, cost INTEGER NOT NULL CHECK(cost>=0),
       retail INTEGER NOT NULL CHECK(retail>=0), wholesale INTEGER NOT NULL CHECK(wholesale>=0),
       low_stock INTEGER NOT NULL CHECK(low_stock>=0), batch TEXT NOT NULL, serial TEXT NOT NULL,
       custom TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
       stock INTEGER NOT NULL DEFAULT 0 CHECK(stock>=0)
    );
    CREATE TABLE IF NOT EXISTS pos_parties(
       phone TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', credit_limit INTEGER CHECK(credit_limit>=0)
    );
    CREATE TABLE IF NOT EXISTS pos_party_prices(
       phone TEXT NOT NULL REFERENCES pos_parties(phone),
       sku TEXT NOT NULL REFERENCES pos_items(sku), price INTEGER NOT NULL CHECK(price>=0),
       PRIMARY KEY(phone,sku)
    );
    CREATE TABLE IF NOT EXISTS pos_stock_moves(
       id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL, sku TEXT NOT NULL REFERENCES pos_items(sku),
       qty INTEGER NOT NULL, cost INTEGER NOT NULL, actor TEXT NOT NULL, ts INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS pos_purchases(
       ref TEXT PRIMARY KEY, supplier TEXT NOT NULL, actor TEXT NOT NULL, ts INTEGER NOT NULL,
       signature TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS pos_sales(
       ref TEXT PRIMARY KEY, phone TEXT, actor TEXT NOT NULL, ts INTEGER NOT NULL,
       gross INTEGER NOT NULL, discount INTEGER NOT NULL, net INTEGER NOT NULL,
       signature TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS pos_sale_lines(
       sale_ref TEXT NOT NULL REFERENCES pos_sales(ref), line_no INTEGER NOT NULL,
       sku TEXT NOT NULL REFERENCES pos_items(sku), name TEXT NOT NULL, size TEXT NOT NULL, color TEXT NOT NULL,
       unit TEXT NOT NULL, batch TEXT NOT NULL, serial TEXT NOT NULL, qty INTEGER NOT NULL,
       price INTEGER NOT NULL, discount INTEGER NOT NULL, cost INTEGER NOT NULL,
       PRIMARY KEY(sale_ref,line_no)
    );
    CREATE TABLE IF NOT EXISTS pos_payments(
       ref TEXT PRIMARY KEY, sale_ref TEXT NOT NULL REFERENCES pos_sales(ref),
       amount INTEGER NOT NULL CHECK(amount>0), mode TEXT NOT NULL, actor TEXT NOT NULL, ts INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS pos_returns(
       ref TEXT PRIMARY KEY, sale_ref TEXT NOT NULL REFERENCES pos_sales(ref),
       actor TEXT NOT NULL, ts INTEGER NOT NULL, net INTEGER NOT NULL,
       refund INTEGER NOT NULL, mode TEXT NOT NULL, signature TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS pos_return_lines(
       return_ref TEXT NOT NULL REFERENCES pos_returns(ref), line_no INTEGER NOT NULL,
       qty INTEGER NOT NULL, restock INTEGER NOT NULL CHECK(restock IN (0,1)), net INTEGER NOT NULL,
       PRIMARY KEY(return_ref,line_no)
    );
    CREATE TABLE IF NOT EXISTS pos_audit(
       id INTEGER PRIMARY KEY, action TEXT NOT NULL, ref TEXT NOT NULL, actor TEXT NOT NULL, ts INTEGER NOT NULL,
       details TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS pos_source_docs(
       ref TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN('order','challan_draft')),
       phone TEXT, lines TEXT NOT NULL, actor TEXT NOT NULL, ts INTEGER NOT NULL,
       status TEXT NOT NULL CHECK(status IN('open','archived','billed')),
       sale_ref TEXT REFERENCES pos_sales(ref)
    );
    CREATE INDEX IF NOT EXISTS pos_sales_by_phone ON pos_sales(phone,ts);
    CREATE INDEX IF NOT EXISTS pos_pay_by_sale ON pos_payments(sale_ref,ts);
    CREATE INDEX IF NOT EXISTS pos_returns_by_sale ON pos_returns(sale_ref,ts);
    CREATE INDEX IF NOT EXISTS pos_moves_by_sku ON pos_stock_moves(sku,ts);
    """)

def _txt(value, maxlen, name, required=False):
    if not isinstance(value,str) or len(value.strip())>maxlen or any(ord(c)<32 for c in value):
        raise Problem(f"Enter a valid {name}.")
    value=value.strip()
    if required and not value: raise Problem(f"Enter a {name}.")
    return value

def _num(value, name, minval=0, maxval=LIMIT):
    if type(value) is not int or not minval<=value<=maxval:
        raise Problem(f"Enter a valid {name}.")
    return value

def _ref(value, name="reference", maxlen=40):
    value=_txt(value,maxlen,name,True).upper()
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9._/-]*',value):
        raise Problem(f"Enter a valid {name}.")
    return value

def _phone(value):
    value=_txt(value or "",25,"mobile number")
    return rewards.phone(value) if value else None

def _actor(actor): return _txt(actor,96,"operator",True)

def _mode(value):
    value=_txt(value,16,"payment mode",True).lower()
    if value not in MODES: raise Problem("Choose cash, UPI, card, bank or other.")
    return value

def _sig(value):
    try:
        return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    except (TypeError, ValueError):
        raise Problem("Invalid entry details.") from None

def _audit(db,action,ref,actor,ts,details=""):
    db.execute("INSERT INTO pos_audit(action,ref,actor,ts,details) VALUES(?,?,?,?,?)",
               (action,ref,actor,ts,details))

def _row(row): return dict(row) if row is not None else None

def _item_by_sku(db,sku,active=False):
    row=db.execute("SELECT * FROM pos_items WHERE sku=?",(sku,)).fetchone()
    if not row or active and not row["active"]:
        raise Problem(f"Item {sku} is not available.")
    result=dict(row)
    result["custom"]=json.loads(row["custom"])
    return result

def _next_shop_barcode(db):
    # 12 decimal digits fit compact Code 128-C. This is a local stock code,
    # not an EAN/UPC or a registered GTIN. The caller holds the writer lock.
    for _ in range(100):
        candidate="98"+f"{secrets.randbelow(10**10):010d}"
        if db.execute("SELECT 1 FROM pos_items WHERE sku=? OR barcode=?",(candidate,candidate)).fetchone() is None:
            return candidate
    raise Problem("Could not assign a unique barcode. Try saving again.")

def upsert_item(db,sku,name,*,barcode="",size="",color="",unit="pcs",cost=0,retail=0,
                wholesale=0,low_stock=0,batch="",serial="",custom=None):
    sku=_ref(sku,"item SKU"); barcode=_txt(barcode or "",90,"barcode") or None
    if custom is None: custom={}
    if not isinstance(custom,Mapping) or len(custom)>30:
        raise Problem("Item custom fields must be named values.")
    custom={_txt(k,40,"custom field name",True):_txt(str(v),120,"custom field value")
            for k,v in custom.items()}
    with transaction(db):
        if barcode is None:
            old=db.execute("SELECT barcode FROM pos_items WHERE sku=?",(sku,)).fetchone()
            barcode=(old[0] if old else None) or _next_shop_barcode(db)
        # A SKU is also a valid scanner key: don't let another item's barcode shadow it.
        conflicts=db.execute("""SELECT 1 FROM pos_items WHERE sku<>? AND
              (UPPER(barcode)=? OR (? IS NOT NULL AND (UPPER(barcode)=UPPER(?) OR sku=UPPER(?))))""",
              (sku,sku,barcode,barcode,barcode)).fetchone()
        if conflicts: raise Problem("That barcode or SKU is already in use.")
        db.execute("""INSERT INTO pos_items
          (sku,name,barcode,size,color,unit,cost,retail,wholesale,low_stock,batch,serial,custom)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(sku) DO UPDATE SET
          name=excluded.name,barcode=excluded.barcode,size=excluded.size,color=excluded.color,
          unit=excluded.unit,cost=excluded.cost,retail=excluded.retail,wholesale=excluded.wholesale,
          low_stock=excluded.low_stock,batch=excluded.batch,serial=excluded.serial,custom=excluded.custom
        """,(sku,_txt(name,120,"item name",True),barcode,_txt(size,40,"size"),_txt(color,40,"colour"),
              _txt(unit,18,"unit",True),_num(cost,"cost"),_num(retail,"retail price"),
              _num(wholesale,"wholesale price"),_num(low_stock,"low-stock threshold"),
              _txt(batch,60,"batch"),_txt(serial,60,"serial"),_sig(custom)))
    return _item_by_sku(db,sku)

def set_item_active(db,sku,active):
    sku=_ref(sku,"item SKU")
    with transaction(db):
        _item_by_sku(db,sku)
        db.execute("UPDATE pos_items SET active=? WHERE sku=?",(int(bool(active)),sku))

def find_item(db,key):
    key=_txt(key,90,"barcode or SKU",True)
    row=db.execute("""SELECT sku FROM pos_items WHERE active=1 AND
                     (sku=UPPER(?) OR UPPER(barcode)=UPPER(?)) LIMIT 1""",(key,key)).fetchone()
    return _item_by_sku(db,row[0]) if row else None

def search_items(db,query="",*,active=True,limit=200):
    query=_txt(query,120,"search")
    limit=_num(limit,"results limit",1,5000)
    q="%"+query.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
    rows=db.execute(r"""SELECT * FROM pos_items WHERE (?=0 OR active=1) AND
      (name LIKE ? ESCAPE '\' OR sku LIKE ? ESCAPE '\' OR barcode LIKE ? ESCAPE '\'
        OR size LIKE ? ESCAPE '\' OR color LIKE ? ESCAPE '\') ORDER BY name,sku LIMIT ?""",
      (int(active),q,q,q,q,q,limit)).fetchall()
    return [dict(r,custom=json.loads(r["custom"])) for r in rows]

def bulk_update_items(db, updates):
    """Update rows transactionally, retaining stock and unspecified fields."""
    allowed={"name","barcode","size","color","unit","cost","retail","wholesale","low_stock","batch","serial","custom"}
    with transaction(db):
        for raw in updates:
            changes=dict(raw)
            sku=_ref(changes.pop("sku",""),"item SKU")
            if set(changes)-allowed: raise Problem("Unknown item field.")
            old=_item_by_sku(db,sku)
            fields={k:old[k] for k in allowed}
            fields.update(changes); name=fields.pop("name")
            upsert_item(db,sku,name,**fields)

def set_party(db,phone,name="",credit_limit=None):
    phone=_phone(phone)
    if phone is None: raise Problem("Enter a party mobile number.")
    name=_txt(name,120,"party name")
    if credit_limit is not None: _num(credit_limit,"credit limit")
    db.execute("""INSERT INTO pos_parties(phone,name,credit_limit) VALUES(?,?,?) ON CONFLICT(phone)
             DO UPDATE SET name=excluded.name,credit_limit=excluded.credit_limit""",(phone,name,credit_limit))

def set_party_price(db,phone,sku,price):
    phone=_phone(phone); sku=_ref(sku,"item SKU")
    if phone is None: raise Problem("Enter a party mobile number.")
    price=_num(price,"party item price")
    with transaction(db):
        _item_by_sku(db,sku)
        db.execute("INSERT OR IGNORE INTO pos_parties(phone) VALUES(?)",(phone,))
        db.execute("""INSERT INTO pos_party_prices(phone,sku,price) VALUES(?,?,?) ON CONFLICT(phone,sku)
                   DO UPDATE SET price=excluded.price""",(phone,sku,price))

def item_price(db,sku,phone=None,tier="retail"):
    item=_item_by_sku(db,_ref(sku,"item SKU"),True)
    phone=_phone(phone)
    if tier not in {"retail","wholesale"}: raise Problem("Choose retail or wholesale pricing.")
    row=db.execute("SELECT price FROM pos_party_prices WHERE sku=? AND phone=?",(item["sku"],phone)).fetchone()
    if row is not None: return row[0]
    return (item["wholesale"] or item["retail"]) if tier=="wholesale" else item["retail"]

def _stock_move(db,sku,delta,cost,ref,kind,actor,ts):
    ok=db.execute("UPDATE pos_items SET stock=stock+? WHERE sku=? AND stock+? BETWEEN 0 AND ?",
                  (delta,sku,delta,LIMIT)).rowcount
    if not ok: raise Problem(f"Not enough stock for {sku}, or quantity exceeds the supported range.")
    db.execute("""INSERT INTO pos_stock_moves(kind,ref,sku,qty,cost,actor,ts) VALUES(?,?,?,?,?,?,?)""",
               (kind,ref,sku,delta,cost,actor,ts))

def _list(rows, message):
    if not isinstance(rows,(list,tuple)) or not rows or len(rows)>1000:
        raise Problem(message)
    return rows

def stock_purchase(db,ref,lines,actor,ts,*,supplier=""):
    ref=_ref(ref,"purchase reference"); actor=_actor(actor); ts=_num(ts,"date/time")
    supplier=_txt(supplier,120,"supplier")
    normalized=[]
    for raw in _list(lines,"Add at least one stock line."):
        sku=_ref(raw.get("sku",""),"item SKU")
        qty=_num(raw.get("qty"),"quantity",1,10**7)
        cost=raw.get("cost")
        if cost is not None: _num(cost,"purchase cost")
        normalized.append((sku,qty,cost))
    signature=_sig([supplier,normalized])
    with transaction(db):
        old=db.execute("SELECT signature FROM pos_purchases WHERE ref=?",(ref,)).fetchone()
        if old:
            if old[0]!=signature: raise Problem("Purchase reference already has different details.")
            return get_purchase(db,ref)
        db.execute("INSERT INTO pos_purchases VALUES(?,?,?,?,?)",(ref,supplier,actor,ts,signature))
        for sku,qty,cost in normalized:
            item=_item_by_sku(db,sku,True)
            if cost is None: cost=item["cost"]
            total=item["cost"]*item["stock"]+cost*qty
            count=item["stock"]+qty
            _stock_move(db,sku,qty,cost,ref,"purchase",actor,ts)
            db.execute("UPDATE pos_items SET cost=? WHERE sku=?",((total+count//2)//count,sku))
        _audit(db,"purchase",ref,actor,ts,supplier)
    return get_purchase(db,ref)

def get_purchase(db,ref):
    ref=_ref(ref,"purchase reference")
    row=db.execute("SELECT * FROM pos_purchases WHERE ref=?",(ref,)).fetchone()
    if not row: raise Problem("Purchase was not found.")
    lines=[dict(r) for r in db.execute("SELECT * FROM pos_stock_moves WHERE kind='purchase' AND ref=? ORDER BY id",(ref,))]
    return dict(row,lines=lines,total=sum(x["qty"]*x["cost"] for x in lines))

def _sale_raw(lines,payments,ref,tier):
    if tier not in {"retail","wholesale"}: raise Problem("Choose retail or wholesale pricing.")
    items=[]
    for raw in _list(lines,"Add at least one billed item."):
        sku=_ref(raw.get("sku",""),"item SKU"); qty=_num(raw.get("qty"),"quantity",1,10**7)
        price=raw.get("price")
        if price is not None: _num(price,"unit price")
        discount=_num(raw.get("discount",0),"line discount")
        items.append((sku,qty,price,discount))
    if not isinstance(payments,(list,tuple)) or len(payments)>100: raise Problem("Enter valid payment rows.")
    pays=[]
    for i,p in enumerate(payments,1):
        pref=_ref(p.get("ref") or f"{ref}/PAY-{i}","payment reference",70)
        pays.append((pref,_num(p.get("amount"),"payment amount",1),_mode(p.get("mode",""))))
    if len({x[0] for x in pays})!=len(pays): raise Problem("Payment references must be unique.")
    return items,pays

def outstanding(db,phone):
    phone=_phone(phone)
    if phone is None: return 0
    return db.execute("""SELECT COALESCE(SUM(x.net
              - COALESCE((SELECT SUM(r.net-r.refund) FROM pos_returns r WHERE r.sale_ref=x.ref),0)
              - COALESCE((SELECT SUM(p.amount) FROM pos_payments p WHERE p.sale_ref=x.ref),0)),0)
              FROM pos_sales x WHERE x.phone=?""",(phone,)).fetchone()[0]

def save_sale(db,ref,phone,lines,payments,actor,ts,*,tier="retail"):
    ref=_ref(ref,"bill reference"); phone=_phone(phone); actor=_actor(actor); ts=_num(ts,"date/time")
    items,pays=_sale_raw(lines,payments,ref,tier)
    signature=_sig([phone,tier,items,pays])
    with transaction(db):
        old=db.execute("SELECT signature FROM pos_sales WHERE ref=?",(ref,)).fetchone()
        if old:
            if old[0]!=signature: raise Problem("Bill reference already has different details.")
            return get_sale(db,ref)
        snapshots=[]
        for sku,qty,price,discount in items:
            item=_item_by_sku(db,sku,True)
            if price is None: price=item_price(db,sku,phone,tier)
            gross=qty*price
            if discount>gross: raise Problem("Discount cannot exceed the line amount.")
            snapshots.append((item,qty,price,discount,gross))
        gross=sum(x[4] for x in snapshots)
        discount=sum(x[3] for x in snapshots)
        net=_num(gross-discount,"bill total")
        paid=sum(p[1] for p in pays)
        if paid>net: raise Problem("Payment cannot exceed the bill total.")
        due=net-paid
        if due:
            if not phone: raise Problem("A credit sale needs a customer mobile number.")
            limit=db.execute("SELECT credit_limit FROM pos_parties WHERE phone=?",(phone,)).fetchone()
            if limit and limit[0] is not None and outstanding(db,phone)+due>limit[0]:
                raise Problem("This bill would exceed the customer's credit limit.")
        db.execute("INSERT INTO pos_sales VALUES(?,?,?,?,?,?,?,?)",
                   (ref,phone,actor,ts,gross,discount,net,signature))
        for i,(item,qty,price,disc,_) in enumerate(snapshots,1):
            sku=item["sku"]
            _stock_move(db,sku,-qty,item["cost"],ref,"sale",actor,ts)
            db.execute("INSERT INTO pos_sale_lines VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (ref,i,sku,item["name"],item["size"],item["color"],item["unit"],
                        item["batch"],item["serial"],qty,price,disc,item["cost"]))
        for p in pays: _insert_payment(db,ref,*p,actor,ts)
        _audit(db,"sale",ref,actor,ts)
    return get_sale(db,ref)

def _insert_payment(db,ref,payref,amount,mode,actor,ts):
    if db.execute("SELECT 1 FROM pos_payments WHERE ref=?",(payref,)).fetchone():
        raise Problem("Payment reference already used.")
    db.execute("INSERT INTO pos_payments VALUES(?,?,?,?,?,?)",(payref,ref,amount,mode,actor,ts))

def pay_sale(db,ref,payment_ref,amount,mode,actor,ts):
    ref=_ref(ref,"bill reference"); pref=_ref(payment_ref,"payment reference",70)
    amount=_num(amount,"payment amount",1); mode=_mode(mode);actor=_actor(actor);ts=_num(ts,"date/time")
    with transaction(db):
        sale=get_sale(db,ref)
        old=db.execute("SELECT sale_ref,amount,mode FROM pos_payments WHERE ref=?",(pref,)).fetchone()
        if old:
            if tuple(old)!=(ref,amount,mode): raise Problem("Payment reference already used.")
            return sale
        if amount>sale["balance"]: raise Problem("Payment cannot exceed the amount still due.")
        _insert_payment(db,ref,pref,amount,mode,actor,ts)
        _audit(db,"payment",ref,actor,ts,pref)
    return get_sale(db,ref)

def get_sale(db,ref):
    ref=_ref(ref,"bill reference")
    row=db.execute("SELECT * FROM pos_sales WHERE ref=?",(ref,)).fetchone()
    if not row: raise Problem("Bill was not found.")
    items=[dict(x,net=x["qty"]*x["price"]-x["discount"]) for x in
           db.execute("SELECT * FROM pos_sale_lines WHERE sale_ref=? ORDER BY line_no",(ref,))]
    pays=[dict(x) for x in db.execute("SELECT * FROM pos_payments WHERE sale_ref=? ORDER BY ts,ref",(ref,))]
    ret=[dict(x) for x in db.execute("SELECT * FROM pos_returns WHERE sale_ref=? ORDER BY ts,ref",(ref,))]
    returns=sum(r["net"] for r in ret)
    refunded=sum(r["refund"] for r in ret)
    paid=sum(p["amount"] for p in pays)-refunded
    net=row["net"]-returns
    balance=net-paid
    done_units=db.execute("""SELECT COALESCE(SUM(l.qty),0) FROM pos_return_lines l
                  JOIN pos_returns r ON r.ref=l.return_ref WHERE r.sale_ref=?""",(ref,)).fetchone()[0]
    status="returned" if done_units==sum(x["qty"] for x in items) else ("due" if balance else "paid")
    return dict(row, original_net=row["net"],net=net,paid=paid,balance=balance,
                lines=items,payments=pays,returns=ret,returned_net=returns,refunded=refunded,
                status=status,rewards_eligible=bool(row["phone"] and not balance and net>=rewards.MINIMUM
                                                   and status!="returned"))

def reward_invoice(db,ref):
    sale=get_sale(db,ref)
    return sale if sale["rewards_eligible"] else None

def return_sale(db,ref,return_ref,lines,actor,ts,*,mode="cash"):
    """lines: [{'line_no':1,'qty':1,'restock':True}]. No stealth refunds."""
    ref=_ref(ref,"bill reference"); rr=_ref(return_ref,"return reference"); actor=_actor(actor); ts=_num(ts,"date/time")
    mode=_mode(mode); req=[]
    for x in _list(lines,"Select at least one item to return."):
        n=_num(x.get("line_no"),"line number",1,1000)
        q=_num(x.get("qty"),"return quantity",1,10**7)
        restock=x.get("restock",True)
        if type(restock) is not bool: raise Problem("Confirm whether each item can be resold.")
        req.append((n,q,restock))
    if len({n for n,_,_ in req})!=len(req): raise Problem("Use one return row per billed line.")
    signature=_sig([ref,req,mode])
    with transaction(db):
        sale=get_sale(db,ref)
        old=db.execute("SELECT signature FROM pos_returns WHERE ref=?",(rr,)).fetchone()
        if old:
            if old[0]!=signature: raise Problem("Return reference already has different details.")
            return get_return(db,rr)
        lookup={x["line_no"]:x for x in sale["lines"]}
        updates=[]
        for n,q,restock in req:
            x=lookup.get(n)
            if x is None: raise Problem("That line is not part of the bill.")
            before=db.execute("""SELECT COALESCE(SUM(l.qty),0) FROM pos_return_lines l
               JOIN pos_returns r ON r.ref=l.return_ref WHERE r.sale_ref=? AND l.line_no=?""",(ref,n)).fetchone()[0]
            after=before+q
            if after>x["qty"]: raise Problem("Return exceeds the unreturned quantity.")
            # Cumulative proration preserves the exact billed total across partial returns.
            value=(x["net"]*after)//x["qty"]-(x["net"]*before)//x["qty"]
            updates.append((x,n,q,restock,value))
        net=sum(x[4] for x in updates)
        refund=max(0,net-sale["balance"])
        db.execute("INSERT INTO pos_returns VALUES(?,?,?,?,?,?,?,?)",(rr,ref,actor,ts,net,refund,mode,signature))
        for x,n,q,restock,value in updates:
            db.execute("INSERT INTO pos_return_lines VALUES(?,?,?,?,?)",(rr,n,q,int(restock),value))
            if restock:
                item=_item_by_sku(db,x["sku"])
                count=item["stock"]+q
                total=item["stock"]*item["cost"]+q*x["cost"]
                _stock_move(db,x["sku"],q,x["cost"],rr,"return",actor,ts)
                db.execute("UPDATE pos_items SET cost=? WHERE sku=?",((total+count//2)//count,x["sku"]))
        _audit(db,"return",ref,actor,ts,rr)
    return get_return(db,rr)

def get_return(db,ref):
    ref=_ref(ref,"return reference")
    row=db.execute("SELECT * FROM pos_returns WHERE ref=?",(ref,)).fetchone()
    if not row: raise Problem("Return was not found.")
    return dict(row,lines=[dict(x) for x in db.execute("""SELECT rl.*,l.sku,l.name,l.size,l.color,l.cost
       FROM pos_return_lines rl JOIN pos_returns r ON r.ref=rl.return_ref
       JOIN pos_sale_lines l ON l.sale_ref=r.sale_ref AND l.line_no=rl.line_no
       WHERE r.ref=? ORDER BY rl.line_no""",(ref,))])

def list_sales(db,limit=200,*,phone=None):
    limit=_num(limit,"results limit",1,5000); phone=_phone(phone)
    query="SELECT ref FROM pos_sales"; params=[]
    if phone:
        query+=" WHERE phone=?";params.append(phone)
    query+=" ORDER BY ts DESC,ref DESC LIMIT ?";params.append(limit)
    return [get_sale(db,x[0]) for x in db.execute(query,params)]

def low_stock_items(db):
    return [dict(r) for r in db.execute("""SELECT sku,name,size,color,stock,low_stock FROM pos_items
                       WHERE active=1 AND stock<=low_stock ORDER BY stock,sku""")]

def stock_report(db):
    return [dict(r) for r in db.execute("""SELECT sku,name,size,color,batch,serial,stock,cost,
         stock*cost AS stock_value,retail,wholesale,low_stock,active
         FROM pos_items ORDER BY name,sku""")]

def day_summary(db,start_ts,end_ts):
    """Half-open timestamp window. Sales recorded and payments collected are distinct."""
    _num(start_ts,"start");_num(end_ts,"end",start_ts+1)
    s=db.execute("SELECT COUNT(*),COALESCE(SUM(net),0) FROM pos_sales WHERE ts>=? AND ts<?",(start_ts,end_ts)).fetchone()
    returns=db.execute("SELECT COUNT(*),COALESCE(SUM(net),0),COALESCE(SUM(refund),0) FROM pos_returns WHERE ts>=? AND ts<?",(start_ts,end_ts)).fetchone()
    payments=list(db.execute("SELECT mode,SUM(amount) amount FROM pos_payments WHERE ts>=? AND ts<? GROUP BY mode",(start_ts,end_ts)))
    refunds=list(db.execute("SELECT mode,SUM(refund) amount FROM pos_returns WHERE ts>=? AND ts<? GROUP BY mode",(start_ts,end_ts)))
    return {"sales_count":s[0],"sales_net":s[1],"returns_count":returns[0],"returned_net":returns[1],
            "net_sales":s[1]-returns[1],"payments":{p["mode"]:p["amount"] for p in payments},
            "refund_modes":{p["mode"]:p["amount"] for p in refunds},"refunds":returns[2],
            "collected_net":sum(p["amount"] for p in payments)-returns[2]}

def profit_report(db,start_ts=0,end_ts=LIMIT,*,partywise=False):
    """Tracked gross profit only; operating expenses live in the accounting ledger."""
    _num(start_ts,"start");_num(end_ts,"end",start_ts+1)
    rows={}
    for sale in db.execute("SELECT ref,phone,net FROM pos_sales WHERE ts>=? AND ts<? ORDER BY ts,ref",(start_ts,end_ts)):
        cost=db.execute("SELECT COALESCE(SUM(qty*cost),0) FROM pos_sale_lines WHERE sale_ref=?",(sale["ref"],)).fetchone()[0]
        rows[sale["ref"]]={"ref":sale["ref"],"phone":sale["phone"],"net":sale["net"],"cost":cost}
    for ret in db.execute("""SELECT r.ref,r.sale_ref,r.net,x.phone FROM pos_returns r JOIN pos_sales x ON r.sale_ref=x.ref
            WHERE r.ts>=? AND r.ts<?""",(start_ts,end_ts)):
        cost=db.execute("""SELECT COALESCE(SUM(l.qty*s.cost),0) FROM pos_return_lines l JOIN pos_sale_lines s
           ON s.sale_ref=? AND s.line_no=l.line_no WHERE l.return_ref=? AND l.restock=1""",(ret["sale_ref"],ret["ref"])).fetchone()[0]
        x=rows.setdefault(ret["sale_ref"],{"ref":ret["sale_ref"],"phone":ret["phone"],"net":0,"cost":0})
        x["net"]-=ret["net"];x["cost"]-=cost
    if partywise:
        groups=defaultdict(lambda:{"net":0,"cost":0})
        for x in rows.values():
            g=groups[x["phone"]];g["net"]+=x["net"];g["cost"]+=x["cost"]
        return [dict(x,phone=key,profit=x["net"]-x["cost"]) for key,x in groups.items()]
    return [dict(x,profit=x["net"]-x["cost"]) for x in rows.values()]

def get_source_doc(db,ref):
    ref=_ref(ref,"draft reference")
    row=db.execute("SELECT * FROM pos_source_docs WHERE ref=?",(ref,)).fetchone()
    if not row: raise Problem("Order or challan draft was not found.")
    return dict(row,lines=json.loads(row["lines"]))

def list_source_docs(db,*,status="open",limit=200):
    if status not in {"open","archived","billed"}: raise Problem("Choose a draft status.")
    _num(limit,"results limit",1,5000)
    return [dict(x,lines=json.loads(x["lines"])) for x in db.execute(
         "SELECT * FROM pos_source_docs WHERE status=? ORDER BY ts DESC,ref DESC LIMIT ?", (status,limit))]

def save_source_doc(db,ref,kind,phone,lines,actor,ts):
    """Orders/challan drafts are not posted stock transfers or tax documents."""
    ref=_ref(ref,"draft reference");phone=_phone(phone);actor=_actor(actor);ts=_num(ts,"date/time")
    if kind not in {"order","challan_draft"}: raise Problem("Choose order or challan draft.")
    normalized,_=_sale_raw(lines,[],ref,"retail")
    with transaction(db):
        priced=[]
        for sku,qty,price,discount in normalized:
            item=_item_by_sku(db,sku,True)
            if price is None: price=item_price(db,item["sku"],phone)
            if discount>qty*price: raise Problem("Discount cannot exceed the line amount.")
            priced.append({"sku":sku,"qty":qty,"price":price,"discount":discount})
        encoded=_sig(priced)
        old=db.execute("SELECT * FROM pos_source_docs WHERE ref=?",(ref,)).fetchone()
        if old:
            if (old["kind"],old["phone"],old["lines"])!=(kind,phone,encoded):
                raise Problem("Draft reference already has different details.")
        else:
            db.execute("INSERT INTO pos_source_docs VALUES(?,?,?,?,?,?,'open',NULL)",
                       (ref,kind,phone,encoded,actor,ts))
            _audit(db,"new "+kind,ref,actor,ts)
    return get_source_doc(db,ref)

def archive_source_doc(db,ref,actor,ts,*,restore=False):
    """Reversible draft hiding. Posted financial transactions remain intact."""
    ref=_ref(ref,"draft reference");actor=_actor(actor);ts=_num(ts,"date/time")
    tail="open" if restore else "archived"
    with transaction(db):
        row=get_source_doc(db,ref)
        if row["status"]=="billed": raise Problem("A billed order cannot be removed or restored as a draft.")
        if row["status"]!=tail:
            db.execute("UPDATE pos_source_docs SET status=? WHERE ref=?",(tail,ref))
            _audit(db,"restore draft" if restore else "archive draft",ref,actor,ts)
    return get_source_doc(db,ref)

def combine_source_docs(db,doc_refs,sale_ref,payments,actor,ts):
    """Convert unposted source docs for one party into one atomic stock posting."""
    sale_ref=_ref(sale_ref,"bill reference")
    refs=list(dict.fromkeys(_ref(r,"draft reference") for r in _list(doc_refs,"Choose the orders to combine.")))
    with transaction(db):
        docs=[get_source_doc(db,r) for r in refs]
        if len({d["phone"] for d in docs})>1:
            raise Problem("Combine orders only for the same customer.")
        if any(d["status"]=="archived" for d in docs): raise Problem("Restore the archived order first.")
        existing=[d for d in docs if d["status"]=="billed"]
        if existing:
            if len(existing)!=len(docs) or any(d["sale_ref"]!=sale_ref for d in existing):
                raise Problem("One of those orders already belongs to a bill.")
        elif db.execute("SELECT 1 FROM pos_sales WHERE ref=?",(sale_ref,)).fetchone():
            raise Problem("Choose a new bill reference for these orders.")
        merged=[line for d in docs for line in d["lines"]]
        result=save_sale(db,sale_ref,docs[0]["phone"],merged,payments,actor,ts)
        if not existing:
            db.executemany("UPDATE pos_source_docs SET status='billed', sale_ref=? WHERE ref=?",
                           [(sale_ref,r) for r in refs])
            _audit(db,"merge source docs",sale_ref,actor,ts,",".join(refs))
    return result
