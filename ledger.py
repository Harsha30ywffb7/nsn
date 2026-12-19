"""Local paise-denominated double-entry ledger; never submits financial records."""
import csv
import re
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from hashlib import sha256

class Problem(ValueError):
    pass


DEFAULT_ACCOUNTS = (
    ('1000', 'Cash', 'asset'), ('1010', 'Bank / UPI', 'asset'),
    ('1100', 'Trade receivables', 'asset'), ('1200', 'Inventory', 'asset'),
    ('1300', 'Input Tax Credit', 'asset'), ('1500', 'Fixed assets', 'asset'),
    ('1590', 'Accumulated depreciation', 'asset'),
    ('2000', 'Trade payables', 'liability'), ('2100', 'GST output', 'liability'),
    ('3000', 'Owner equity', 'equity'), ('4000', 'Sales', 'income'),
    ('4900', 'Sales returns', 'income'), ('5000', 'Cost of goods sold', 'expense'),
    ('6000', 'Operating expenses', 'expense'), ('6100', 'Depreciation expense', 'expense'),
)
KINDS = ('asset','liability','equity','income','expense')
MAX_AMOUNT = 10**13


def init(db):
    if db.in_transaction:
        raise Problem('Initialize the ledger before starting transactions.')
    db.executescript("""
    CREATE TABLE IF NOT EXISTS gl_accounts (
        code TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL
        CHECK(kind IN ('asset','liability','equity','income','expense'))
    );
    CREATE TABLE IF NOT EXISTS gl_journals (
        ref TEXT PRIMARY KEY, memo TEXT NOT NULL, ts INTEGER NOT NULL,
        actor TEXT NOT NULL, source TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS gl_lines (
        id INTEGER PRIMARY KEY, journal TEXT NOT NULL REFERENCES gl_journals(ref),
        code TEXT NOT NULL REFERENCES gl_accounts(code),
        debit INTEGER NOT NULL, credit INTEGER NOT NULL,
        CHECK((debit>0 AND credit=0) OR (credit>0 AND debit=0))
    );
    CREATE INDEX IF NOT EXISTS gl_journal_lines ON gl_lines(journal,id);
    CREATE INDEX IF NOT EXISTS gl_account_lines ON gl_lines(code,id);
    CREATE INDEX IF NOT EXISTS gl_journal_time ON gl_journals(ts);
    CREATE TABLE IF NOT EXISTS gl_assets (
        asset_id TEXT PRIMARY KEY, description TEXT NOT NULL, serial TEXT NOT NULL,
        acquired INTEGER NOT NULL, cost INTEGER NOT NULL CHECK(cost>0),
        journal TEXT NOT NULL UNIQUE REFERENCES gl_journals(ref)
    );
    CREATE TABLE IF NOT EXISTS gl_statement (
        id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, bank_code TEXT NOT NULL
           REFERENCES gl_accounts(code),
        book_date TEXT NOT NULL, reference TEXT NOT NULL, description TEXT NOT NULL,
        amount INTEGER NOT NULL CHECK(amount<>0),
        line_id INTEGER UNIQUE REFERENCES gl_lines(id), matched_at INTEGER,
        matched_by TEXT NOT NULL DEFAULT ''
    );
    """)
    db.executemany('INSERT OR IGNORE INTO gl_accounts VALUES(?,?,?)', DEFAULT_ACCOUNTS)


@contextmanager
def atomic(db):
    # A savepoint commits when outermost, yet never commits the POS caller's transaction.
    name = 'gl_' + __import__('secrets').token_hex(12)
    db.execute('SAVEPOINT ' + name)
    try:
        yield
    except BaseException:
        db.execute('ROLLBACK TO ' + name)
        db.execute('RELEASE ' + name)
        raise
    else:
        db.execute('RELEASE ' + name)


def clean(value, limit, label, *, required=True):
    if not isinstance(value, str):
        raise Problem(f'Enter {label}.')
    v = value.strip()
    if (required and not v) or len(v) > limit or any(ord(c) < 32 for c in v):
        raise Problem(f'Enter {label} (up to {limit} characters).')
    return v


