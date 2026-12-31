"""Windows current-user DPAPI trial key store. Never include this directory in result exports."""
import os, json, base64, re, ctypes
from pathlib import Path

def require_windows():
    if os.name != 'nt' or not os.environ.get('LOCALAPPDATA'):
        raise RuntimeError('Live key retention requires Windows and LOCALAPPDATA.')

def key_path(run_id):
    require_windows()
    if not re.fullmatch('[0-9a-f]{32}',run_id):raise ValueError('Invalid run ID')
    return Path(os.environ['LOCALAPPDATA'])/'DPC7_EMR_Benchmark_AES192'/'keys'/f'{run_id}.dpapi'

def dpapi(data, protect):
    require_windows()
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_=[('cbData',wintypes.DWORD),('pbData',ctypes.POINTER(ctypes.c_ubyte))]
    buf=(ctypes.c_ubyte*len(data)).from_buffer_copy(data)
    src=Blob(len(data),ctypes.cast(buf,ctypes.POINTER(ctypes.c_ubyte)));out=Blob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    fn=crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    fn.argtypes=[ctypes.POINTER(Blob),wintypes.LPCWSTR if protect else ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    fn.restype=wintypes.BOOL
    kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:return ctypes.string_at(out.pbData,out.cbData)
    finally:kernel.LocalFree(ctypes.cast(out.pbData,ctypes.c_void_p))

def save_key(run_id,category,keys,address,genesis):
    p=key_path(run_id);p.parent.mkdir(parents=True,exist_ok=True)
    obj={'run_id':run_id,'category':category,'address':address.lower(),'genesis':genesis.lower(),'keys':{k:base64.b64encode(v).decode('ascii') for k,v in keys.items()}}
    encrypted=dpapi(json.dumps(obj).encode(),True)
    with p.open('xb') as f:f.write(encrypted)

def load_key(run_id,category,address,genesis):
    p=key_path(run_id)
    if not p.is_file():raise RuntimeError('Trial key not found. Previous trials without --retain-live-key cannot be recovered; rerun S2 in a separate results root.')
    obj=json.loads(dpapi(p.read_bytes(),False))
    if (obj['run_id'],obj['category'],obj['address'],obj['genesis'])!=(run_id,category,address.lower(),genesis.lower()):raise ValueError('Key binding mismatch')
    keys={k:base64.b64decode(v,validate=True) for k,v in obj['keys'].items()}
    expected={'personal':{'cipher':32},'treatment':{'cipher':24},'history':{'cipher':16}}[category]
    if {k:len(v) for k,v in keys.items()}!=expected:raise ValueError('Invalid key lengths')
    return keys
