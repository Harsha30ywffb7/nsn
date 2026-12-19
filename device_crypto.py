"""Versioned AES-256-GCM snapshots with a passphrase that never leaves the counter."""
import ctypes as c
import hashlib,os,secrets

MAGIC=b'NSN-DEVICE\x01'
MAX=12*1024*1024
class Info(c.Structure):
    _fields_=[('cbSize',c.c_uint32),('dwInfoVersion',c.c_uint32),('pbNonce',c.c_void_p),('cbNonce',c.c_uint32),
    ('pbAuthData',c.c_void_p),('cbAuthData',c.c_uint32),('pbTag',c.c_void_p),('cbTag',c.c_uint32),
    ('pbMacContext',c.c_void_p),('cbMacContext',c.c_uint32),('cbAAD',c.c_uint32),('cbData',c.c_uint64),('dwFlags',c.c_uint32)]
def _native(key,nonce,header,data,tag=None):
    decrypt=tag is not None
    dll=c.WinDLL('bcrypt.dll')
    H=c.c_void_p; U=c.c_uint32; W=c.c_wchar_p; P=c.POINTER
    defs={'BCryptOpenAlgorithmProvider':[P(H),W,W,U], 'BCryptSetProperty':[H,W,H,U,U],
          'BCryptGenerateSymmetricKey':[H,P(H),H,U,H,U,U],
          'BCryptEncrypt':[H,H,U,H,H,U,H,U,P(U),U], 'BCryptDecrypt':[H,H,U,H,H,U,H,U,P(U),U],
          'BCryptDestroyKey':[H],'BCryptCloseAlgorithmProvider':[H,U]}
    for n,t in defs.items():
        f=getattr(dll,n);f.argtypes=t;f.restype=c.c_int32
    def okay(status):
        if status<0:raise ValueError('Could not authenticate the encrypted backup. Check the passphrase and file.')
    alg=H(); k=H()
    noncebuf=c.create_string_buffer(nonce); abuf=c.create_string_buffer(header)
    tagbuf=c.create_string_buffer(tag,16) if decrypt else c.create_string_buffer(16)
    keybuf=c.create_string_buffer(key,32); inp=c.create_string_buffer(data);out=c.create_string_buffer(len(data))
    mode=c.create_unicode_buffer('ChainingModeGCM');length=U()
    auth=Info(c.sizeof(Info),1,c.addressof(noncebuf),12,c.addressof(abuf),len(header),c.addressof(tagbuf),16)
    try:
        okay(dll.BCryptOpenAlgorithmProvider(c.byref(alg),'AES',None,0))
        okay(dll.BCryptSetProperty(alg,'ChainingMode',mode,c.sizeof(mode),0))
        okay(dll.BCryptGenerateSymmetricKey(alg,c.byref(k),None,0,keybuf,32,0))
        f=dll.BCryptDecrypt if decrypt else dll.BCryptEncrypt
        okay(f(k,inp,len(data),c.byref(auth),None,0,out,len(data),c.byref(length),0))
        return out.raw[:length.value]+(b'' if decrypt else tagbuf.raw)
    finally:
        c.memset(keybuf,0,32)
        if k:dll.BCryptDestroyKey(k)
        if alg:dll.BCryptCloseAlgorithmProvider(alg,0)

def _platform(key,nonce,header,data,tag=None):
    if os.name=='nt':return _native(key,nonce,header,data,tag)
    # Only for cloud-side development tests; Windows uses its native AES-GCM.
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        return AESGCM(key).encrypt(nonce,data,header) if tag is None else AESGCM(key).decrypt(nonce,data+tag,header)
    except InvalidTag as exc:raise ValueError('Wrong passphrase or damaged encrypted backup.') from exc

def _key(passphrase,salt):
    if not isinstance(passphrase,str) or not 14<=len(passphrase)<=128:
        raise ValueError('Use a handwritten backup passphrase of 14 to 128 characters.')
    return hashlib.scrypt(passphrase.encode(),salt=salt,n=2**15,r=8,p=1,maxmem=64*1024*1024,dklen=32)
def encrypt(data,passphrase):
    if not 1<=len(data)<=MAX:raise ValueError('This snapshot is empty or over the 12 MB safety limit.')
    salt=secrets.token_bytes(16);nonce=secrets.token_bytes(12);header=MAGIC+salt+nonce
    return header+_platform(_key(passphrase,salt),nonce,header,data)
def decrypt(blob,passphrase):
    split=len(MAGIC)+28
    if not blob.startswith(MAGIC) or not split+16<len(blob)<=split+16+MAX:
        raise ValueError('This is not an NSN encrypted device snapshot.')
    salt=blob[len(MAGIC):len(MAGIC)+16];nonce=blob[len(MAGIC)+16:split]
    return _platform(_key(passphrase,salt),nonce,blob[:split],blob[split:-16],blob[-16:])
