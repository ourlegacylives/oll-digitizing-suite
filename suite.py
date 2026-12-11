import tkinter as tk
from tkinter import messagebox, filedialog, ttk
from pathlib import Path
import os, sys, time, subprocess, threading, queue, shutil
import updater
from embedded import silent_black_ranges
import webbrowser, json, urllib.request, http.cookiejar, re
from urllib.parse import urlsplit
from tkinter import simpledialog
ROOT=Path(__file__).resolve().parent
os.environ['PATH']=os.pathsep.join([str(updater.ROOT/'bin'),os.environ.get('PATH','')]+(['/opt/homebrew/bin','/usr/local/bin'] if sys.platform=='darwin' else []))
BG='#101521'; GOLD='#f9b43b'; WHITE='#f5f7fc'
class NavButton(tk.Canvas):
    # Canvas avoids Aqua overriding native Button background colors.
    def __init__(self,parent,text,command):
        from tkinter.font import Font
        self.font=Font(root=parent,family='Segoe UI',size=14,weight='bold')
        w=self.font.measure(text)+34; h=self.font.metrics('linespace')+20
        super().__init__(parent,width=w,height=h,bg='#1c2754',highlightthickness=0,takefocus=True,cursor='hand2')
        self.command=command; self.primary=text=='Start processing'; self.enabled=True; self.hover=False; self.focused=False
        self.panel=self.create_polygon(8,1,w-8,1,w-1,1,w-1,8,w-1,h-8,w-1,h-1,w-8,h-1,8,h-1,1,h-1,1,h-8,1,8,1,1,smooth=True,splinesteps=20,fill='#303d59',outline='#526381')
        self.label=self.create_text(w/2,h/2,text=text,font=self.font,fill=WHITE)
        self.paint(); self.bind('<Enter>',lambda e:self.set_hover(True)); self.bind('<Leave>',lambda e:self.set_hover(False))
        self.bind('<FocusIn>',lambda e:self.set_focus(True)); self.bind('<FocusOut>',lambda e:self.set_focus(False))
        self.bind('<Button-1>',self.activate); self.bind('<Return>',self.activate); self.bind('<space>',self.activate)
    def activate(self,event=None):
        if self.enabled:self.command()
    def set_hover(self,value):
        self.hover=value; self.paint()
    def set_focus(self,value):
        self.focused=value; self.paint()
    def paint(self):
        active=self.enabled and (self.hover or self.focused)
        self.itemconfigure(self.panel,fill='#435575' if active else '#303d59' if self.enabled else '#222d4b',outline=GOLD if active else '#526381' if self.enabled else '#303d59')
        self.itemconfigure(self.label,fill=WHITE if self.enabled else '#aebbd0')
        if self.primary and self.enabled:
            self.itemconfigure(self.panel,fill='#ffd080' if active else GOLD,outline=GOLD)
            self.itemconfigure(self.label,fill=BG)
    def config(self,**kw):
        if 'state' in kw:
            self.enabled=kw.pop('state')!='disabled'
            super().configure(takefocus=self.enabled,cursor='hand2' if self.enabled else 'arrow')
            self.paint()
        if kw:super().configure(**kw)
    configure=config


