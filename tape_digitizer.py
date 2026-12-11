import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
import subprocess as sp, threading, queue, shutil, re, os, json, time, uuid, sys
import numpy as np
from embedded import silent_black_ranges
from PIL import Image, ImageTk
ROOT=Path(__file__).resolve().parent
BG='#101521'; PANEL='#1b2434'; FIELD='#2b384d'; NAVY='#1c2754'; GOLD='#f9b43b'; WHITE='#f5f7fc'; MUTED='#aebbd0'
CFG=Path.home()/'.oll-tape.json'
AUTO_STOP=300
FLAGS=getattr(sp,'CREATE_NO_WINDOW',0)
def ffmpeg():
    for p in (ROOT/'bin'/('ffmpeg.exe' if os.name=='nt' else 'ffmpeg'),ROOT/('ffmpeg.exe' if os.name=='nt' else 'ffmpeg'),Path('C:/ffmpeg/bin/ffmpeg.exe')):
        if p.exists(): return str(p)
    return shutil.which('ffmpeg')
def blue(a):
    x=a[::4,::4].astype(np.int16); r,g,b=x[:,:,0],x[:,:,1],x[:,:,2]
    return ((b>90)&(b-r>45)&(b-g>30)).mean()>.995 and max(x.std(axis=(0,1)))<12

def capture_input(source, buffer):
    if sys.platform=='darwin':
        return ['-f','avfoundation','-framerate','30','-i',source]
    return ['-f','dshow','-rtbufsize',buffer,'-i',source]

def source_name(video,audio=None):
    if sys.platform=='darwin':return video.split(' ',1)[0]+':'+(audio.split(' ',1)[0] if audio else 'none')
    return 'video='+video+(':audio='+audio if audio else '')

def devices(exe):
    if sys.platform=='darwin':
        p=sp.run([exe,'-hide_banner','-f','avfoundation','-list_devices','true','-i',''],capture_output=True,text=True,errors='replace',timeout=15)
        v=[];a=[];target=None
        for line in p.stderr.splitlines():
            if 'AVFoundation video devices:' in line:target=v
            elif 'AVFoundation audio devices:' in line:target=a
            elif target is not None:
                m=re.search(r'\[(\d+)\]\s+(.+)$',line)
                if m and not m[2].startswith('Capture screen'):target.append(m[1]+' '+m[2])
        return v,a

    p=sp.run([exe,'-hide_banner','-list_devices','true','-f','dshow','-i','dummy'],capture_output=True,text=True,errors='replace',creationflags=FLAGS)
    v=[]; a=[]
    for line in p.stderr.splitlines():
        m=re.search(r'"(.+)"\s+\((video|audio)\)',line)
        if m: (v if m[2]=='video' else a).append(m[1])
    return v,a

def capture(exe,source,raw,stop,events):
    # FFmpeg writes a recoverable Matroska master while sending a small preview to stdout.
    cmd=[exe,'-hide_banner','-loglevel','warning','-y',*capture_input(source,'256M'),'-map','0:v:0','-map','0:a:0','-c:v','libx264','-preset','ultrafast','-crf','16','-pix_fmt','yuv420p','-af','aresample=async=1000:first_pts=0','-c:a','aac','-b:a','256k','-ar','48000',str(raw),'-map','0:v:0','-vf','fps=25,scale=480:270:force_original_aspect_ratio=decrease,pad=480:270:(ow-iw)/2:(oh-ih)/2','-an','-pix_fmt','rgb24','-f','rawvideo','pipe:1']
    with open(raw.with_suffix('.log'),'wb') as log:
        p=sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,stderr=log,creationflags=FLAGS)
        def watch():
            while p.poll() is None:
                if stop.wait(.1):
                    try: p.stdin.write(b'q\n'); p.stdin.flush()
                    except OSError: pass
                    return
        threading.Thread(target=watch,daemon=True).start()
        blue_since=None; seen=False; last_notice=-1
        while True:
            data=p.stdout.read(480*270*3)
            if len(data)!=480*270*3: break
            frame=np.frombuffer(data,dtype=np.uint8).reshape(270,480,3)
            # Remove only black padding at the edges of the preview.
            active=(frame.max(axis=2)>35)
            cols=np.where(active.mean(axis=0)>.8)[0]; rows=np.where(active.mean(axis=1)>.5)[0]
            crop=frame[rows[0]:rows[-1]+1,cols[0]:cols[-1]+1] if len(cols)>100 and len(rows)>100 else frame
            blank=blue(crop)
            now=time.monotonic()
            if blank:
                if blue_since is None: blue_since=now
                elapsed=int(now-blue_since)
                if seen and elapsed>=AUTO_STOP and not stop.is_set():
                    events.put(('auto_stop',None)); stop.set()
                elif elapsed!=last_notice:
                    last_notice=elapsed
                    events.put(('blank_status',f'Blue screen — auto-save in {max(0,AUTO_STOP-elapsed)//60}:{max(0,AUTO_STOP-elapsed)%60:02d}' if seen else 'Waiting for tape footage'))
            else:
                seen=True; blue_since=None; last_notice=-1
            events.put(('preview',(data,blank))) if events.qsize()<4 else None
        code=p.wait()
    if code or not raw.exists() or not stop.is_set():
        detail=raw.with_suffix('.log').read_text(errors='replace')[-3500:]
        raise RuntimeError('Capture stopped unexpectedly. Check that OBS is closed and the selected picture and sound sources are correct.\n\nTechnical details:\n'+detail)

