"""Independent Billing + Rewards customer-linking core; no Windows UI or live billing."""
import re
import secrets
import store as rewards

QR_SECONDS = 15 * 60

def init(db):
    rewards.init(db)
    db.executescript("""CREATE TABLE IF NOT EXISTS counter_bills(
      ref TEXT PRIMARY KEY,
      phone TEXT,
      amount_paise INTEGER NOT NULL CHECK(amount_paise>0),
      staff TEXT NOT NULL,
      paid_at INTEGER NOT NULL,
      token TEXT UNIQUE,
      expires_at INTEGER,
      rewards_linked_at INTEGER,
      minimum_paise INTEGER NOT NULL DEFAULT 200000
    );""")
    if not any(r[1]=="minimum_paise" for r in db.execute("PRAGMA table_info(counter_bills)")):
        db.execute("ALTER TABLE counter_bills ADD COLUMN minimum_paise INTEGER NOT NULL DEFAULT 200000")

def customer_for_bill(db, raw_number):
    if not raw_number.strip():
        return {"phone":None,"name":None}
    mobile = rewards.phone(raw_number)
    row = db.execute("SELECT name FROM customers WHERE phone=?", (mobile,)).fetchone()
    return {"phone":mobile,"name":row[0] if row else None}

def record_payment(db, ref, raw_number, amount_paise, staff, confirmed, now, minimum_paise=rewards.MINIMUM):
    """Stage a purchase claim for a paid bill. Names are never required by the counter."""
    ref = ref.strip().upper()
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9._/-]{0,39}',ref):
        raise rewards.Problem("Enter a valid bill number.")
    if not confirmed or type(amount_paise) is not int or amount_paise<=0:
        raise rewards.Problem("Record a confirmed payment first.")
    mobile=customer_for_bill(db, raw_number)["phone"]
    if type(minimum_paise) is not int or minimum_paise<=0:raise rewards.Problem("Set a positive stamp threshold.")
    code=secrets.token_hex(16) if mobile and amount_paise>=minimum_paise else None
    with rewards.tx(db):
        old=db.execute("SELECT phone,amount_paise,token FROM counter_bills WHERE ref=?",(ref,)).fetchone()
        if old:
            if (old["phone"],old["amount_paise"])!=(mobile,amount_paise):
                raise rewards.Problem("Bill number already has a different payment.")
            return old["token"]
        db.execute("INSERT INTO counter_bills VALUES(?,?,?,?,?,?,?,NULL,?)",
                   (ref,mobile,amount_paise,staff,now,code,now+QR_SECONDS if code else None,minimum_paise))
    return code

def _ticket(db, code, now):
    if not isinstance(code,str) or not re.fullmatch(r'[a-f0-9]{32}',code):
        raise rewards.Problem("This bill QR is not valid.")
    row=db.execute("SELECT * FROM counter_bills WHERE token=?",(code,)).fetchone()
    if not row or row["expires_at"]<now or row["rewards_linked_at"] is not None:
        raise rewards.Problem("This bill QR has expired or was already used.")
    return row

def join_from_bill(db, code, name, raw_number, pin, opt_in, now):
    """First-time customer sets their own name and PIN on a matching paid-bill QR."""
    row=_ticket(db, code, now)
    mobile=rewards.phone(raw_number)
    if mobile!=row["phone"]:
        raise rewards.Problem("Use the same mobile number as the bill.")
    # Never let enrollment override an existing account. Join returns the normalized identity.
    return rewards.join(db,name,mobile,pin,opt_in,now)

def claim_for_signed_in_member(db, code, signed_in_number, now):
    """Bridge paid billing to the existing loyalty ledger after staff verifies the number."""
    row=_ticket(db, code, now)
    mobile=rewards.phone(signed_in_number)
    if mobile!=row["phone"]:
        raise rewards.Problem("This bill is linked to a different customer.")
    # Store.issue serializes attempts and produces a single token per bill.
    # Store.claim serializes history, enforces the 24h rule, and never grants two stamps.
    claim_code=rewards.issue(db,mobile,row["ref"],row["amount_paise"],row["staff"],True,now,minimum=row["minimum_paise"])
    n=rewards.claim(db,mobile,claim_code,now)
    with rewards.tx(db):
        db.execute("UPDATE counter_bills SET rewards_linked_at=? WHERE token=? AND rewards_linked_at IS NULL",(now,code))
    return n
