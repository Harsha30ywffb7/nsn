"""Optional discount coupon on a future bill. This is separate from stamp rewards.

The UI should call quote(), save the discounted sale, then redeem() in the
same pos.transaction. Quoting alone does not reserve or consume the coupon.
"""
import re
import secrets
import pos

Problem = pos.Problem
DAY = 86400
CODE_LEN = 16
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"

def init(db):
    db.executescript("""
      CREATE TABLE IF NOT EXISTS coupon_settings(
       id INTEGER PRIMARY KEY CHECK(id=1),
       enabled INTEGER NOT NULL CHECK(enabled IN(0,1)),
       kind TEXT NOT NULL CHECK(kind IN('flat','percent')),
       value INTEGER NOT NULL CHECK(value>0),
       days INTEGER NOT NULL CHECK(days BETWEEN 1 AND 365),
       min_bill INTEGER NOT NULL CHECK(min_bill>=0),
       min_source INTEGER NOT NULL CHECK(min_source>=0)
      );
      INSERT OR IGNORE INTO coupon_settings VALUES(1,0,'flat',10000,30,0,0);
      CREATE TABLE IF NOT EXISTS coupons(
       code TEXT PRIMARY KEY,
       source_ref TEXT UNIQUE NOT NULL REFERENCES pos_sales(ref),
       phone TEXT,
       kind TEXT NOT NULL CHECK(kind IN('flat','percent')),
       value INTEGER NOT NULL CHECK(value>0),
       min_bill INTEGER NOT NULL CHECK(min_bill>=0),
       min_source INTEGER NOT NULL CHECK(min_source>=0),
       issued_at INTEGER NOT NULL,
       expires_at INTEGER NOT NULL,
       revoked_at INTEGER,
       redeemed_ref TEXT UNIQUE REFERENCES pos_sales(ref),
       redeemed_at INTEGER,
       discount INTEGER
      );
      CREATE INDEX IF NOT EXISTS coupons_recent ON coupons(issued_at);
    """)

def settings(db):
    row=db.execute("SELECT enabled,kind,value,days,min_bill,min_source FROM coupon_settings").fetchone()
    data=dict(row);data["enabled"]=bool(data["enabled"])
    return data

def configure(db,*,enabled,kind,value,days,min_bill=0,min_source=0):
    if type(enabled) is not bool: raise Problem("Choose whether the coupon campaign is on or off.")
    if kind not in {"flat","percent"}: raise Problem("Choose a flat or percentage coupon.")
    value=pos._num(value,"coupon value",1,100 if kind=="percent" else pos.LIMIT)
    days=pos._num(days,"validity days",1,365)
    min_bill=pos._num(min_bill,"minimum later bill")
    min_source=pos._num(min_source,"minimum issuing bill")
    with pos.transaction(db):
        db.execute("""UPDATE coupon_settings SET enabled=?,kind=?,value=?,days=?,min_bill=?,min_source=?
                   WHERE id=1""",(int(enabled),kind,value,days,min_bill,min_source))
    return settings(db)

def _code():
    random_code=''.join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
    return 'NSN-'+'-'.join(random_code[i:i+4] for i in range(0,CODE_LEN,4))

def _normalize(code):
    if not isinstance(code,str) or len(code)>40:
        raise Problem("Enter a valid NSN coupon code.")
    compact=code.strip().upper().replace('-', '').replace(' ', '')
    if not re.fullmatch("NSN["+re.escape(ALPHABET)+"]{"+str(CODE_LEN)+"}",compact):
        raise Problem("Enter a valid NSN coupon code.")
    return 'NSN-'+'-'.join(compact[i:i+4] for i in range(3,len(compact),4))

def _eligible(sale,min_source):
    return sale["status"]=="paid" and sale["net"]>0 and sale["net"]>=min_source

def issue(db,source_ref,now):
    """Record the one coupon for this paid source bill; reprints preserve it."""
    source_ref=pos._ref(source_ref,"source bill reference")
    now=pos._num(now,"date/time")
    with pos.transaction(db):
        old=db.execute("SELECT * FROM coupons WHERE source_ref=?",(source_ref,)).fetchone()
        if old: return dict(old)
        policy=settings(db)
        if not policy["enabled"]: return None
        sale=pos.get_sale(db,source_ref)
        if not _eligible(sale,policy["min_source"]): return None
        if now<max([sale["ts"],*[p["ts"] for p in sale["payments"]]]):
            raise Problem("Coupon issue time precedes the bill payment.")
        code=_code()
        # A collision is extremely improbable; don't conflate it with a repeated source bill.
        while db.execute("SELECT 1 FROM coupons WHERE code=?",(code,)).fetchone():code=_code()
        db.execute("""INSERT INTO coupons
              (code,source_ref,phone,kind,value,min_bill,min_source,issued_at,expires_at)
              VALUES (?,?,?,?,?,?,?,?,?)""",(code,source_ref,sale["phone"],policy["kind"],policy["value"],
                     policy["min_bill"],policy["min_source"],now,now+policy["days"]*DAY))
        return dict(db.execute("SELECT * FROM coupons WHERE code=?",(code,)).fetchone())

def for_source(db,source_ref):
    row=db.execute("SELECT * FROM coupons WHERE source_ref=?",(pos._ref(source_ref,"source bill reference"),)).fetchone()
    return dict(row) if row else None

def list_coupons(db,limit=200):
    limit=pos._num(limit,"results limit",1,5000)
    return [dict(x) for x in db.execute("SELECT * FROM coupons ORDER BY issued_at DESC,code LIMIT ?",(limit,))]

