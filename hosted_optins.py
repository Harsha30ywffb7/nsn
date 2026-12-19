"""Hosted Rewards WhatsApp opt-ins. No promotion consent or real sends."""
import re, secrets, time
import store as st

ALIAS=re.compile(r'[a-f0-9]{64}')
def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hosted_whatsapp_preferences (
       member TEXT PRIMARY KEY REFERENCES customers(phone), allowed INTEGER NOT NULL CHECK(allowed IN (0,1)),
       updated INTEGER NOT NULL, source TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hosted_whatsapp_events (
       seq INTEGER PRIMARY KEY AUTOINCREMENT, member TEXT NOT NULL, allowed INTEGER NOT NULL, updated INTEGER NOT NULL)""")
    db.execute("INSERT OR IGNORE INTO settings VALUES ('whatsapp_consent_feed',?)",(secrets.token_hex(16),))

def set_choice(db,member,allowed,ts,source):
    if type(allowed)!=bool or not ALIAS.fullmatch(member) or source not in ('receipt_enrolment','customer_card'):
        raise ValueError('Invalid Rewards preferences.')
    with st.tx(db):
        previous=db.execute("SELECT allowed FROM hosted_whatsapp_preferences WHERE member=?",(member,)).fetchone()
        if previous and bool(previous[0])==allowed:return
        db.execute("""INSERT INTO hosted_whatsapp_preferences VALUES(?,?,?,?)
           ON CONFLICT(member) DO UPDATE SET allowed=excluded.allowed,updated=excluded.updated,source=excluded.source""",
                   (member,int(allowed),ts,source))
        db.execute("INSERT INTO hosted_whatsapp_events(member,allowed,updated) VALUES(?,?,?)",(member,int(allowed),ts))

def status(db,member):
    if not isinstance(member,str) or not ALIAS.fullmatch(member):raise ValueError('Invalid member.')
    row=db.execute("SELECT allowed,updated FROM hosted_whatsapp_preferences WHERE member=?",(member,)).fetchone()
    return {'allowed':bool(row[0]) if row else False,'updated':row[1] if row else None}

def feed(db,values):
    after=values.get('after',0)
    if type(after)!=int or not 0<=after<2**53:raise ValueError('Invalid cursor.')
    epoch=db.execute("SELECT value FROM settings WHERE key='whatsapp_consent_feed'").fetchone()[0]
    with st.tx(db):
        latest=db.execute("SELECT coalesce(max(seq),0) FROM hosted_whatsapp_events").fetchone()[0]
        if values.get('feed_id') not in ('',None,epoch) or after>latest:
            return {'feed_id':epoch,'reset':True,'events':[],'more':False}
        rows=db.execute("""SELECT seq,member,allowed,updated FROM hosted_whatsapp_events
                          WHERE seq>? ORDER BY seq LIMIT 101""",(after,)).fetchall()
    return {'feed_id':epoch,'events':[dict(x) for x in rows[:100]],'more':len(rows)>100}
