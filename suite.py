import tkinter as tk
from tkinter import messagebox, filedialog
from pathlib import Path
import os, sys, time, subprocess, threading, queue, shutil
import updater
ROOT=Path(__file__).resolve().parent
os.environ['PATH']=os.pathsep.join([str(ROOT/'bin'),os.environ.get('PATH','')]+(['/opt/homebrew/bin','/usr/local/bin'] if sys.platform=='darwin' else []))
BG='#101521'; GOLD='#f9b43b'; WHITE='#f5f7fc'
class NavButton(tk.Canvas):
    # Canvas avoids Aqua overriding native Button background colors.
    def __init__(self,parent,text,command):
        from tkinter.font import Font
        self.font=Font(root=parent,family='Segoe UI',size=14,weight='bold')
        w=self.font.measure(text)+34; h=self.font.metrics('linespace')+20
        super().__init__(parent,width=w,height=h,bg='#1c2754',highlightthickness=0,takefocus=True,cursor='hand2')
        self.command=command; self.enabled=True; self.hover=False; self.focused=False
        self.panel=self.create_polygon(8,1,w-8,1,w-1,1,w-1,8,w-1,h-8,w-1,h-1,w-8,h-1,8,h-1,1,h-1,1,h-8,1,8,1,1,smooth=True,splinesteps=20,fill='#303d59',outline='#526381')
        self.label=self.create_text(w/2,h/2,text=text,font=self.font,fill=WHITE)
        self.bind('<Enter>',lambda e:self.set_hover(True)); self.bind('<Leave>',lambda e:self.set_hover(False))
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
    def config(self,**kw):
        if 'state' in kw:
            self.enabled=kw.pop('state')!='disabled'
            super().configure(takefocus=self.enabled,cursor='hand2' if self.enabled else 'arrow')
            self.paint()
        if kw:super().configure(**kw)
    configure=config