# Detect solid blue and sustained silent black sections.
def blue_ranges(path, progress=lambda x:None, phase=lambda x:None):
    import json
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)]))
    duration=float(info['format']['duration']); audio=any(s['codec_type']=='audio' for s in info['streams'])
    p=subprocess.Popen(['ffmpeg','-v','error','-i',str(path),'-an','-vf','fps=5,scale=32:24','-pix_fmt','rgb24','-f','rawvideo','-'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    runs=[]; start=None; i=0
    try:
        while True:
            b=p.stdout.read(2304)
            if len(b)!=2304:break
            r=b[0::3]; g=b[1::3]; bl=b[2::3]
            good=sum(z>=90 and z-x>=45 and z-y>=35 for x,y,z in zip(r,g,bl))>=745 and max(bl)-min(bl)<=65 and max(r)-min(r)<=55 and max(g)-min(g)<=55
            if good and start is None:start=i
            if not good and start is not None:
                if i-start>=15:runs.append((start/5,i/5))
                start=None
            i+=1
            if i%10==0:progress(min(99,100*i/5/max(duration,.01)))
        if p.wait()!=0:raise RuntimeError('Video scan failed')
        if start is not None and i-start>=15:runs.append((start/5,duration))
    finally:
        if p.poll() is None:p.kill();p.wait()
    progress(100)
    phase("Checking extended black screens and audio…")
    progress(0)
    runs=sorted(runs+silent_black_ranges(path,progress=progress,duration=duration))
    keep=[]; pos=0
    for a,b in runs:
        # Retain a small safety margin at transitions to avoid cutting real footage.
        a=0 if a==0 else min(b,a+.2); b=duration if b>=duration-.2 else max(a,b-.2)
        if a>pos:keep.append((pos,a))
        pos=max(pos,b)
    if pos<duration:keep.append((pos,duration))
    progress(100)
    return runs,keep,audio

class ProcessApp(tk.Frame):
    def __init__(self,parent):
        super().__init__(parent,bg=BG); self.busy=False; self.worker=None; self.events=queue.Queue(); self.folder=tk.StringVar(); self.status=tk.StringVar(value='Choose a folder of videos.'); self.after_id=None
        p=tk.Frame(self,bg=BG,padx=24,pady=14);p.pack(fill='both',expand=True)
        tk.Label(p,text='VIDEO WORKSPACE',bg=BG,fg=GOLD,font=('Segoe UI',9,'bold')).pack(anchor='w')
        tk.Label(p,text='Process videos',bg=BG,fg=WHITE,font=('Segoe UI',24,'bold')).pack(anchor='w')
        tk.Label(p,text='Remove blank screens • Original recordings stay untouched',bg=BG,fg='#aebbd0',font=('Segoe UI',11)).pack(anchor='w',pady=(2,12))
        panel=tk.Frame(p,bg='#1b2434',padx=18,pady=12,highlightbackground='#344158',highlightthickness=1);panel.pack(fill='x')
        tk.Label(panel,text='SOURCE FOLDER',bg='#1b2434',fg='#aebbd0',font=('Segoe UI',10,'bold')).pack(anchor='w')
        row=tk.Frame(panel,bg='#1b2434');row.pack(fill='x',pady=(4,0));tk.Entry(row,textvariable=self.folder,font=('Segoe UI',11),bg='#101521',fg=WHITE,insertbackground=WHITE,relief='flat').pack(side='left',fill='x',expand=True,ipady=8);self.choose_btn=NavButton(row,'Browse',self.choose);self.choose_btn.pack(side='left',padx=(8,0))
        row=tk.Frame(p,bg=BG);row.pack(fill='x',pady=8);self.start=NavButton(row,'Start processing',self.run);self.start.pack(side='left');tk.Label(row,text='Output: Processed subfolder',bg=BG,fg='#aebbd0').pack(side='left',padx=12)
        panel=tk.Frame(p,bg='#1b2434',padx=18,pady=12,highlightbackground='#344158',highlightthickness=1);panel.pack(fill='x')
        tk.Label(panel,text='PROCESSING PROGRESS',bg='#1b2434',fg='#aebbd0',font=('Segoe UI',9,'bold')).pack(anchor='w',pady=(0,6));self.phase=tk.StringVar(value='Ready');self.detail=tk.StringVar(value='Waiting for videos');self.overall=tk.StringVar(value='0%');self.file_pct=tk.StringVar(value='0%')
        def meter(label,var):
            r=tk.Frame(panel,bg='#1b2434');r.pack(fill='x');tk.Label(r,text=label,bg='#1b2434',fg=WHITE,font=('Segoe UI',11,'bold')).pack(side='left');tk.Label(r,textvariable=var,bg='#1b2434',fg=GOLD,font=('Segoe UI',11,'bold')).pack(side='right');bar=ttk.Progressbar(panel,mode='determinate',style='OLL.Horizontal.TProgressbar');bar.pack(fill='x',pady=(3,8));return bar
        self.bar=meter('Overall batch',self.overall);self.file_bar=meter('Current stage',self.file_pct)
        tk.Label(panel,textvariable=self.status,bg='#1b2434',fg=GOLD,anchor='w',wraplength=700,justify='left').pack(fill='x')
        tk.Label(p,text='Activity & completed files',bg=BG,fg=WHITE,font=('Segoe UI',12,'bold')).pack(anchor='w',pady=(10,4))
        logrow=tk.Frame(p,bg=BG);logrow.pack(fill='both',expand=True);scroll=ttk.Scrollbar(logrow);scroll.pack(side='right',fill='y');self.log=tk.Text(logrow,bg='#1b2434',fg=WHITE,relief='flat',height=4,state='disabled',padx=10,pady=6,yscrollcommand=scroll.set);self.log.pack(fill='both',expand=True);self.log.tag_configure('ok',foreground='#8ed5ad');self.log.tag_configure('error',foreground='#ff9999');self.log.tag_configure('skip',foreground='#aebbd0');scroll.config(command=self.log.yview)
        self.poll()
    def choose(self):
        if self.busy:return
        p=filedialog.askdirectory(initialdir=self.folder.get() or str(Path.home()));
        if p:self.folder.set(p)
    def run(self):
        if self.busy:return
        p=Path(self.folder.get())
        if not self.folder.get() or not p.is_dir():messagebox.showinfo('Choose folder','Select a valid video folder.');return
        self.busy=True;self.start.config(state='disabled');self.bar['value']=0;self.file_bar['value']=0;self.overall.set('0%');self.file_pct.set('0%');self.choose_btn.config(state='disabled');self.log.config(state='normal');self.log.delete('1.0','end');self.log.config(state='disabled')
        self.worker=threading.Thread(target=self.work,args=(p,),daemon=True);self.worker.start()
    def work(self,p):
        import json, hashlib
        counts={'processed':0,'skipped':0,'unchanged':0,'failed':0}
        try:
            out=p/'Processed';out.mkdir(exist_ok=True); log=out/'.oll-blank-v2-completed.json'
            try:history=json.loads(log.read_text())
            except (OSError,ValueError):history={}
            files=sorted(x for x in p.iterdir() if x.is_file() and x.suffix.lower() in {'.mp4','.mov','.avi','.mkv','.m4v','.mpg','.mpeg','.wmv'})
            for i,f in enumerate(files):
                self.events.put(('status',f'{i+1} of {len(files)} · Scanning {f.name}')); self.events.put(('file',0)); tmp=None
                try:
                    st=f.stat(); sig=f'{st.st_size}:{st.st_mtime_ns}'; old=history.get(f.name,{})
                    if old.get('sig')==sig and (not old.get('output') or (out/old['output']).is_file()):counts['skipped']+=1;self.events.put(('log','Skipped · '+f.name));continue
                    runs,keep,audio=blue_ranges(f,lambda v:self.events.put(('file',v)),lambda v:self.events.put(('status',f'{i+1} of {len(files)} · {v} {f.name}')))
                    self.events.put(('file',100))
                    if not runs:counts['unchanged']+=1;entry={'sig':sig,'output':None};self.events.put(('log','No blank sections · '+f.name))
                    elif not keep:raise RuntimeError('Entire video appears blank; original retained')
                    else:
                        self.events.put(('status',f'{i+1} of {len(files)} · Removing blank sections from {f.name}'))
                        target=out/(f.stem+'-'+f.suffix[1:].lower()+'-processed.mp4'); n=2
                        while target.exists():target=out/(f.stem+f'-processed-{n}.mp4');n+=1
                        tmp=target.with_suffix('.partial.mp4'); filters=[]; labels=[]
                        for j,(a,b) in enumerate(keep):
                            filters.append(f'[0:v:0]trim=start={a:.6f}:end={b:.6f},setpts=PTS-STARTPTS[v{j}]');labels.append(f'[v{j}]')
                            if audio:filters.append(f'[0:a:0]atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS[a{j}]');labels.append(f'[a{j}]')
                        filters.append(''.join(labels)+f'concat=n={len(keep)}:v=1:a={int(audio)}[v]'+('[a]' if audio else ''))
                        cmd=['ffmpeg','-v','error','-nostdin','-n','-i',str(f),'-filter_complex',';'.join(filters),'-map','[v]','-c:v','libx264','-preset','fast','-crf','18','-pix_fmt','yuv420p']
                        if audio:cmd+=['-map','[a]','-c:a','aac','-b:a','192k']
                        self.events.put(('file',0))
                        import tempfile
                        with tempfile.TemporaryFile() as err:
                            proc=subprocess.Popen(cmd+['-progress','pipe:1','-nostats','-movflags','+faststart',str(tmp)],stdout=subprocess.PIPE,stderr=err,text=True)
                            duration=sum(b-a for a,b in keep)
                            for line in proc.stdout:
                                if line.startswith('out_time_us='):
                                    try:self.events.put(('file',min(99,100*int(line.split('=',1)[1])/1e6/max(duration,.01))))
                                    except ValueError:pass
                            if proc.wait():
                                err.seek(0);raise RuntimeError(err.read().decode(errors='replace')[-600:] or 'Encoding failed')
                        self.events.put(('file',100))
                        if not tmp.stat().st_size:raise RuntimeError('Empty output')
                        tmp.rename(target);entry={'sig':sig,'output':target.name};counts['processed']+=1;self.events.put(('log','Processed · '+f.name))
                    history[f.name]=entry; t=log.with_suffix('.tmp');t.write_text(json.dumps(history,indent=2));os.replace(t,log)
                except Exception as e:
                    counts['failed']+=1;self.events.put(('log',f'Not processed · {f.name}: {e}'))
                    if tmp and tmp.exists():tmp.unlink()
                finally:self.events.put(('progress',100*(i+1)/len(files)))
        except Exception as e:self.events.put(('log',str(e)))
        finally:self.events.put(('done',' · '.join(f'{v} {k}' for k,v in counts.items())))
    def poll(self):
        try:
            while True:
                k,v=self.events.get_nowait()
                if k=='status':self.status.set(v)
                elif k=='progress':self.bar['value']=v;self.overall.set(f'{v:.0f}%')
                elif k=='file':self.file_bar['value']=v;self.file_pct.set(f'{v:.0f}%')
                elif k=='log':self.log.config(state='normal');self.log.insert('end',v+'\n','error' if v.startswith('Not processed') else 'skip' if v.startswith('Skipped') else 'ok');self.log.see('end');self.log.config(state='disabled')
                elif k=='done':self.busy=False;self.start.config(state='normal');self.choose_btn.config(state='normal');self.status.set(v)
        except queue.Empty:pass
        self.after_id=self.after(150,self.poll)
    def dispose(self):
        if self.after_id:self.after_cancel(self.after_id)

class Suite(tk.Tk):
    def __init__(self):
        super().__init__(); self.title('OLL Digitizing Suite'); self.geometry(f'{min(1120,self.winfo_screenwidth()-50)}x{min(800,self.winfo_screenheight()-90)}'); self.minsize(800,550); self.configure(bg=BG); self.current=None; self.kind=None
        self.folder=Path.home()/('Movies' if sys.platform=='darwin' else 'Videos')/'OLL Digitizing'; self.logo=tk.PhotoImage(file=str(ROOT/'logo.png')).subsample(2); self.iconphoto(True,self.logo)
        self.nav=tk.Frame(self,bg='#1c2754',padx=16,pady=8); self.nav.pack(fill='x'); self.back=self.button(self.nav,'‹ Home',self.home); self.back.pack(side='left'); tk.Label(self.nav,text='OLL Digitizing Suite',bg='#1c2754',fg=WHITE,font=('Segoe UI',16,'bold')).pack(side='left',padx=20); self.button(self.nav,'Open saved files',self.open_folder).pack(side='right')
        self.client_http=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())); self.station_config=updater.ROOT/"station.json"; self.body=tk.Frame(self,bg=BG); self.body.pack(fill='both',expand=True); self.protocol('WM_DELETE_WINDOW',self.quit_safe); self.home()
        self.update_queue=queue.Queue(); self.update_result=None; self.update_exit=False; self.update_checking=False
        self.update_label=tk.Label(self.nav,text='',bg='#1c2754',fg=GOLD,font=('Segoe UI',10)); self.update_label.pack(side='right',padx=10)
        self.update_button=self.button(self.nav,'About',self.show_about); self.update_button.pack(side='right',padx=5)
        self.version=(ROOT/'version.txt').read_text().strip(); self.update_label.config(text='v'+self.version)
        if os.environ.get('OLL_INSTALL_ROOT'):
            u=updater.ROOT/'.updates'; (u/'ready').touch()
            if (u/'notice').exists(): self.update_label.config(text=(u/'notice').read_text()); (u/'notice').unlink()
        self.update_panel=tk.Frame(self,bg='#1b2434',padx=18,pady=10)
        self.update_title=tk.Label(self.update_panel,bg='#1b2434',fg=GOLD,font=('Segoe UI',12,'bold'),anchor='w'); self.update_title.pack(fill='x')
        self.update_detail=tk.Label(self.update_panel,bg='#1b2434',fg=WHITE,anchor='w'); self.update_detail.pack(fill='x')
        style=ttk.Style(self); style.configure('OLL.Horizontal.TProgressbar',background=GOLD,troughcolor='#303d59')
        self.update_bar=ttk.Progressbar(self.update_panel,mode='indeterminate',style='OLL.Horizontal.TProgressbar'); self.update_bar.pack(fill='x',pady=(6,0))
        self.after(1000,self.check_updates); self.after(500,self.poll_updates)
        if ROOT != updater.ROOT and (ROOT/'create_shortcut.py').exists():
            def refresh():
                try: subprocess.run([sys.executable,str(ROOT/'create_shortcut.py')],cwd=updater.ROOT,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                except Exception: pass
            threading.Thread(target=refresh,daemon=True).start()
    def update_status(self,title,detail,working=False):
        self.update_title.config(text=title); self.update_detail.config(text=detail)
        if not self.update_panel.winfo_ismapped(): self.update_panel.pack(side='bottom',fill='x',before=self.body)
        self.update_bar.stop()
        if working:self.update_bar.config(mode='indeterminate'); self.update_bar.start(12)
        else:self.update_bar.config(mode='determinate',value=100)
    def show_about(self):
        w=tk.Toplevel(self); w.title('About OLL'); w.configure(bg=BG); w.transient(self); w.resizable(False,False)
        tk.Label(w,text='OLL Digitizing Suite',bg=BG,fg=GOLD,font=('Segoe UI',19,'bold')).pack(padx=30,pady=(22,8))
        tk.Label(w,text='Version '+self.version,bg=BG,fg=WHITE).pack(pady=4)
        tk.Label(w,text='Updates are checked automatically.',bg=BG,fg=WHITE).pack(padx=24,pady=8)
        tk.Button(w,text='Check for updates',command=lambda:(w.destroy(),self.update_clicked())).pack(fill='x',padx=24,pady=5)
        tk.Button(w,text='Uninstall information',command=self.uninstall_info).pack(fill='x',padx=24,pady=(5,20))
    def uninstall_info(self):
        if os.name=='nt':
            if (updater.ROOT/'Uninstall.exe').exists():
                messagebox.showinfo('Uninstall OLL','Close OLL, then open Windows Settings > Apps > Apps & features > OLL Digitizing Suite > Uninstall. Recordings are retained.')
            else:messagebox.showinfo('Uninstall OLL','This is a manual installation. Close OLL, back up your recordings, then remove the application folder and desktop shortcut.')
        else:messagebox.showinfo('Uninstall OLL','Close OLL and run Uninstall OLL.command from the installation folder, if present. Back up recordings first.')
    def check_updates(self):
        if self.update_checking:return
        self.update_checking=True
        def work():
            try:self.update_queue.put(('ok',updater.check(self.version)))
            except Exception as e:self.update_queue.put(('error',str(e)))
        threading.Thread(target=work,daemon=True).start()
    def poll_updates(self):
        try:
            status,result=self.update_queue.get_nowait(); self.update_checking=False
            if status=='ok' and result:
                self.update_result=result; self.update_label.config(text='Update '+result[2]+' available'); self.update_status('Update ready · v'+result[2],'Return Home when finished digitizing. Your recordings are safe.')
            elif status=='error':self.update_label.config(text='Update check unavailable'); self.update_bar.stop(); self.update_panel.pack_forget()
            else:self.update_label.config(text='v'+self.version); self.update_bar.stop(); self.update_panel.pack_forget()
            if self.update_result is None:self.after(1800000,self.check_updates)
        except queue.Empty:pass
        if self.update_result and self.current is None and not self.update_exit:
            # Only restart from the home screen, never while a tool is open.
            self.update_exit=True; self.update_label.config(text='Updating in 10 seconds…'); self.update_status('Installing shortly','OLL will restart automatically in 10 seconds.',True); self.after(10000,self.apply_update)
        self.after(500,self.poll_updates)
    def update_clicked(self):
        if self.update_result:
            if self.current is not None:messagebox.showinfo('Update available','Return home after digitizing to install the update.'); return
            self.apply_update()
        else:self.update_label.config(text='Checking for updates…'); self.update_status('Checking for updates','Looking for the latest version…',True); self.check_updates()
    def apply_update(self):
        if self.current is not None:self.update_exit=False; self.update_status('Update ready','Return Home when finished digitizing.'); return
        if not self.update_result:return
        try:
            raw,data,v=self.update_result; pending=updater.ROOT/'.updates'/'pending'; pending.mkdir(parents=True,exist_ok=True); (pending/'manifest').write_bytes(raw); (pending/'release.zip').write_bytes(data)
            self.destroy(); raise SystemExit(42)
        except Exception as e:self.update_result=None; self.update_exit=False; self.update_label.config(text='Update could not be saved'); self.update_status('Update could not be saved','Try again using About.'); self.after(1800000,self.check_updates)
    def button(self,p,text,cmd):
        return NavButton(p,text,cmd)
    def clear(self):
        a=self.current
        if a:
            if getattr(a,'busy',False) is True or (getattr(a,'worker',None) and a.worker.is_alive()):messagebox.showinfo('Please wait','Finish or stop the current job before returning home.');return False
            if self.kind=='tape' and not a.stop_preview():messagebox.showinfo('Please wait','The capture card is disconnecting. Try again shortly.');return False
            if self.kind=='disc' and (a.preview_proc is not None or a.auto_pending or a.live_worker):messagebox.showinfo('Please wait','The disc is being read. Try again shortly.');return False
            if self.kind=='tape':
                p=Path(a.folder.get());self.folder=Path.home()/('Movies' if sys.platform=='darwin' else 'Videos')/'OLL Digitizing'
            elif self.kind=='disc':self.folder=Path.home()/('Movies' if sys.platform=='darwin' else 'Videos')/'OLL Digitizing'
            a.dispose(); self.current=None
        for w in self.body.winfo_children():w.destroy()
        return True
    def home(self):
        if not self.clear():return
        self.back.config(state='disabled')
        p=tk.Frame(self.body,bg=BG); p.pack(fill='both',expand=True)
        center=tk.Frame(p,bg=BG); center.place(relx=.5,rely=.47,anchor='center')
        tk.Label(center,image=self.logo,bg=BG).pack(pady=(0,14))
        tk.Label(center,text='What would you like to do?',font=('Segoe UI',25,'bold'),bg=BG,fg=WHITE).pack()
        tk.Label(center,text='Choose a task to get started.',font=('Segoe UI',13),bg=BG,fg='#aebbd0').pack(pady=(7,25))
        tiles=tk.Frame(center,bg=BG); tiles.pack()
        for key,title,desc in [('tape','Digitize a Tape','VHS & videotapes'),('disc','Digitize a Disc','DVDs & CDs'),('process','Process Videos','Remove blank screens')]:
            self.tile(tiles,key,title,desc).pack(side='left',padx=9)
        console_row=tk.Frame(center,bg=BG); console_row.pack(pady=(16,0))
        self.button(console_row,'Open Admin Console',self.open_admin_console).pack(side='left',padx=5)
        self.button(console_row,'Station setup',self.station_setup).pack(side='left',padx=5)
        tk.Label(center,text='Your memories, preserved.',font=('Segoe UI',11),bg=BG,fg='#8290a8').pack(pady=(25,0))
    CONSOLE='https://oll-client-management.onrender.com'
    def open_admin_console(self):
        webbrowser.open(self.CONSOLE)
    def station(self):
        try:return json.loads(self.station_config.read_text())
        except (OSError,ValueError):return {}
    def station_setup(self):
        role='Admin' if messagebox.askyesno('Station setup','Is this the admin computer connected to the NAS?',parent=self) else 'Digitizing'
        root=''
        if role=='Admin':
            root=filedialog.askdirectory(title='Select the existing NAS client folder root',parent=self)
            if not root:return
        self.station_config.write_text(json.dumps({'role':role,'nas_root':root}))
    def client_api(self,path,body=None):
        req=urllib.request.Request(self.CONSOLE+'/api/'+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json','X-OLL-Request':'1'})
        with self.client_http.open(req,timeout=15) as response:return json.load(response)
    def select_client(self,a,kind):
        if getattr(a,'busy',False) or (getattr(a,'worker',None) and a.worker.is_alive()):return
        try:
            try:clients=self.client_api('digitizing/clients')
            except urllib.error.HTTPError as e:
                if e.code!=401:raise
                email=simpledialog.askstring('Client database','Staff email',parent=self)
                if not email:return
                password=simpledialog.askstring('Client database','Password',show='*',parent=self)
                if not password:return
                self.client_api('login',{'email':email,'password':password});clients=self.client_api('digitizing/clients')
        except Exception as e:messagebox.showerror('Client database unavailable',str(e),parent=self);return
        win=tk.Toplevel(self);win.title('Select client');win.geometry('520x420');win.transient(self);win.grab_set()
        query=tk.StringVar();tk.Label(win,text='Search clients').pack(pady=8);ttk.Entry(win,textvariable=query).pack(fill='x',padx=12)
        box=tk.Listbox(win);box.pack(fill='both',expand=True,padx=12,pady=8); visible=[]
        def draw(*_):
            visible[:]=[c for c in clients if query.get().casefold() in (c['name']+' '+str(c['id'])).casefold()];box.delete(0,'end')
            for c in visible:box.insert('end',f"{c['name']}  ·  #{c['id']}  ·  {c['client_status']}")
        query.trace_add('write',draw);draw()
        fmt=tk.StringVar(value='Tape' if kind=='tape' else 'Disc');ttk.Combobox(win,textvariable=fmt,state='readonly',values=['VHS','VHS-C','Hi8','Video8','MiniDV','Tape'] if kind=='tape' else ['DVD','CD','Disc']).pack(pady=5)
        def apply():
            if not box.curselection():return
            c=visible[box.curselection()[0]]
            try:
                result=self.client_api('digitizing/name',{'id':c['id'],'kind':fmt.get()});safe=re.sub(r'[^\w -]','_',c['name']).strip()[:80] or 'Client'; folder=Path.home()/('Movies' if sys.platform=='darwin' else 'Videos')/'OLL Digitizing'/f"{safe} - {c['id']}"/fmt.get()
                config=self.station()
                if config.get('role')=='Admin' and result.get('nas_folder') and messagebox.askyesno('Save location','Save directly into the mapped NAS folder?',parent=win):
                    root=Path(config['nas_root']); mapped=root/result['nas_folder']
                    if not root.is_dir() or not mapped.is_dir() or mapped.resolve().parent!=root.resolve():raise ValueError('Mapped NAS folder is unavailable; check the mapping and connection.')
                    folder=mapped/fmt.get()
                (a.folder if kind=='tape' else a.dest).set(str(folder));a.name.set(f"{safe}_{fmt.get()}_{result['seq']}");win.destroy()
            except Exception as e:messagebox.showerror('Unable to select client',str(e),parent=win)
        ttk.Button(win,text='Use selected client',command=apply).pack(pady=10)
    def tile(self,parent,key,title,desc):
        c=tk.Canvas(parent,width=222,height=222,bg=BG,highlightthickness=0,cursor='hand2',takefocus=True)
        def rounded(x,y,w,h,r,**kw):
            return c.create_polygon(x+r,y,x+w-r,y,x+w,y,x+w,y+r,x+w,y+h-r,x+w,y+h,x+w-r,y+h,x+r,y+h,x,y+h,x,y+h-r,x,y+r,x,y,smooth=True,splinesteps=24,**kw)
        panel=rounded(3,3,216,216,23,fill='#1b2434',outline='#344158',width=1)
        rounded(72,25,78,78,19,fill='#303747',outline='')
        g=GOLD
        if key=='tape':
            rounded(81,43,60,40,5,outline=g,fill='',width=2); rounded(89,49,44,19,4,outline=g,fill='',width=2)
            for x in (99,123): c.create_oval(x-6,53,x+6,65,outline=g,width=2);c.create_oval(x-2,57,x+2,61,fill=g,outline='')
            c.create_polygon(97,72,125,72,130,80,92,80,outline=g,fill='',width=2)
        elif key=='disc':
            c.create_oval(85,38,137,90,outline=g,width=2); c.create_oval(101,54,121,74,outline=g,width=2);c.create_oval(108,61,114,67,fill=g,outline='');c.create_arc(91,44,131,84,start=30,extent=65,style='arc',outline=g,width=2);c.create_arc(91,44,131,84,start=210,extent=65,style='arc',outline=g,width=2)
        elif key=='process':
            rounded(82,43,58,40,5,outline=g,fill='',width=2)
            for x in (89,133):
                for y in (50,60,70):c.create_rectangle(x-2,y,x+2,y+4,fill=g,outline='')
            c.create_oval(99,66,108,75,outline=g,width=2);c.create_oval(114,66,123,75,outline=g,width=2);c.create_line(106,67,122,51,fill=g,width=2);c.create_line(116,67,100,51,fill=g,width=2)
        c.create_text(111,129,text=title,font=('Segoe UI',16,'bold'),fill=WHITE)
        c.create_text(111,155,text=desc,font=('Segoe UI',11),fill='#b9c5d7')
        c.create_text(111,191,text='→',font=('Segoe UI',20),fill=g)
        def hover(on): c.itemconfigure(panel,fill='#26334a' if on else '#1b2434',outline=GOLD if on else '#344158',width=2 if on else 1)
        c.bind('<Enter>',lambda e:hover(True)); c.bind('<Leave>',lambda e:hover(False)); c.bind('<FocusIn>',lambda e:hover(True)); c.bind('<FocusOut>',lambda e:hover(False)); c.bind('<Button-1>',lambda e:self.open(key)); c.bind('<Return>',lambda e:self.open(key)); c.bind('<space>',lambda e:self.open(key))
        return c
    def open(self,kind):
        if kind not in ('tape','disc','process'):return
        if not self.clear():return
        self.kind=kind
        try:
            if kind=='tape':from tape_digitizer import App
            elif kind=='disc':from disc_ripper import App
            else:App=ProcessApp
            a=App(self.body);self.current=a;
            if kind in ('tape','disc'):
                self.button(self.body,'Select client',lambda:self.select_client(a,kind)).pack(side='top',pady=4)
            a.pack(fill='both',expand=True);self.back.config(state='normal')
            if kind=='process':a.folder.set(str(self.folder))
            elif kind=='disc':
                a.dest.set(str(self.folder));a.name.set(time.strftime('Disc %Y-%m-%d %H-%M-%S'));a.start.config(text='Start Digitizing');a.settings.config(text='Setup (advanced)')
            elif kind=='tape':
                a.folder.set(str(self.folder/'Tapes' if self.folder.name.casefold()!='tapes' else self.folder));a.settings.config(text='Setup (advanced)')
        except ModuleNotFoundError as e:
            messagebox.showinfo('One-time setup needed',f'This tool needs a Python package ({e.name}). Run the installation script once, then try again. Other tools remain available.');self.home()
        except Exception as e:
            messagebox.showerror('Unable to open',str(e));self.home()
    def open_folder(self):
        p=self.folder
        if self.current:
            if self.kind=='tape':p=Path(self.current.folder.get())
            elif self.kind=='disc':p=Path(self.current.dest.get())
            elif self.kind=='process':p=Path(self.current.folder.get())/'Processed'
        try:
            p.mkdir(parents=True,exist_ok=True)
            if os.name=='nt':os.startfile(str(p))
            else:subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(p)])
        except Exception as e:messagebox.showerror('Cannot open folder',str(e))
    def quit_safe(self):
        if self.clear():self.destroy()
if __name__=='__main__':Suite().mainloop()
