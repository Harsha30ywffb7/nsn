import base64,sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import desk_sales
import device_crypto as cry
import device_sync as sync
import device_vault as vault

PHRASE="fictional purpose-only encryption phrase"
class VaultTest(unittest.TestCase):
 def test_envelope_authenticates_bytes_passphrase_and_metadata(self):
    ciphertext=cry.encrypt(b'fictional inventory',PHRASE)
    self.assertNotIn(b'fictional inventory',ciphertext)
    self.assertEqual(cry.decrypt(ciphertext,PHRASE),b'fictional inventory')
    for altered,pw in ((ciphertext,'a different long pass phrase'),(ciphertext[:-1]+bytes([ciphertext[-1]^1]),PHRASE)):
        with self.assertRaises(ValueError):cry.decrypt(altered,pw)
 def test_snapshot_handover_and_stale_upload(self):
    with TemporaryDirectory() as root:
     a=Path(root)/'original.sqlite';b=Path(root)/'second.sqlite'
     for path in (a,b):
      with closing(sqlite3.connect(path,isolation_level=None)) as db:
       db.row_factory=sqlite3.Row
       desk_sales.init(db)
       db.execute("UPDATE settings SET value='https://rewards.example.com' WHERE key='hosted_rewards_host'")
       db.execute("UPDATE settings SET value='dummy-secret-string' WHERE key='hosted_rewards_key'")
       db.execute("INSERT INTO sessions VALUES('not-a-real-session','staff','staff','csrf',123)")
     with closing(sqlite3.connect(':memory:',isolation_level=None)) as remote:
      vault.init(remote)
      class Client:
       base='https://rewards.example.com'
       def call(self,path,data):
        if path=='/counter/health':return dict(service='nsn-hosted-rewards',mode='test')
        return vault.response(remote,path,data)
      c=Client()
      with self.assertRaises(ValueError):sync.upload(a,c,'shop',PHRASE,False)
      self.assertEqual(sync.upload(a,c,'shop',PHRASE,True),1)
      with self.assertRaisesRegex(ValueError,'newer snapshot'):sync.upload(b,c,'shop',PHRASE,True)
      plain,rev=sync.fetch(c,'shop',PHRASE,True)
      self.assertEqual(rev,1)
      dest=sync.restore_copy(root,'restored',True,plain,c.base,'shop',rev)
      with closing(sqlite3.connect(dest)) as db:
       self.assertFalse(db.execute("SELECT count(*) FROM settings WHERE key='hosted_rewards_key'").fetchone()[0])
       self.assertFalse(db.execute("SELECT count(*) FROM sessions").fetchone()[0])
      with self.assertRaises(FileExistsError):sync.restore_copy(root,'restored',True,plain,c.base,'shop',rev)
      self.assertEqual(sync.upload(dest,c,'shop',PHRASE,True),2)
      with self.assertRaisesRegex(ValueError,'newer snapshot'):sync.upload(a,c,'shop',PHRASE,True)
 def test_api_accepts_encrypted_snapshot_only_with_shop_key(self):
    import hosted_rewards
    import threading,json
    from http.client import HTTPConnection
    h='rewards.demo.invalid'; key='3a'*32
    with TemporaryDirectory() as root:
     s=hosted_rewards.server(Path(root)/'cloud.sqlite',h,key,0)
     w=threading.Thread(target=s.serve_forever,daemon=True);w.start()
     def put(route,v,k):
      c=HTTPConnection('127.0.0.1',s.server_port,timeout=8)
      try:
       c.request('POST',route,json.dumps(v),{'Host':h,'Authorization':'Bearer '+k})
       r=c.getresponse();return r.status,json.loads(r.read())
      finally:c.close()
     try:
      route='/counter/device/publish'
      payload={'slot':'counter-01','expected_revision':0,'encrypted':base64.b64encode(cry.encrypt(b'DEMO DATA',PHRASE)).decode()}
      self.assertEqual(put(route,payload,'no')[0],403)
      self.assertEqual(put(route,dict(payload,encrypted=base64.b64encode(b'plain').decode()),key)[0],400)
      self.assertEqual(put(route,payload,key),(200,{'revision':1}))
      rc,body=put('/counter/device/latest',{'slot':'counter-01'},key)
      self.assertEqual(rc,200)
      self.assertNotIn('DEMO DATA',json.dumps(body))
      self.assertEqual(cry.decrypt(base64.b64decode(body['encrypted']),PHRASE),b'DEMO DATA')
     finally:s.shutdown();s.server_close();w.join(2)