class Suite(tk.Tk):
    def __init__(self):
        super().__init__(); self.title('OLL Digitizing Suite'); self.geometry(f'{min(1120,self.winfo_screenwidth()-50)}x{min(800,self.winfo_screenheight()-90)}'); self.minsize(800,550); self.configure(bg=BG); self.current=None; self.kind=None
        self.folder=Path.home()/('Movies' if sys.platform=='darwin' else 'Videos')/'OLL Digitizing'; self.logo=tk.PhotoImage(file=str(ROOT/'logo.png')).subsample(2); self.iconphoto(True,self.logo)
        self.nav=tk.Frame(self,bg='#1c2754',padx=16,pady=8); self.nav.pack(fill='x'); self.back=self.button(self.nav,'‹ Home',self.home); self.back.pack(side='left'); tk.Label(self.nav,text='OLL Digitizing Suite',bg='#1c2754',fg=WHITE,font=('Segoe UI',16,'bold')).pack(side='left',padx=20); self.button(self.nav,'Open saved files',self.open_folder).pack(side='right')
        self.body=tk.Frame(self,bg=BG); self.body.pack(fill='both',expand=True); self.protocol('WM_DELETE_WINDOW',self.quit_safe); self.home()
        self.update_queue=queue.Queue(); self.update_result=None; self.update_exit=False; self.update_checking=False
        self.update_label=tk.Label(self.nav,text='',bg='#1c2754',fg=GOLD,font=('Segoe UI',10)); self.update_label.pack(side='right',padx=10)
        self.update_button=self.button(self.nav,'Updates',self.update_clicked); self.update_button.pack(side='right',padx=5)
        self.version=(ROOT/'version.txt').read_text().strip(); self.update_label.config(text='v'+self.version)
        if os.environ.get('OLL_INSTALL_ROOT'):
            u=updater.ROOT/'.updates'; (u/'ready').touch()
            if (u/'notice').exists(): self.update_label.config(text=(u/'notice').read_text()); (u/'notice').unlink()
        self.after(1000,self.check_updates); self.after(500,self.poll_updates)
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
                self.update_result=result; self.update_label.config(text='Update '+result[2]+' available'); self.update_button.itemconfigure(self.update_button.label,text='Update ready')
            elif status=='error':self.update_label.config(text='Update check unavailable')
            else:self.update_label.config(text='v'+self.version)
            if self.update_result is None:self.after(1800000,self.check_updates)
        except queue.Empty:pass
        if self.update_result and self.current is None and not self.update_exit:
            # Only restart from the home screen, never while a tool is open.
            self.update_exit=True; self.update_label.config(text='Updating in 10 seconds…'); self.after(10000,self.apply_update)
        self.after(500,self.poll_updates)
    def update_clicked(self):
        if self.update_result:
            if self.current is not None:messagebox.showinfo('Update available','Return home after digitizing to install the update.'); return
            self.apply_update()
        else:self.update_label.config(text='Checking for updates…'); self.check_updates()
    def apply_update(self):
        if self.current is not None:self.update_exit=False; return
        if not self.update_result:return
        try:
            raw,data,v=self.update_result; pending=updater.ROOT/'.updates'/'pending'; pending.mkdir(parents=True,exist_ok=True); (pending/'manifest').write_bytes(raw); (pending/'release.zip').write_bytes(data)
            self.destroy(); raise SystemExit(42)
        except Exception as e:self.update_result=None; self.update_exit=False; self.update_label.config(text='Update could not be saved')
    def button(self,p,text,cmd):
        return NavButton(p,text,cmd)
    def clear(self):
        a=self.current
        if a:
            if getattr(a,'busy',False) is True or (getattr(a,'worker',None) and a.worker.is_alive()):messagebox.showinfo('Please wait','Finish or stop the current job before returning home.');return False
            if self.kind=='tape' and not a.stop_preview():messagebox.showinfo('Please wait','The capture card is disconnecting. Try again shortly.');return False
            if self.kind=='disc' and (a.preview_proc is not None or a.auto_pending or a.live_worker):messagebox.showinfo('Please wait','The disc is being read. Try again shortly.');return False
            if self.kind=='tape':
                p=Path(a.folder.get());self.folder=p.parent if p.name.casefold()=='tapes' else p
            elif self.kind=='disc':self.folder=Path(a.dest.get())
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
        for key,title,desc in [('tape','Digitize a Tape','VHS & videotapes'),('disc','Digitize a Disc','DVDs & CDs')]:
            self.tile(tiles,key,title,desc).pack(side='left',padx=9)
        tk.Label(center,text='Your memories, preserved.',font=('Segoe UI',11),bg=BG,fg='#8290a8').pack(pady=(25,0))
    def tile(self,parent,key,title,desc):
        c=tk.Canvas(parent,width=222,height=222,bg=BG,highlightthickness=0,cursor='hand2',takefocus=True)
        def rounded(x,y,w,h,r,**kw):
            return c.create_polygon(x+r,y,x+w-r,y,x+w,y,x+w,y+r,x+w,y+h-r,x+w,y+h,x+w-r,y+h,x+r,y+h,x,y+h,x,y+h-r,x,y+r,x,y,smooth=True,splinesteps=24,**kw)
        panel=rounded(3,3,216,216,23,fill='#1b2434',outline='#344158',width=1)
        rounded(72,25,78,78,19,fill='#303747',outline='')
        g=GOLD
        if key=='tape':
            c.create_rectangle(87,46,135,81,outline=g,width=3)
            for x in (99,123): c.create_oval(x-7,52,x+7,66,outline=g,width=3)
            c.create_line(99,74,123,74,fill=g,width=3)
        elif key=='disc':
            c.create_oval(87,40,135,88,outline=g,width=3); c.create_oval(105,58,117,70,outline=g,width=3); c.create_line(119,55,127,47,fill=g,width=3)
        c.create_text(111,129,text=title,font=('Segoe UI',16,'bold'),fill=WHITE)
        c.create_text(111,155,text=desc,font=('Segoe UI',11),fill='#b9c5d7')
        c.create_text(111,191,text='→',font=('Segoe UI',20),fill=g)
        def hover(on): c.itemconfigure(panel,fill='#26334a' if on else '#1b2434',outline=GOLD if on else '#344158',width=2 if on else 1)
        c.bind('<Enter>',lambda e:hover(True)); c.bind('<Leave>',lambda e:hover(False)); c.bind('<FocusIn>',lambda e:hover(True)); c.bind('<FocusOut>',lambda e:hover(False)); c.bind('<Button-1>',lambda e:self.open(key)); c.bind('<Return>',lambda e:self.open(key)); c.bind('<space>',lambda e:self.open(key))
        return c
    def open(self,kind):
        if kind not in ('tape','disc'):return
        if not self.clear():return
        self.kind=kind
        try:
            if kind=='tape':from tape_digitizer import App
            elif kind=='disc':from disc_ripper import App
            a=App(self.body);self.current=a;a.pack(fill='both',expand=True);self.back.config(state='normal')
            if kind=='disc':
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
        try:
            p.mkdir(parents=True,exist_ok=True)
            if os.name=='nt':os.startfile(str(p))
            else:subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(p)])
        except Exception as e:messagebox.showerror('Cannot open folder',str(e))
    def quit_safe(self):
        if self.clear():self.destroy()
if __name__=='__main__':Suite().mainloop()