def intervals(raw,pauses,events):
    # Analyze actual recorded timestamps, not preview timing. Keep short blue flashes.
    runs=[]; start=None; end=0; step=1/30
    # Use the existing FFmpeg executable instead of PyAV. Sample at 10 fps.
    step=0.1
    exe=ffmpeg()
    if not exe: raise RuntimeError('FFmpeg is required to save recordings.')
    import tempfile
    with tempfile.TemporaryFile() as log:
        with sp.Popen([exe,'-v','error','-i',str(raw),'-map','0:v:0','-vf','fps=10,scale=160:120','-an','-pix_fmt','rgb24','-f','rawvideo','pipe:1'],stdout=sp.PIPE,stderr=log,creationflags=FLAGS) as proc:
            i=0
            while True:
                data=proc.stdout.read(160*120*3)
                if not data: break
                if len(data)!=160*120*3: raise RuntimeError('Incomplete video frame during analysis.')
                t=i*step; end=t+step
                if blue(np.frombuffer(data,dtype=np.uint8).reshape(120,160,3)):
                    if start is None: start=t
                elif start is not None:
                    if t-start>=.6: runs.append((start,t))
                    start=None
                if i%100==0: events.put(('status',f'Checking footage… {int(t//60)} min'))
                i+=1
            if proc.wait()!=0:
                log.seek(0); raise RuntimeError('Could not analyze recording: '+log.read().decode(errors='replace')[-2000:])
        if start is not None and end-start>=.6: runs.append((start,end))
    events.put(('status','Checking extended black screens and audio…'))
    runs.extend((max(0,a+.2),min(end,b-.2)) for a,b in silent_black_ranges(raw,exe))
    cuts=sorted(runs+[(max(0,a),min(end,b)) for a,b in pauses]); keep=[]; pos=0
    for a,b in cuts:
        if b<=pos: continue
        if a>pos: keep.append((pos,a))
        pos=max(pos,b)
    if end>pos: keep.append((pos,end))
    return keep

def export(exe,raw,out,pauses,events):
    keep=intervals(raw,pauses,events)
    if not keep: raise RuntimeError('No usable footage found. The original capture is kept for review.')
    # Each piece uses identical encoding settings, then joins without another encode.
    parts=[]
    for i,(a,b) in enumerate(keep):
        part=raw.parent/f'{raw.stem}-part-{i}.mp4'; parts.append(part)
        events.put(('status',f'Saving footage… {i+1} of {len(keep)}'))
        cmd=[exe,'-v','error','-y','-ss',str(a),'-i',str(raw),'-t',str(b-a),'-vf','bwdif=mode=send_frame:parity=auto:deint=interlaced,scale=trunc(iw*sar/2)*2:ih,setsar=1','-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-b:a','256k','-ar','48000',str(part)]
        sp.run(cmd,check=True,creationflags=FLAGS,capture_output=True)
    listing=raw.parent/f'{raw.stem}-join.txt'; listing.write_text(''.join(f"file '{p.name}'\n" for p in parts),encoding='utf-8')
    temp=out.with_name(out.stem+'.'+uuid.uuid4().hex+'.partial.mp4')
    sp.run([exe,'-v','error','-f','concat','-safe','0','-i',str(listing),'-c','copy','-movflags','+faststart',str(temp)],check=True,creationflags=FLAGS,capture_output=True)
    if not temp.stat().st_size: raise RuntimeError('Saved file is empty.')
    # Windows rename refuses existing destinations.
    if out.exists(): raise RuntimeError('A file with this name already exists. Recovery files were kept.')
    temp.rename(out)
    for p in parts+[listing]: p.unlink(missing_ok=True)