def paise(raw, *, signed=False):
    v = raw.strip()
    pattern = r'[+-]?[0-9]{1,11}(?:\.[0-9]{1,2})?' if signed else r'[0-9]{1,11}(?:\.[0-9]{1,2})?'
    if not re.fullmatch(pattern, v):
        raise Problem('Enter an amount in rupees with up to 2 decimal places (no commas).')
    return int(Decimal(v) * 100)


def rupees(number):
    sign = '-' if number < 0 else ''
    n = abs(number)
    return f'{sign}{n//100}.{n%100:02}'


def add_account(db, code, name, kind):
    if not re.fullmatch('[0-9]{4,8}', code):
        raise Problem('Account code must be 4 to 8 digits.')
    name = clean(name, 80, 'account name')
    if kind not in KINDS:
        raise Problem('Choose an account type.')
    with atomic(db):
        if db.execute('SELECT 1 FROM gl_accounts WHERE code=?',(code,)).fetchone():
            raise Problem('That account code already exists.')
        db.execute('INSERT INTO gl_accounts VALUES(?,?,?)', (code,name,kind))


def post(db, ref, memo, entries, ts, *, user='', source='manual'):
    ref = clean(ref,160,'journal reference')
    memo = clean(memo,240,'a journal description',required=False)
    user = clean(user,80,'staff name',required=False)
    source = clean(source,60,'journal source')
    if type(ts) is not int or not (0 <= ts <= 253402300799):
        raise Problem('Invalid journal date.')
    norm = []
    for code,debit,credit in entries:
        code = str(code).strip()
        if not all(type(v) is int and 0 <= v <= MAX_AMOUNT for v in (debit,credit)):
            raise Problem('Every journal amount must be non-negative integer paise.')
        if (debit > 0) == (credit > 0):
            raise Problem('Each line needs either a debit or a credit, not both.')
        norm.append((code,debit,credit))
    if not 2 <= len(norm) <= 500 or sum(x[1] for x in norm) != sum(x[2] for x in norm):
        raise Problem('Debits and credits must balance exactly.')
    with atomic(db):
        old=db.execute('SELECT memo,source FROM gl_journals WHERE ref=?',(ref,)).fetchone()
        if old:
            booked=[tuple(r) for r in db.execute('SELECT code,debit,credit FROM gl_lines WHERE journal=?',(ref,))]
            if (old[0],old[1])!=(memo,source) or sorted(booked)!=sorted(norm):
                raise Problem('Journal reference already exists with different details.')
            return ref
        if any(not db.execute('SELECT 1 FROM gl_accounts WHERE code=?',(code,)).fetchone() for code,_,_ in norm):
            raise Problem('One or more account codes do not exist.')
        db.execute('INSERT INTO gl_journals VALUES(?,?,?,?,?)',(ref,memo,ts,user,source))
        db.executemany('INSERT INTO gl_lines(journal,code,debit,credit) VALUES(?,?,?,?)',
                       [(ref,*line) for line in norm])
    return ref


def reverse(db, ref, reversal_ref, ts, *, user=''):
    if reversal_ref==ref:
        raise Problem('Use a different reference for the reversal.')
    with atomic(db):
        header=db.execute('SELECT ts FROM gl_journals WHERE ref=?',(ref,)).fetchone()
        lines=list(db.execute('SELECT code,credit,debit FROM gl_lines WHERE journal=? ORDER BY id',(ref,)))
        if not lines or not header:
            raise Problem('No journal exists with that reference.')
        if ts<header[0]:
            raise Problem('A reversal cannot be dated before the journal.')
        if db.execute('SELECT 1 FROM gl_journals WHERE source=? AND ref<>?',
                      ('reversal:'+sha256(ref.encode()).hexdigest()[:48],reversal_ref)).fetchone():
            raise Problem('This journal already has a reversal.')
        return post(db,reversal_ref,'Reversal of '+ref,lines,ts,user=user,
                    source='reversal:'+sha256(ref.encode()).hexdigest()[:48])


