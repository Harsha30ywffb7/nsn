"""Owner-controlled encrypted device handover; no simultaneous edit/merge."""
import base64,hashlib,json,re,sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import device_crypto as crypto
import hosted_client

CLEAN=('hosted_rewards_key','hosted_rewards_host','mobile_rewards_host')
STATE='device_snapshot_state'
def checked_mode(client,test):
    h=client.call('/counter/health',{})
    if h.get('service')!='nsn-hosted-rewards' or h.get('mode')!=('test' if test else 'shop'):
        raise ValueError('The server must be the dedicated test or shop deployment matching this business file.')
def snapshot(path):
    with TemporaryDirectory() as d:
        stage=Path(d)/'stage.sqlite'
        with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=8)) as source, closing(sqlite3.connect(stage)) as copy:
            source.backup(copy)
            copy.execute('PRAGMA trusted_schema=OFF')
            old=dict(copy.execute("SELECT key,value FROM settings WHERE key IN ('hosted_rewards_host','hosted_rewards_key')"))
            if old.get('hosted_rewards_host') and old.get('hosted_rewards_key'):
                hint=json.dumps({'base':old['hosted_rewards_host'],'key_digest':hashlib.sha256(old['hosted_rewards_key'].encode()).hexdigest()})
                copy.execute("INSERT OR REPLACE INTO settings VALUES('device_hosted_hint',?)",(hint,))
            copy.executemany('DELETE FROM settings WHERE key=?',[(k,) for k in (*CLEAN,STATE)])
            copy.execute("DELETE FROM sessions")
            copy.execute("DELETE FROM attempts")
            mode=copy.execute("PRAGMA journal_mode").fetchone()[0]
            copy.commit()
            if mode=='wal':copy.execute('PRAGMA journal_mode=DELETE')
            copy.execute('VACUUM')
        if stage.stat().st_size>crypto.MAX:raise ValueError('This snapshot exceeds 12 MB. Use the unencrypted database backup instead and protect it separately.')
        return stage.read_bytes()
def state(path):
    with closing(sqlite3.connect(path)) as db:
        row=db.execute('SELECT value FROM settings WHERE key=?',(STATE,)).fetchone()
    return json.loads(row[0]) if row else {}
def remember(path,base,slot,rev):
    with closing(sqlite3.connect(path)) as db:
        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(STATE,json.dumps({'base':base,'slot':slot,'revision':rev})))
        db.commit()
def upload(path,client,slot,phrase,test):
    checked_mode(client,test)
    old=state(path)
    rev=old.get('revision',0) if old.get('base')==client.base and old.get('slot')==slot else 0
    blob=crypto.encrypt(snapshot(path),phrase)
    response=client.call('/counter/device/publish',dict(slot=slot,expected_revision=rev,encrypted=base64.b64encode(blob).decode()))
    if response.get('conflict'):
        raise ValueError('A newer snapshot already exists. Download it into a new business file; nothing was overwritten.')
    n=response.get('revision')
    if type(n)!=int or n<=0:raise ValueError('Server did not confirm the snapshot.')
    remember(path,client.base,slot,n)
    return n
def fetch(client,slot,phrase,test):
    checked_mode(client,test)
    response=client.call('/counter/device/latest',{'slot':slot})
    rev=response.get('revision')
    if not rev:raise ValueError('No device snapshot found in that slot.')
    if type(rev)!=int or rev<1:raise ValueError('Invalid backup revision.')
    encoded=response.get('encrypted','')
    if not isinstance(encoded,str) or len(encoded)>17*1024*1024:raise ValueError('Backup is invalid or too large.')
    ciphertext=base64.b64decode(encoded,validate=True)
    if hashlib.sha256(ciphertext).hexdigest()!=response.get('digest'):raise ValueError('Encrypted download is incomplete or corrupt.')
    return crypto.decrypt(ciphertext,phrase),rev
def restore_copy(root,key,test,plaintext,base,slot,revision):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,29}',key):raise ValueError('Use a new lowercase business key with letters, digits or hyphens.')
    target=Path(root)/key
    dest=target/('counter-test.sqlite3' if test else 'counter.sqlite3')
    with TemporaryDirectory() as d:
        staged=Path(d)/'incoming.sqlite'
        staged.write_bytes(plaintext)
        with closing(sqlite3.connect(staged.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            db.execute('PRAGMA trusted_schema=OFF')
            tab={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {'pos_sales','pos_items','users','settings','billing_policy'}<=tab or db.execute('PRAGMA quick_check').fetchone()[0]!='ok':
                raise ValueError('This is not an intact NSN Billing snapshot.')
        target.mkdir(parents=False,exist_ok=False)
        try:
            with dest.open('xb') as f:f.write(staged.read_bytes())
            remember(dest,base,slot,revision)
        except BaseException:
            dest.unlink(missing_ok=True)
            try:target.rmdir()
            except OSError:pass
            raise
    return dest

def show(desk,p):
    if desk.role!='owner':
        ttk.Label(p,text='Owner access required.').pack(anchor='w');return
    desk.heading(p,'Device handover','Move an encrypted copy from one counter to another. This does not merge two counters editing stock or bills at the same time.')
    visible=state(desk.path)
    hostname,_=desk.entry(p,'HTTPS snapshot server',desk.cfg('hosted_rewards_host') or visible.get('base',''))
    key,_=desk.entry(p,'Server connection key', '',secret=True)
    slot,_=desk.entry(p,'Shared slot name',visible.get('slot',desk.firm))
    passphrase,_=desk.entry(p,'Separate encryption passphrase (not sent to server)', '',secret=True)
    ttk.Label(p,text='Use the same slot and passphrase on the other counter. Do not keep billing from both copies. Upload sends an encrypted copy of the whole business file, excluding active sessions and server connection settings.',wraplength=720).pack(anchor='w',pady=7)
    def client():
        if not re.fullmatch('[a-z0-9][a-z0-9-]{0,39}',slot.get().strip()):raise ValueError('Use lowercase letters, digits and hyphens for the shared slot.')
        return hosted_client.Client(hostname.get(),key.get() or desk.cfg('hosted_rewards_key'))
    def put():
        c=client()
        if not messagebox.askyesno('Publish encrypted snapshot','Upload an encrypted backup of this business to the selected server? Stop billing here before starting on the other device.',parent=desk.root):return
        rev=upload(desk.path,c,slot.get().strip(),passphrase.get(),desk.test)
        passphrase.set('');key.set('')
        messagebox.showinfo('Snapshot confirmed',f'Revision {rev} is saved. Open Device handover on the other device and restore as a new business.',parent=desk.root)
    def get():
        c=client();name=simpledialog.askstring('New business file','Enter a new key for the restored business (do not use an existing key):',parent=desk.root)
        if not name:return
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,29}',name):raise ValueError('Use a lowercase business key with letters, digits or hyphens.')
        if (desk.family_home/name).exists():
            raise ValueError('This business key is already in use. The existing file was not changed.')
        plain,rev=fetch(c,slot.get().strip(),passphrase.get(),desk.test)
        restore_copy(desk.family_home,name,desk.test,plain,c.base,slot.get().strip(),rev)
        passphrase.set('');key.set('')
        messagebox.showinfo('Copy restored',f'Revision {rev} is in {name}. Sign out, choose that business file and use its own owner password. Reconnect any hosted services separately.',parent=desk.root)
    ttk.Button(p,text='Publish encrypted snapshot…',command=put).pack(anchor='w')
    ttk.Button(p,text='Restore into a new business…',command=get).pack(anchor='w',pady=5)