from embedded import Embedded
class App(Embedded):
    def __init__(self, master):
        super().__init__(master); self.title('OLL Tape Digitizing'); self.geometry(f'{min(1000,self.winfo_screenwidth()-80)}x{min(650,self.winfo_screenheight()-110)}'); self.minsize(640,420); self.configure(bg=BG)
        try: self.cfg=json.loads(CFG.read_text())
        except Exception: self.cfg={}
        self.events=queue.Queue(); self.busy=False; self.paused=None; self.pauses=[]; self.stop=threading.Event(); self.exe=ffmpeg(); self.photo=None; self.recording=False; self.preview_stop=None; self.preview_thread=None; self.preview_generation=0
        s=ttk.Style(self); s.theme_use('clam'); s.configure('TButton',background=FIELD,foreground=WHITE,padding=(12,9),font=('Segoe UI',12)); s.configure('Gold.TButton',background=GOLD,foreground=BG,font=('Segoe UI',15,'bold'),padding=(12,10)); s.map('Gold.TButton',background=[('disabled','#766343'),('active','#ffd078')]); s.map('TButton',background=[('disabled','#293344'),('active','#40516b')],foreground=[('disabled','#9ba9bd'),('active',WHITE),('!disabled',WHITE)]); s.map('Gold.TButton',foreground=[('disabled','#d1c6b2'),('!disabled',BG)]); s.configure('TEntry',fieldbackground=FIELD,foreground=WHITE,insertcolor=WHITE,padding=9); s.configure('TCombobox',padding=8)
        h=tk.Frame(self,bg=NAVY,padx=18,pady=6); h.pack(fill='x'); self.logo=tk.PhotoImage(file=str(ROOT/'logo.png')).subsample(2); self.iconphoto(True,self.logo); tk.Label(h,image=self.logo,bg=NAVY).pack(side='left'); t=tk.Frame(h,bg=NAVY); t.pack(side='left',padx=15); self.label(t,'OUR LEGACY LIVES',11,GOLD,NAVY).pack(anchor='w'); self.label(t,'Tape Digitizing',26,WHITE,NAVY).pack(anchor='w')
        body=tk.Frame(self,bg=BG,padx=16,pady=8); body.pack(fill='both',expand=True)
        top=tk.Frame(body,bg=PANEL,padx=12,pady=6); top.pack(fill='x'); self.folder=tk.StringVar(value=self.cfg.get('folder',str(Path.home()/'Videos'))); self.name=tk.StringVar(value=time.strftime('Tape %Y-%m-%d %H-%M')); self.label(top,'Recording name',13).grid(row=0,column=0,sticky='w'); ttk.Entry(top,textvariable=self.name,font=('Segoe UI',14)).grid(row=0,column=1,sticky='ew',padx=12); ttk.Button(top,text='Choose folder',command=self.choose).grid(row=1,column=0,sticky='w',pady=4); self.label(top,self.folder.get(),11,MUTED,textvariable=self.folder).grid(row=1,column=1,sticky='w',padx=12); top.columnconfigure(1,weight=1); ttk.Button(top,text='Open folder',command=self.open_folder).grid(row=1,column=2,sticky='e')
        self.preview_holder=tk.Frame(body,bg='black',height=80); self.preview_holder.pack_propagate(False); self.preview=tk.Label(self.preview_holder,bg='black',fg=WHITE,text='Connecting to capture card…',font=('Segoe UI',15)); self.preview.place(relwidth=1,relheight=1)
        self.status=tk.StringVar(value='Ready to digitize'); self.label(body,'',16,GOLD,BG,textvariable=self.status).pack(anchor='w'); self.clock=tk.StringVar(value=''); self.label(body,'',12,MUTED,BG,textvariable=self.clock).pack(anchor='w')
        bar=tk.Frame(body,bg=BG); bar.pack(fill='x',pady=10); self.start=ttk.Button(bar,text='Start Digitizing',style='Gold.TButton',command=self.begin); self.start.pack(side='left',fill='x',expand=True); self.pause=ttk.Button(bar,text='Pause',command=self.toggle,state='disabled'); self.pause.pack(side='left',padx=8); self.finish=ttk.Button(bar,text='Finish & Save',command=self.end,state='disabled'); self.finish.pack(side='left'); self.settings=ttk.Button(bar,text='Setup',command=self.setup); self.settings.pack(side='right',padx=(8,0)); bar.pack_forget(); bar.pack(side='bottom',fill='x',pady=(6,0)); self.preview_holder.pack(fill='both',expand=True,pady=6); self.protocol('WM_DELETE_WINDOW',self.close); self.after(33,self.poll); self.after(300,self.restart_preview)
    def label(self,p,text,size=12,fg=WHITE,bg=PANEL,**kw): return tk.Label(p,text=text,font=('Segoe UI',size),fg=fg,bg=bg,**kw)
    def stop_preview(self):
        self.preview_generation+=1
        if self.preview_stop: self.preview_stop.set()
        if self.preview_thread and self.preview_thread.is_alive(): self.preview_thread.join(timeout=5)
        return not (self.preview_thread and self.preview_thread.is_alive())
    def restart_preview(self):
        if self.busy:return
        if not self.stop_preview():
            self.status.set('Reconnecting picture…');self.after(2000,self.restart_preview);return
        if not self.exe or not self.cfg.get('video'):
            self.preview.config(image='',text='Connect your capture card, then choose Setup');self.status.set('Waiting for equipment');return
        self.preview.config(image='',text='Connecting to capture card…');self.status.set('Connecting…')
        stop=threading.Event();self.preview_stop=stop;generation=self.preview_generation
        source=source_name(self.cfg['video']);exe=self.exe
        def run():
            proc=None
            try:
                import tempfile
                with tempfile.TemporaryFile() as log:
                    proc=sp.Popen([exe,'-hide_banner','-loglevel','warning',*capture_input(source,'128M'),'-an','-vf','fps=25,scale=480:270:force_original_aspect_ratio=decrease,pad=480:270:(ow-iw)/2:(oh-ih)/2','-pix_fmt','rgb24','-f','rawvideo','pipe:1'],stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=log,creationflags=FLAGS)
                    last_frame=[time.monotonic()]
                    def watch():
                        while not stop.wait(.5) and proc.poll() is None:
                            if time.monotonic()-last_frame[0]>12:break
                        if proc.poll() is None:proc.kill()
                    threading.Thread(target=watch,daemon=True).start()
                    while not stop.is_set():
                        data=proc.stdout.read(480*270*3)
                        if len(data)!=480*270*3:break
                        last_frame[0]=time.monotonic()
                        if self.events.qsize()<4:self.events.put(('idle_preview',(generation,data)))
                    if not stop.is_set():
                        log.seek(0);detail=log.read().decode(errors='replace')[-2500:];self.events.put(('preview_error',(generation,detail)))
            except Exception as e:
                if not stop.is_set():self.events.put(('preview_error',(generation,str(e))))
            finally:
                stop.set()
                if proc is not None:
                    if proc.poll() is None:proc.kill()
                    proc.wait()
        self.preview_thread=threading.Thread(target=run,daemon=True);self.preview_thread.start()
    def open_folder(self):
        try:
            p=Path(self.folder.get()); p.mkdir(parents=True,exist_ok=True)
            if os.name=='nt':os.startfile(str(p))
            else:sp.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(p)])
        except Exception as e: messagebox.showerror('Cannot open folder',str(e))
    def choose(self):
        if self.busy:return
        p=filedialog.askdirectory(initialdir=self.folder.get());
        if p:self.folder.set(p); self.savecfg()
    def savecfg(self):
        self.cfg['folder']=self.folder.get(); CFG.write_text(json.dumps(self.cfg))
    def setup(self):
        if self.busy:return
        if not self.exe: messagebox.showerror('Setup needed','Install FFmpeg using the installation script, then reopen the app.'); return
        try:v,a=devices(self.exe)
        except Exception as e:messagebox.showerror('Setup',str(e));return
        if not v or not a:messagebox.showerror('Connect your equipment','No video or audio capture device found. Connect the capture card and try again.');return
        w=tk.Toplevel(self); w.title('Capture card setup'); w.configure(bg=PANEL); w.geometry('650x260'); w.transient(self.root); w.grab_set(); vs=tk.StringVar(value=self.cfg.get('video') if self.cfg.get('video') in v else v[0]); aus=tk.StringVar(value=self.cfg.get('audio') if self.cfg.get('audio') in a else a[0]);
        for label,var,values in [('Picture source',vs,v),('Sound source',aus,a)]:
            self.label(w,label).pack(anchor='w',padx=16,pady=(12,2)); ttk.Combobox(w,textvariable=var,values=values,state='readonly').pack(fill='x',padx=16)
        def save():self.cfg.update(video=vs.get(),audio=aus.get());self.savecfg();w.destroy();self.restart_preview()
        ttk.Button(w,text='Save setup',command=save).pack(pady=16)
    def begin(self):
        if not self.exe or not self.cfg.get('video') or not self.cfg.get('audio'):self.setup();return
        name=self.name.get().strip(); folder=Path(self.folder.get())
        if not name or re.search(r'[<>:"/\\|?*]',name) or name.endswith(('.', ' ')):messagebox.showerror('Recording name','Enter a simple recording name.');return
        out=folder/(name+'.mp4')
        try:
            folder.mkdir(parents=True,exist_ok=True)
            if out.exists():raise ValueError('That recording already exists. Choose another name.')
            if shutil.disk_usage(folder).free<2*1024**3:raise ValueError('Not enough free space. Choose another folder.')
            recovery=folder/'OLL Recovery';recovery.mkdir(exist_ok=True);raw=recovery/(uuid.uuid4().hex+'.mkv');self.savecfg()
        except Exception as e:messagebox.showerror('Cannot start',str(e));return
        if not self.stop_preview():messagebox.showerror('Camera busy','Wait a moment and try again.');return
        self.busy=True;self.recording=True;self.stop.clear();self.pauses=[];self.paused=None;self.started=time.monotonic();self.start.config(state='disabled');self.settings.config(state='disabled');self.pause.config(state='normal');self.finish.config(state='normal');self.status.set('Waiting for picture…');source=source_name(self.cfg['video'],self.cfg['audio'])
        def work():
            try:
                capture(self.exe,source,raw,self.stop,self.events);self.events.put(('status','Checking for blank screens…'));export(self.exe,raw,out,list(self.pauses),self.events);self.events.put(('done',str(out)))
            except Exception as e:self.events.put(('error',str(e)+'\nRecovery location: '+str(raw.parent)))
        threading.Thread(target=work,daemon=True).start()
    def toggle(self):
        if self.paused is None:self.paused=time.monotonic()-self.started;self.pause.config(text='Resume');self.status.set('Paused — this section will be skipped')
        else:self.pauses.append((self.paused,time.monotonic()-self.started));self.paused=None;self.pause.config(text='Pause')
    def end(self):
        if self.paused is not None:self.toggle()
        self.recording=False;self.stop.set();self.pause.config(state='disabled');self.finish.config(state='disabled');self.status.set('Finishing — please wait…')
    def poll(self):
        try:
            while True:
                k,v=self.events.get_nowait()
                if k=='preview_error':
                    generation,detail=v
                    if generation==self.preview_generation and not self.busy:
                        self.status.set('Reconnecting picture automatically…');self.preview.config(image='',text='Check capture card connection');self.after(3000,lambda g=generation: self.restart_preview() if g==self.preview_generation and not self.busy else None)
                if k=='idle_preview':
                    generation,data=v
                    if generation!=self.preview_generation or self.busy:continue
                    im=Image.frombytes('RGB',(480,270),data);im.thumbnail((max(1,self.preview.winfo_width()-4),max(1,self.preview.winfo_height()-4)));self.photo=ImageTk.PhotoImage(im);self.preview.config(image=self.photo,text='');self.status.set('Waiting for tape footage' if blue(np.asarray(Image.frombytes('RGB',(480,270),data))[:,60:420]) else 'Ready to digitize')
                if k=='preview':
                    data,blank=v; im=Image.frombytes('RGB',(480,270),data); im.thumbnail((max(1,self.preview.winfo_width()-4),max(1,self.preview.winfo_height()-4)));self.photo=ImageTk.PhotoImage(im);self.preview.config(image=self.photo,text='')
                    if self.recording and self.paused is None and not blank:self.status.set('Digitizing footage…')
                elif k=='blank_status' and self.recording and self.paused is None:self.status.set(v)
                elif k=='auto_stop':
                    if self.recording:self.end()
                    self.status.set('Tape finished — saving automatically…')
                elif k=='status':self.status.set(v)
                elif k in ('done','error'):
                    self.busy=False;self.recording=False;self.start.config(state='normal');self.settings.config(state='normal');self.pause.config(state='disabled',text='Pause');self.finish.config(state='disabled');self.status.set('Saved successfully' if k=='done' else 'Recording needs attention');(messagebox.showinfo if k=='done' else messagebox.showerror)('Tape Digitizing',v)
                    if k=='done':self.name.set(time.strftime('Tape %Y-%m-%d %H-%M'))
                    self.restart_preview()
        except queue.Empty:pass
        if self.busy and self.recording:self.clock.set('Elapsed: '+time.strftime('%H:%M:%S',time.gmtime(time.monotonic()-self.started)))
        self.after(33,self.poll)
    def close(self):
        if self.busy:messagebox.showinfo('Recording in progress','Finish and save the recording before closing.');return
        self.stop_preview();self.destroy()
