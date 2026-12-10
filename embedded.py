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