def opening(db, ref, lines, ts, *, user=''):
    entries=list(lines)
    for code,_,_ in entries:
        row=db.execute('SELECT kind FROM gl_accounts WHERE code=?',(str(code),)).fetchone()
        if not row or row[0] not in ('asset','liability','equity'):
            raise Problem('Opening balances use asset, liability or equity accounts.')
    return post(db,ref,'Opening balances',entries,ts,user=user,source='opening')


def expense(db, ref, memo, gross, itc, pay_code, ts, *, expense_code='6000', user=''):
    if type(gross) is not int or type(itc) is not int or gross<=0 or not 0<=itc<gross:
        raise Problem('Enter a positive gross expense with eligible ITC lower than that amount.')
    if pay_code not in ('1000','1010','2000'):
        raise Problem('Choose Cash, Bank / UPI or Payables.')
    kind=db.execute('SELECT kind FROM gl_accounts WHERE code=?',(expense_code,)).fetchone()
    if not kind or kind[0]!='expense':
        raise Problem('Choose an expense account.')
    entries=[(expense_code,gross-itc,0),(pay_code,0,gross)]
    if itc:
        entries.append(('1300',itc,0))
    return post(db,ref,memo,entries,ts,user=user,source='expense')


def acquire_asset(db, asset_id, description, serial, cost, pay_code, ts, *, user=''):
    asset_id=clean(asset_id,60,'asset ID')
    description=clean(description,160,'asset description')
    serial=clean(serial,90,'serial number',required=False)
    if pay_code not in ('1000','1010','2000') or type(cost) is not int or cost<=0:
        raise Problem('Enter the asset cost and choose Cash, Bank / UPI or Payables.')
    ref='ASSET:'+asset_id
    with atomic(db):
        old=db.execute('SELECT description,serial,cost FROM gl_assets WHERE asset_id=?',(asset_id,)).fetchone()
        if old and tuple(old)!=(description,serial,cost):
            raise Problem('This asset ID is already used.')
        post(db,ref,description,[('1500',cost,0),(pay_code,0,cost)],ts,user=user,source='asset')
        if not old:
            db.execute('INSERT INTO gl_assets VALUES(?,?,?,?,?,?)',(asset_id,description,serial,ts,cost,ref))
    return ref


def trial_balance(db, until=253402300799):
    return [dict(code=r[0],name=r[1],kind=r[2],debit=r[3],credit=r[4],net=r[3]-r[4]) for r in db.execute("""
      SELECT a.code,a.name,a.kind,COALESCE(SUM(x.debit),0),COALESCE(SUM(x.credit),0)
      FROM gl_accounts a LEFT JOIN (
        SELECT l.code,l.debit,l.credit FROM gl_lines l JOIN gl_journals j ON j.ref=l.journal
        WHERE j.ts<=?
      ) x ON x.code=a.code GROUP BY a.code,a.name,a.kind ORDER BY a.code
    """,(until,))]


def balance_sheet(db, until=253402300799):
    balances=trial_balance(db,until)
    lines=[]
    totals={k:0 for k in KINDS}
    for r in balances:
        amt=-r['net'] if r['kind'] in ('liability','equity','income') else r['net']
        totals[r['kind']]+=amt
        if r['kind'] in ('asset','liability','equity') and amt:
            lines.append((r['kind'],r['code'],r['name'],amt))
    profit=totals['income']-totals['expense']
    lines.append(('equity','','Cumulative profit / (loss)',profit))
    return dict(lines=lines,assets=totals['asset'],liabilities=totals['liability'],
                equity=totals['equity']+profit,profit=profit)


def profit_loss(db, start=0, end=253402300799):
    rows=[]
    for r in db.execute("""
      SELECT a.code,a.name,a.kind,SUM(l.debit-l.credit)
      FROM gl_lines l JOIN gl_accounts a ON a.code=l.code JOIN gl_journals j ON j.ref=l.journal
      WHERE j.ts BETWEEN ? AND ? AND a.kind IN ('income','expense')
      GROUP BY a.code,a.name,a.kind ORDER BY a.kind DESC,a.code
    """,(start,end)):
        rows.append((r[2],r[0],r[1],-r[3] if r[2]=='income' else r[3]))
    return rows


