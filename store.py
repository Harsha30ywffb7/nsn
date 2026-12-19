import sqlite3,time,hashlib,secrets,re,hmac,json
import reward_design
import reward_rules as rr
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
DAY=86400
MINIMUM=200000
COUNT=6
class Problem(ValueError): pass
def phone(raw):
    s=re.sub(r'[\s()+-]','',raw)
    if len(s)==12 and s.startswith('91'):s=s[2:]
    if not re.fullmatch(r'[6-9][0-9]{9}',s):raise Problem('Enter a valid 10-digit Indian mobile number.')
    return s
def secret(s,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.scrypt(s.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()
def verify(s,stored):
    return len(s)<=128 and hmac.compare_digest(secret(s,stored.split(':',1)[0]),stored)
def price(raw):
    if not re.fullmatch(r'\d{1,7}(?:\.\d{1,2})?',raw.strip()):raise Problem('Enter a paid amount like 2500 or 2500.50.')
    return int(Decimal(raw.strip())*100)
def init(db):
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS users (name TEXT PRIMARY KEY, hash TEXT NOT NULL, role TEXT NOT NULL, active INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS customers (phone TEXT PRIMARY KEY,name TEXT NOT NULL,pin TEXT NOT NULL,consent INTEGER NOT NULL,created INTEGER NOT NULL,verified INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS receipts (ref TEXT PRIMARY KEY, phone TEXT NOT NULL REFERENCES customers(phone), amount INTEGER NOT NULL, issued INTEGER NOT NULL, staff TEXT NOT NULL, token TEXT NOT NULL UNIQUE, expiry INTEGER NOT NULL, status TEXT NOT NULL, claimed INTEGER);
    CREATE TABLE IF NOT EXISTS rewards (phone TEXT NOT NULL REFERENCES customers(phone),cycle INTEGER NOT NULL,created INTEGER NOT NULL,redeemed INTEGER,staff TEXT,note TEXT,PRIMARY KEY(phone,cycle));
    CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, phone TEXT, detail TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS followups (id INTEGER PRIMARY KEY,phone TEXT NOT NULL REFERENCES customers(phone),cycle INTEGER NOT NULL,step INTEGER NOT NULL,created INTEGER NOT NULL, sent INTEGER, UNIQUE(phone,cycle,step));
    CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, actor TEXT NOT NULL, role TEXT NOT NULL, csrf TEXT NOT NULL, expiry INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS attempts (key TEXT PRIMARY KEY, start INTEGER NOT NULL, count INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY,value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS reward_cycle_targets (phone TEXT NOT NULL REFERENCES customers(phone),cycle INTEGER NOT NULL,target INTEGER NOT NULL,PRIMARY KEY(phone,cycle));
    CREATE TABLE IF NOT EXISTS reward_design_versions (id TEXT PRIMARY KEY, config TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS reward_card_designs (phone TEXT NOT NULL REFERENCES customers(phone), cycle INTEGER NOT NULL, design_id TEXT NOT NULL REFERENCES reward_design_versions(id),PRIMARY KEY(phone,cycle));
    CREATE TABLE IF NOT EXISTS reward_cycle_rules (phone TEXT NOT NULL REFERENCES customers(phone), cycle INTEGER NOT NULL, extra INTEGER NOT NULL, cap INTEGER NOT NULL, unified INTEGER NOT NULL,PRIMARY KEY(phone,cycle));
    CREATE TABLE IF NOT EXISTS reward_welcome (phone TEXT PRIMARY KEY REFERENCES customers(phone),amount INTEGER NOT NULL);
    INSERT OR IGNORE INTO settings VALUES ('reward_goal','6'),('reward_welcome','2');
    CREATE INDEX IF NOT EXISTS claim_by_phone ON receipts(phone,claimed);
    CREATE INDEX IF NOT EXISTS log_by_phone ON log(phone,id);
    INSERT OR IGNORE INTO settings VALUES ('brand','NSN TEXTILES'),('tagline','Shop. Stamp. Repeat.'),('accent','#173B2D'),('surface','#FFF4E4'),('style','rounded'),('mark','✓'),('logo','');
    """)
    reward_design.initialise(db)
    db.executemany("INSERT OR IGNORE INTO settings VALUES(?,?)",rr.DEFAULT.items())
    initialise_legacy_designs(db)
@contextmanager
def tx(db):
    nested=db.in_transaction
    name='r_'+secrets.token_hex(8)
    db.execute('SAVEPOINT '+name if nested else 'BEGIN IMMEDIATE')
    try:
        yield
    except BaseException:
        if nested:
            db.execute('ROLLBACK TO '+name);db.execute('RELEASE '+name)
        else:db.rollback()
        raise
    else:
        if nested:db.execute('RELEASE '+name)
        else:db.commit()
def audit(db,ts,who,act,p=None,note=''):
    db.execute('INSERT INTO log(ts,actor,action,phone,detail) VALUES(?,?,?,?,?)',(ts,who,act,p,note))
def join(db,name,p,pin,ok,now):
    if not 2<=len(name.strip())<=60:raise Problem('Enter your name (2–60 characters).')
    if not re.fullmatch(r'[0-9]{6}',pin) or pin in {'000000','111111','123456','654321'}:raise Problem('Choose a six-digit PIN other people cannot guess.')
    p=phone(p)
    with tx(db):
        if db.execute('SELECT 1 FROM customers WHERE phone=?',(p,)).fetchone():raise Problem('This number already has a card. Use Sign in.')
        db.execute('INSERT INTO customers(phone,name,pin,consent,created) VALUES(?,?,?,?,?)',(p,name.strip(),secret(pin),int(ok),now))
        bonus=setting_int(db,'reward_welcome',2,0,12)
        db.execute('INSERT INTO reward_welcome VALUES(?,?)',(p,bonus))
        pin_card_design(db,p,1)
        audit(db,now,'customer','joined',p,f'Welcome bonus: {bonus} stamps (separate from reward)')
    return p
def verified(db,p,who,now):
    with tx(db):
        if not db.execute('SELECT 1 FROM customers WHERE phone=?',(p,)).fetchone():raise Problem('Customer must join first.')
        db.execute('UPDATE customers SET verified=1 WHERE phone=?',(p,))
        audit(db,now,who,'verified in person',p)
def issue(db,p,ref,amount,staff,confirmed,now,*,minimum=MINIMUM):
    ref=ref.strip().upper()
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9._/-]{0,39}',ref):raise Problem('Enter the invoice number (letters, numbers, . _ / or -).')
    if not confirmed:raise Problem('Confirm that payment was received.')
    if amount<minimum:raise Problem(f"Paid bill must be ₹{minimum/100:,.2f} or more.")
    with tx(db):
        customer=db.execute('SELECT verified FROM customers WHERE phone=?',(p,)).fetchone()
        if not customer or not customer['verified']:raise Problem('First verify this customer in person.')
        old=db.execute('SELECT * FROM receipts WHERE ref=?',(ref,)).fetchone()
        if old and (old['status']!='issued' or old['phone']!=p or old['amount']!=amount):
            raise Problem('That bill reference has already been used or was voided.')
        if old and old['expiry']>=now:return old['token']
        code=secrets.token_hex(16)
        if old:
            db.execute('UPDATE receipts SET token=?, issued=?, expiry=?,staff=? WHERE ref=?',(code,now,now+900,staff,ref))
        else:
            db.execute("INSERT INTO receipts VALUES(?,?,?,?,?,?,?,'issued',NULL)",(ref,p,amount,now,staff,code,now+900))
        audit(db,now,staff,'QR issued',p,ref)
        return code
def count(db,p):
    return db.execute("SELECT COUNT(*) FROM receipts WHERE phone=? AND status='claimed'",(p,)).fetchone()[0]
def setting_int(db,key,default,low,high):
    row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
    try:n=int(row[0]) if row else default
    except (ValueError,TypeError):return default
    return n if low<=n<=high else default
def welcome(db,p):
    r=db.execute('SELECT amount FROM reward_welcome WHERE phone=?',(p,)).fetchone()
    return r[0] if r else 2
def target_for(db,p,cycle):
    r=db.execute('SELECT target FROM reward_cycle_targets WHERE phone=? AND cycle=?',(p,cycle)).fetchone()
    return r[0] if r else COUNT
def progress(db,p):
    last,used=db.execute("""SELECT COALESCE(MAX(r.cycle),0),COALESCE(SUM(COALESCE(t.target,?)),0)
       FROM rewards r LEFT JOIN reward_cycle_targets t ON t.phone=r.phone AND t.cycle=r.cycle WHERE r.phone=?""",(COUNT,p)).fetchone()
    step=max(0,count(db,p)-used)
    nxt=last+1
    row=db.execute('SELECT target FROM reward_cycle_targets WHERE phone=? AND cycle=?',(p,nxt)).fetchone()
    goal=row[0] if row else COUNT if step else proposed_rules(db,p).visits
    return nxt,step,goal
def proposed_rules(db,p=None):
    values=dict(db.execute("SELECT key,value FROM settings WHERE key IN ('reward_layout','reward_gift_cap','reward_first','reward_goal')"))
    goal=setting_int(db,'reward_goal',COUNT,1,24)
    cap=setting_int(db,'reward_gift_cap',200000,1,999999999)
    layout=values.get('reward_layout',rr.LEGACY)
    first=setting_int(db,'reward_first',2,1,24) if layout!=rr.LEGACY else 1
    return rr.rule_config(layout,goal,min(first,goal),cap,not p or not count(db,p))
def existing_rules(db,p,cycle,visits):
    r=db.execute('SELECT extra,cap,unified FROM reward_cycle_rules WHERE phone=? AND cycle=?',(p,cycle)).fetchone()
    return rr.Plan(visits,r[0],r[1],bool(r[2])) if r else rr.Plan(visits,0,200000,False)
def gift_cap(db,p,cycle):
    return existing_rules(db,p,cycle,COUNT).cap
def display_rules(db,p,cycle,step,goal):
    return existing_rules(db,p,cycle,goal) if step else proposed_rules(db,p)
def design_id(db):
    raw=dict(db.execute('SELECT key,value FROM settings'))
    data={key:raw[key] for key in (*reward_design.DEFAULT,'brand','logo')}
    config=json.dumps(data,separators=(',',':'),sort_keys=True,ensure_ascii=False)
    h=hashlib.sha256(config.encode()).hexdigest()
    db.execute('INSERT OR IGNORE INTO reward_design_versions VALUES(?,?)',(h,config))
    return h
def pin_card_design(db,p,cycle):
    if not db.execute('SELECT 1 FROM reward_card_designs WHERE phone=? AND cycle=?',(p,cycle)).fetchone():
        db.execute('INSERT INTO reward_card_designs VALUES(?,?,?)',(p,cycle,design_id(db)))
def initialise_legacy_designs(db):
    with tx(db):
        if db.execute("SELECT 1 FROM settings WHERE key='card_design_migration'").fetchone():return
        h=design_id(db)
        # Old cards used the same global design; preserve it for their current cycle.
        db.execute("""INSERT OR IGNORE INTO reward_card_designs
          SELECT c.phone,COALESCE((SELECT MAX(cycle)+1 FROM rewards WHERE phone=c.phone),1),?
          FROM customers c WHERE NOT EXISTS(SELECT 1 FROM rewards WHERE phone=c.phone)
             OR (SELECT count(*) FROM receipts WHERE phone=c.phone AND status='claimed') % ? != 0""",(h,COUNT))
        db.execute("""INSERT OR IGNORE INTO reward_card_designs
          SELECT phone,cycle,? FROM rewards WHERE redeemed IS NULL""",(h,))
        db.execute("INSERT INTO settings VALUES('card_design_migration','1')")
def view_card(db,p):
    cycle,step,goal=progress(db,p)
    ready,last=db.execute('SELECT count(*),MAX(cycle) FROM rewards WHERE phone=? AND redeemed IS NULL',(p,)).fetchone()
    if ready and not step:
        cycle=last
        goal=step=target_for(db,p,last)
    row=db.execute("""SELECT v.config FROM reward_card_designs c JOIN reward_design_versions v ON v.id=c.design_id
        WHERE c.phone=? AND c.cycle=?""",(p,cycle)).fetchone()
    cfg=json.loads(row[0]) if row else dict(db.execute('SELECT key,value FROM settings'))
    plan=display_rules(db,p,cycle,step,goal)
    return cfg,step,goal,ready,plan,(gift_cap(db,p,last) if ready else plan.cap)
def followup_goal(db,row):
    goal=target_for(db,row['phone'],row['cycle'])
    if row['step']==goal:
        ok=db.execute('SELECT 1 FROM rewards WHERE phone=? AND cycle=? AND redeemed IS NULL',(row['phone'],row['cycle'])).fetchone()
    else:
        cycle,step,_=progress(db,row['phone'])
        ok=cycle==row['cycle'] and step==row['step']
    return goal if ok else None
def claim(db,p,code,now):
    with tx(db):
        bill=db.execute('SELECT * FROM receipts WHERE token=?',(code,)).fetchone()
        if not bill or bill['phone']!=p:raise Problem('This QR is not for your card.')
        if bill['status']!='issued':raise Problem('This QR has already been used or voided.')
        if bill['expiry']<now:raise Problem('QR expired. Ask staff to refresh it.')
        last=db.execute("SELECT MAX(claimed) FROM receipts WHERE phone=? AND status='claimed'",(p,)).fetchone()[0]
        if last is not None and now<last+DAY:raise Problem('A new stamp is available after 24 hours: '+local(last+DAY)+'.')
        cycle,step,goal=progress(db,p)
        pin_card_design(db,p,cycle)
        plan=display_rules(db,p,cycle,step,goal)
        db.execute('INSERT OR IGNORE INTO reward_cycle_rules VALUES(?,?,?,?,?)',(p,cycle,plan.extra,plan.cap,int(plan.unified)))
        db.execute('INSERT OR IGNORE INTO reward_cycle_targets VALUES(?,?,?)',(p,cycle,goal))
        db.execute("UPDATE receipts SET status='claimed',claimed=? WHERE token=?",(now,code))
        audit(db,now,'customer','purchase stamp',p,bill['ref'])
        n=count(db,p); step+=1
        if step==goal:db.execute('INSERT INTO rewards(phone,cycle,created) VALUES(?,?,?)',(p,cycle,now))
        ok=db.execute('SELECT consent FROM customers WHERE phone=?',(p,)).fetchone()[0]
        if ok and (step in (2,4) or step==goal):
            db.execute('INSERT INTO followups(phone,cycle,step,created) VALUES(?,?,?,?)',(p,cycle,step,now))
        return n
def redeem(db,p,cycle,staff,note,amount,now):
    cap=gift_cap(db,p,cycle)
    if not 0<amount<=cap:raise Problem(f"The gift garment must be worth ₹{cap/100:,.2f} or less.")
    if not note.strip() or len(note)>100:raise Problem('Record the garment or till reference.')
    with tx(db):
        r=db.execute('UPDATE rewards SET redeemed=?,staff=?,note=? WHERE phone=? AND cycle=? AND redeemed IS NULL',(now,staff,note.strip(),p,cycle))
        if r.rowcount!=1:raise Problem('Reward is not available or was already redeemed.')
        audit(db,now,staff,'gift redeemed',p,note.strip()+f' · ₹{amount/100:,.2f}')
def void(db,ref,staff,now):
    with tx(db):
        row=db.execute('SELECT phone,status FROM receipts WHERE ref=?',(ref,)).fetchone()
        if not row or row['status']!='issued':raise Problem('Only a QR that has not been claimed can be voided here.')
        db.execute("UPDATE receipts SET status='void' WHERE ref=?",(ref,))
        audit(db,now,staff,'QR voided',row['phone'],ref)
def local(ts):
    from datetime import datetime,timezone,timedelta
    return datetime.fromtimestamp(ts,timezone(timedelta(hours=5,minutes=30))).strftime('%d %b %Y, %I:%M %p IST')