def _lookup(db,code):
    code=_normalize(code)
    row=db.execute("SELECT * FROM coupons WHERE code=?",(code,)).fetchone()
    if not row: raise Problem("That coupon cannot be applied.")
    return dict(row)

def _quote(db,row,phone,subtotal,now):
    if row["revoked_at"] is not None or row["redeemed_ref"] is not None:
        raise Problem("This coupon is no longer available.")
    if not row["issued_at"]<=now<row["expires_at"]:
        raise Problem("This coupon is not within its validity period.")
    if row["phone"] is not None and phone!=row["phone"]:
        raise Problem("Use the mobile number linked to this coupon.")
    if not _eligible(pos.get_sale(db,row["source_ref"]), row["min_source"]):
        raise Problem("The source bill no longer qualifies for this coupon.")
    if subtotal<row["min_bill"]: raise Problem("This bill is below the coupon's minimum.")
    amount=row["value"] if row["kind"]=="flat" else (subtotal*row["value"]+50)//100
    amount=min(amount,subtotal)
    if amount<=0: raise Problem("This coupon makes no discount on that bill total.")
    return amount

def quote(db,code,phone,subtotal,now):
    """Return discount in paise on the pre-coupon subtotal (after other discounts)."""
    return _quote(db,_lookup(db,code),pos._phone(phone),pos._num(subtotal,"subtotal",1),
                  pos._num(now,"date/time"))

def redeem(db,code,ref,phone,subtotal,now):
    """Consume once and check the committed invoice matches its quoted discount."""
    ref=pos._ref(ref,"redemption bill reference");phone=pos._phone(phone)
    subtotal=pos._num(subtotal,"subtotal",1);now=pos._num(now,"date/time")
    with pos.transaction(db):
        row=_lookup(db,code)
        if row["source_ref"]==ref:
            raise Problem("This coupon applies to a different bill.")
        sale=pos.get_sale(db,ref)
        if sale["phone"]!=phone:
            raise Problem("Use the mobile number saved on this bill.")
        if row["redeemed_ref"]==ref:
            if sale["original_net"]+row["discount"]!=subtotal:
                raise Problem("Coupon redemption details do not match.")
            return row
        if sale["returns"]:
            raise Problem("Coupons cannot be added to a returned bill.")
        if not row["issued_at"]<=sale["ts"]<=now:
            raise Problem("Coupons apply only to a future checkout, not older bills.")
        amount=_quote(db,row,phone,subtotal,now)
        if subtotal>sale["gross"] or sale["original_net"]!=subtotal-amount:
            raise Problem("Save the bill with the correct coupon discount before redeeming.")
        if db.execute("SELECT 1 FROM coupons WHERE redeemed_ref=?",(ref,)).fetchone():
            raise Problem("Only one coupon can be used per bill.")
        changed=db.execute("""UPDATE coupons SET redeemed_ref=?,redeemed_at=?,discount=?
             WHERE code=? AND redeemed_ref IS NULL AND revoked_at IS NULL""",
             (ref,now,amount,row["code"])).rowcount
        if changed!=1:raise Problem("This coupon is no longer available.")
        return _lookup(db,row["code"])

def revoke(db,code,now):
    """Owner-action helper. Leave already redeemed records intact."""
    now=pos._num(now,"date/time")
    with pos.transaction(db):
        row=_lookup(db,code)
        if row["redeemed_ref"] is not None: raise Problem("An applied coupon cannot be revoked.")
        db.execute("UPDATE coupons SET revoked_at=COALESCE(revoked_at,?) WHERE code=?",(now,row["code"]))
        return _lookup(db,row["code"])

def _promotion_lines(lines,eligible_skus):
    lines=pos._list(lines,"Add eligible items to the checkout.")
    if eligible_skus is not None and not isinstance(eligible_skus,(str,bytes)):
        eligible={pos._ref(s,"eligible SKU") for s in eligible_skus}
    else:
        raise Problem("Choose the eligible item SKUs.")
    result=[]
    for i,line in enumerate(lines):
        sku=pos._ref(line.get("sku",""),"item SKU")
        qty=pos._num(line.get("qty"),"quantity",1,10**7)
        price=pos._num(line.get("price"),"unit price")
        discount=pos._num(line.get("discount",0),"line discount")
        if discount>qty*price: raise Problem("Discount cannot exceed the line amount.")
        if sku not in eligible or price==0:continue
        if discount: raise Problem("Remove other discounts from promotion items first.")
        result.append((i,price,qty))
    return result

def buy_get_discounts(lines,buy,get,eligible_skus,*,max_groups=None):
    """Discount cheapest eligible units (across supplied SKUs); integer paise by original line.

    E.g. B1G1 requires two eligible units in the cart, B2G2 four. A cap limits
    complete groups, not total units. Fetch actual prices before calling.
    """
    buy=pos._num(buy,"required paid units",1,100)
    get=pos._num(get,"free units",1,100)
    if max_groups is not None:pos._num(max_groups,"promotion group limit",1,100000)
    eligible=_promotion_lines(lines,eligible_skus)
    groups=sum(q for _,_,q in eligible)//(buy+get)
    if max_groups is not None:groups=min(groups,max_groups)
    free=groups*get
    result=[0]*len(lines)
    for i,price,qty in sorted(eligible,key=lambda x:(x[1],x[0])):
        if free==0:break
        take=min(qty,free);free-=take
        result[i]=take*price
    return result

def percent_discounts(lines,percent,eligible_skus):
    """A percentage item campaign, not a coupon; no default eligible catalog."""
    percent=pos._num(percent,"item discount percent",1,100)
    eligible=_promotion_lines(lines,eligible_skus)
    result=[0]*len(lines)
    for i,price,qty in eligible:
        result[i]=(price*qty*percent+50)//100
    return result
