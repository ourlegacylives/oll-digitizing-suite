"""Read-only Windows CD-DA extraction using documented CDROM IOCTLs."""
import ctypes as C
from ctypes import wintypes as W
import os, struct, wave, time, uuid
from contextlib import contextmanager

@contextmanager
def drive(root):
    if os.name != 'nt': raise OSError('Audio CD extraction requires Windows.')
    k=C.WinDLL('kernel32',use_last_error=True)
    k.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,C.c_void_p,W.DWORD,W.DWORD,W.HANDLE]; k.CreateFileW.restype=W.HANDLE
    k.CloseHandle.argtypes=[W.HANDLE]; k.CloseHandle.restype=W.BOOL
    k.DeviceIoControl.argtypes=[W.HANDLE,W.DWORD,C.c_void_p,W.DWORD,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),C.c_void_p]; k.DeviceIoControl.restype=W.BOOL
    h=k.CreateFileW('\\\\.\\'+str(root)[:2],0x80000000,3,None,3,0,None)
    if h==C.c_void_p(-1).value: raise C.WinError(C.get_last_error())
    def ioctl(code, data, size):
        buf=C.create_string_buffer(size); count=W.DWORD(); inp=C.create_string_buffer(data) if data else None
        if not k.DeviceIoControl(h,code,inp,len(data),buf,size,C.byref(count),None): raise C.WinError(C.get_last_error())
        return buf.raw[:count.value]
    try: yield ioctl
    finally: k.CloseHandle(h)

def parse_toc(data):
    if len(data)<4: raise OSError('Invalid CD table of contents.')
    first,last=data[2:4]; n=last-first+1
    if not 1<=n<=99 or len(data)<4+8*(n+1): raise OSError('Incomplete CD table of contents.')
    rows=[]
    for i in range(n+1):
        r=data[4+i*8:12+i*8]; m,s,f=r[5:8]; rows.append((r[2],r[1]&4,(m*60+s)*75+f-150))
    if [r[0] for r in rows[:-1]] != list(range(first,last+1)) or rows[-1][0]!=0xAA:
        raise OSError('CD table of contents has missing or invalid track numbers.')
    if any(a[2]>=b[2] for a,b in zip(rows,rows[1:])):
        raise OSError('CD table of contents has invalid track boundaries.')
    if any(start<0 for _,flags,start in rows[:-1] if not flags):
        raise OSError('Invalid audio track start.')
    return {t:(start,rows[i+1][2]) for i,(t,flags,start) in enumerate(rows[:-1]) if not flags}

def mci_track_count(root):
    # Independent Windows multimedia track count; unavailable on some drives.
    if os.name != 'nt': return None
    fn=C.WinDLL('winmm').mciSendStringW
    fn.argtypes=[W.LPCWSTR,W.LPWSTR,W.UINT,W.HWND]; fn.restype=W.DWORD
    alias='ollcd'+uuid.uuid4().hex
    def send(command):
        buf=C.create_unicode_buffer(128)
        if fn(command,buf,len(buf),None): raise OSError('Windows multimedia CD query failed.')
        return buf.value.strip()
    try:
        send(f'open {str(root)[:2]} type cdaudio alias {alias} shareable')
    except OSError: return None
    try:
        return int(send(f'status {alias} number of tracks'))
    except (OSError,ValueError): return None
    finally:
        try: send(f'close {alias}')
        except OSError: pass

def tracks(root):
    with drive(root) as io:
        data=io(0x24000,b'',804)
        toc=parse_toc(data)
    count=mci_track_count(root)
    if count is not None and count != data[3]-data[2]+1:
        raise OSError(f'CD track count mismatch: drive table reports {data[3]-data[2]+1}, Windows multimedia reports {count}. No incomplete export will be saved.')
    return toc

class DiscReadError(OSError):
    """A block could not be recovered without inventing audio samples."""

def read_audio_block(io, pos, maximum, check, retry=lambda *_:None, pause=time.sleep):
    """Try a normal CD-DA transfer, then smaller blocks if the drive struggles."""
    n=maximum
    while True:
        attempts=5 if n==1 else 2
        for attempt in range(attempts):
            check()
            try:
                raw=io(0x2403e,struct.pack('<qII',pos*2048,n,2),n*2352)
                if len(raw)!=n*2352:raise OSError('Short audio read.')
                return raw,n
            except OSError as exc:
                last=exc
                if attempt+1<attempts:
                    retry(pos,n,attempt+1)
                    check();pause(.20 if n>1 else .40*(attempt+1));check()
        if n==1:
            raise DiscReadError(
                f'Could not read audio sector {pos}. The disc or drive returned a read error after retries. '
                f'Clean and reinsert the disc, or try a different drive. Original error: {last}'
            ) from last
        n=max(1,n//2)
        retry(pos,n,0)

def extract(root,track,target,check,progress,retry=lambda *_:None,expected_range=None):
    with drive(root) as io:
        toc=parse_toc(io(0x24000,b'',804))
        if track not in toc: raise OSError('Audio track not found. Reinsert the original disc.')
        start,end=toc[track]
        if expected_range is not None and (start,end)!=tuple(expected_range):
            raise OSError('The audio track boundaries have changed. Reinsert the original disc.')
        pos=start
        with wave.open(str(target),'wb') as wav:
            wav.setparams((2,2,44100,0,'NONE','not compressed'))
            while pos<end:
                check()
                try:
                    raw,n=read_audio_block(io,pos,min(16,end-pos),check,retry)
                except DiscReadError as exc:
                    raise DiscReadError(f'Track {track:02}: {exc}') from exc
                # Never insert silence or skip sectors. A successful track is
                # written and verified at its full expected length.
                wav.writeframesraw(raw);pos+=n;progress((pos-start)/(end-start))
