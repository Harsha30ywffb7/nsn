"""Encrypted opaque backup storage. Cloud does not receive the decryption passphrase."""
import base64,hashlib,json,re,time
import store as st
from device_crypto import MAGIC,MAX

SERVICE_MAX=17*1024*1024
def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS nsn_device_snapshots (
      slot TEXT NOT NULL, revision INTEGER NOT NULL, envelope BLOB NOT NULL, digest TEXT NOT NULL,
      created INTEGER NOT NULL, PRIMARY KEY(slot,revision))""")
def response(db,path,data):
    slot=data.get('slot')
    if not isinstance(slot,str) or not re.fullmatch('[a-z0-9][a-z0-9-]{0,39}',slot):raise ValueError('Invalid sync slot.')
    if path=='/counter/device/latest':
        row=db.execute("SELECT revision,envelope,digest,created FROM nsn_device_snapshots WHERE slot=? ORDER BY revision DESC LIMIT 1",(slot,)).fetchone()
        if not row:return {'revision':0}
        return {'revision':row[0],'encrypted':base64.b64encode(row[1]).decode(),'digest':row[2],'created':row[3]}
    if path!='/counter/device/publish':raise ValueError('Unknown sync action.')
    expected=data.get('expected_revision'); payload=data.get('encrypted')
    if type(expected)!=int or not 0<=expected<2**53 or not isinstance(payload,str) or len(payload)>SERVICE_MAX:
        raise ValueError('Invalid revision or encrypted snapshot.')
    blob=base64.b64decode(payload,validate=True)
    if not blob.startswith(MAGIC) or not len(MAGIC)+44<len(blob)<=MAX+len(MAGIC)+44:raise ValueError('Invalid encrypted snapshot.')
    digest=hashlib.sha256(blob).hexdigest()
    with st.tx(db):
        latest=db.execute("SELECT revision,digest FROM nsn_device_snapshots WHERE slot=? ORDER BY revision DESC LIMIT 1",(slot,)).fetchone()
        revision=latest[0] if latest else 0
        if latest and latest[1]==digest:return {'revision':revision,'unchanged':True}
        if revision!=expected:return {'revision':revision,'conflict':True}
        db.execute("INSERT INTO nsn_device_snapshots VALUES(?,?,?,?,?)",(slot,revision+1,blob,digest,int(time.time())))
        db.execute("DELETE FROM nsn_device_snapshots WHERE slot=? AND revision<=?",(slot,revision-2))
    return {'revision':revision+1}