def import_statement(db, file, *, bank_code='1010'):
    """CSV uses exact ISO date, signed rupees and stable bank reference. No network."""
    if bank_code!='1010':
        raise Problem('This import is for Bank / UPI (1010).')
    csvrows=csv.DictReader(file)
    headers=csvrows.fieldnames or []
    if not {'date','amount','reference'}.issubset(headers):
        raise Problem('CSV must have date,amount,reference columns (description is optional).')
    batch=[]
    for row in csvrows:
        if len(batch)>=25000:
            raise Problem('Open a CSV with up to 25,000 rows at a time.')
        day=clean(row['date'] or '',10,'date')
        try:
            if date.fromisoformat(day).isoformat()!=day:
                raise ValueError()
        except ValueError as e:
            raise Problem('Date must be YYYY-MM-DD.') from e
        amount=paise(row['amount'] or '',signed=True)
        if not amount:
            raise Problem('Use a positive deposit or negative withdrawal amount.')
        ref=clean(row['reference'] or '',120,'a unique bank reference')
        desc=clean(row.get('description') or '',200,'description',required=False)
        fp=sha256(f'{bank_code}\0{ref}'.encode()).hexdigest()
        batch.append((fp,bank_code,day,ref,desc,amount))
    inserted=0
    with atomic(db):
        for fp,code,day,ref,desc,amount in batch:
            row=db.execute('SELECT book_date,amount FROM gl_statement WHERE fingerprint=?',(fp,)).fetchone()
            if row and tuple(row)!=(day,amount):
                raise Problem('A bank reference is already used for a different date or amount.')
            if not row:
                db.execute("""INSERT INTO gl_statement(fingerprint,bank_code,book_date,reference,description,amount)
                            VALUES(?,?,?,?,?,?)""",(fp,code,day,ref,desc,amount))
                inserted+=1
    return inserted


def candidates(db, statement_id):
    return db.execute("""
      SELECT l.id,j.ref,j.memo,j.ts,l.debit-l.credit AS amount FROM gl_statement s
      JOIN gl_lines l ON l.code=s.bank_code AND l.debit-l.credit=s.amount
      JOIN gl_journals j ON j.ref=l.journal
      LEFT JOIN gl_statement matched ON matched.line_id=l.id
      WHERE s.id=? AND s.line_id IS NULL AND matched.id IS NULL ORDER BY j.ts DESC LIMIT 100
    """,(statement_id,)).fetchall()


def reconcile(db, statement_id, line_id, ts, *, user=''):
    with atomic(db):
        s=db.execute('SELECT bank_code,amount,line_id FROM gl_statement WHERE id=?',(statement_id,)).fetchone()
        l=db.execute('SELECT code,debit-credit FROM gl_lines WHERE id=?',(line_id,)).fetchone()
        if not s or not l or tuple(s)[:2]!=tuple(l):
            raise Problem('The bank account and signed amount must match.')
        if s[2]==line_id: return
        if s[2] is not None or db.execute('SELECT 1 FROM gl_statement WHERE line_id=?',(line_id,)).fetchone():
            raise Problem('This bank line or ledger entry is already matched.')
        db.execute('UPDATE gl_statement SET line_id=?,matched_at=?,matched_by=? WHERE id=?',
                   (line_id,ts,user,statement_id))


def csv_cell(value):
    v=str(value if value is not None else '')
    return "'"+v if v.lstrip().startswith(('=','+','-','@')) or v.startswith(('\t','\r','\n')) else v


def export(db,file):
    write=csv.writer(file).writerow
    write(('Journal','Timestamp','Source','Staff','Memo','Account code','Debit INR','Credit INR'))
    for j in db.execute("""SELECT j.ref,j.ts,j.source,j.actor,j.memo,l.code,l.debit,l.credit
        FROM gl_journals j JOIN gl_lines l ON l.journal=j.ref ORDER BY j.ts,j.ref,l.id"""):
        write([csv_cell(v) for v in j[:6]]+[rupees(v) for v in j[6:]])
