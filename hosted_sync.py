"""Read-only hosted stamp activity, cached locally without modifying either loyalty ledger."""
import sqlite3
import re
import time
from contextlib import closing
import store as st

HEX32=re.compile(r'[a-f0-9]{32}')
HEX64=re.compile(r'[a-f0-9]{64}')

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hosted_claim_cache(
        host TEXT NOT NULL,sale_key TEXT NOT NULL,claimed_at INTEGER NOT NULL,
        PRIMARY KEY(host,sale_key))""")
    db.execute("""CREATE TABLE IF NOT EXISTS hosted_claim_cursors(
        host TEXT PRIMARY KEY,feed_id TEXT NOT NULL,cursor INTEGER NOT NULL,last_check INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hosted_bill_map(
        host TEXT NOT NULL,sale_key TEXT NOT NULL,ref TEXT NOT NULL,
        PRIMARY KEY(host,sale_key),UNIQUE(host,ref))""")

def register_ref(db,client,ref):
    db.execute("INSERT OR IGNORE INTO hosted_bill_map VALUES(?,?,?)",(client.base,client.sale_key(ref),ref))

def sync(path,client,max_pages=20):
    with closing(sqlite3.connect(path,timeout=8,isolation_level=None)) as db:
        init(db)
        host=client.base
        row=db.execute('SELECT feed_id,cursor FROM hosted_claim_cursors WHERE host=?',(host,)).fetchone()
        feed,cursor=row or ('',0)
        refs=db.execute("""SELECT a.ref FROM hosted_receipt_attempts a 
         WHERE NOT EXISTS (SELECT 1 FROM hosted_bill_map b WHERE b.host=? AND b.ref=a.ref)""",(host,)).fetchall()
        with st.tx(db):
            for (ref,) in refs:register_ref(db,client,ref)
        received=0;reset=False;more=False
        for _ in range(max_pages):
            result=client.claims(cursor,feed)
            got=result.get('feed_id','')
            if not isinstance(got,str) or not HEX32.fullmatch(got):
                raise st.Problem('Online claim history is unavailable. Update the Hosted Rewards service and retry.')
            if result.get('reset'):
                if reset:raise st.Problem('The hosted claim history changed during refresh. Try again.')
                feed=got;cursor=0;reset=True;more=True
                continue
            if feed and got!=feed:raise st.Problem('The hosted claim history changed. Try again.')
            rows=result.get('events')
            if not isinstance(rows,list) or len(rows)>100:raise st.Problem('Online claims did not return a valid page.')
            more=result.get('more')
            if type(more)!=bool or more and not rows:raise st.Problem('Online claims did not return a valid page.')
            validated=[]
            for row in rows:
                if not isinstance(row,dict):raise st.Problem('A claim record was not valid.')
                seq=row.get('seq');sale=row.get('sale_key');ts=row.get('claimed_at')
                if type(seq)!=int or not cursor<seq<=2**53-1 or not isinstance(sale,str) or not HEX64.fullmatch(sale) or type(ts)!=int or not 0<ts<4102444800:
                    raise st.Problem('A claim record was not valid.')
                cursor=seq
                validated.append((host,sale,ts))
            with st.tx(db):
                for v in validated:
                    received+=db.execute("INSERT OR IGNORE INTO hosted_claim_cache VALUES(?,?,?)",v).rowcount
                db.execute("""INSERT INTO hosted_claim_cursors VALUES(?,?,?,?)
                   ON CONFLICT(host) DO UPDATE SET feed_id=excluded.feed_id,cursor=excluded.cursor,last_check=excluded.last_check""",
                            (host,got,cursor,int(time.time())))
            feed=got
            if not more:break
        return received,more

def history(db,host,limit=200):
    return db.execute("""SELECT a.claimed_at,m.ref,b.phone,c.name
      FROM hosted_claim_cache a LEFT JOIN hosted_bill_map m ON m.host=a.host AND m.sale_key=a.sale_key
      LEFT JOIN counter_bills b ON b.ref=m.ref LEFT JOIN customers c ON c.phone=b.phone
      WHERE a.host=? ORDER BY a.claimed_at DESC,a.sale_key DESC LIMIT ?""",(host,limit)).fetchall()
