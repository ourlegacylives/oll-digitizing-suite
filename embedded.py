import tkinter as tk
class Embedded(tk.Frame):
    def __init__(self, master):
        super().__init__(master); self.root=master.winfo_toplevel(); self.jobs=set()
    def title(self,*a): pass
    def geometry(self,*a): pass
    def minsize(self,*a): pass
    def iconphoto(self,*a): pass
    def protocol(self,*a): pass
    def after(self,ms,func=None,*args):
        if func is None:return super().after(ms)
        token=None
        def run():
            self.jobs.discard(token); func(*args)
        token=super().after(ms,run); self.jobs.add(token); return token
    def after_idle(self,func,*args):return self.after('idle',func,*args)
    def dispose(self):
        for job in list(self.jobs):
            try:self.after_cancel(job)
            except tk.TclError:pass
        self.jobs.clear(); super().destroy()
"""Conservative black-screen removal: require sustained near-black and silence."""
import re, subprocess
BLACK_SECONDS=10

def silent_black_ranges(path, exe='ffmpeg', progress=lambda x:None, duration=None):
    # Full-frame black detection; silence is checked across all audio channels.
    cmd=[exe,'-hide_banner','-nostdin','-i',str(path),'-map','0:v:0','-map','0:a:0?','-vf','blackdetect=d=10:pix_th=0.08:pic_th=0.995','-af','silencedetect=n=-45dB:d=0.5','-f','null','-']
    # Disable decoding output encoding overhead; parse diagnostic timestamps.
    import tempfile
    with tempfile.TemporaryFile() as log:
        p=subprocess.Popen(cmd[:-3]+['-progress','pipe:1','-nostats']+cmd[-3:],stdout=subprocess.PIPE,stderr=log,text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        with p.stdout:
            for line in p.stdout:
                if duration and line.startswith('out_time_us='):
                    try: progress(min(99,100*int(line.split('=',1)[1])/1e6/duration))
                    except ValueError: pass
        if p.wait(): raise RuntimeError('Blank-screen analysis failed; original retained.')
        log.seek(0); s=log.read().decode(errors='replace')
    progress(100)
    blacks=[(float(a),float(b)) for a,b in re.findall(r'black_start:([\d.]+)\s+black_end:([\d.]+)',s)]
    if not re.search(r'Stream #.*Audio:',s): return blacks
    silences=[]; start=None
    for m in re.finditer(r'silence_(start|end):\s*(-?[\d.]+)',s):
        if m[1]=='start': start=float(m[2])
        elif start is not None: silences.append((start,float(m[2])));start=None
    return [(max(a,c),min(b,d)) for a,b in blacks for c,d in silences if min(b,d)-max(a,c)>=BLACK_SECONDS]
