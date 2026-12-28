import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import tape_digitizer as tape

def monochrome():
    ramp=np.tile(np.linspace(38,220,480,dtype=np.uint8),(270,1))
    return np.repeat(ramp[:,:,None],3,axis=2)

def color():
    a=monochrome().astype(np.int16)
    a[:,:,0]=np.minimum(255,a[:,:,0]+35)
    a[:,:,2]=np.maximum(0,a[:,:,2]-30)
    return a.astype(np.uint8)

def feed(m,frame,start,end,step=.25):
    return [t for t in np.arange(start,end+step/2,step) if m.observe(frame,float(t))]

class ColorDetectorTests(unittest.TestCase):
    def test_active_monochrome_and_color(self):
        a=monochrome()
        self.assertEqual(tape.picture_color(a),'mono')
        self.assertEqual(tape.picture_color(color()),'color')
        # Small analog chroma noise isn't enough to count as genuine color.
        a[:,:,0]=np.minimum(a[:,:,0].astype(np.int16)+5,255)
        self.assertEqual(tape.picture_color(a),'mono')

    def test_uniform_blank_and_standby_ignored(self):
        for value in [(0,0,0),(255,255,255),(100,100,100),(0,0,255)]:
            frame=np.full((270,480,3),value,dtype=np.uint8)
            self.assertEqual(tape.picture_color(frame),'unknown')
            framed=frame.copy();framed[:,:80]=0;framed[:,-80:]=0
            self.assertEqual(tape.picture_color(framed),'unknown')
            self.assertEqual(feed(tape.ColorReconnectMonitor(),frame,0,15),[])

    def test_long_monochrome_only_one_reconnect_even_after_restart(self):
        m=tape.ColorReconnectMonitor()
        self.assertEqual(feed(m,monochrome(),0,8),[8.0])
        m.new_stream()
        self.assertEqual(feed(m,monochrome(),12,90),[])
        self.assertEqual(m.retries,1)

    def test_short_monochrome_and_gap_do_not_trigger(self):
        m=tape.ColorReconnectMonitor()
        self.assertEqual(feed(m,monochrome(),0,5),[])
        self.assertEqual(feed(m,color(),5.25,10),[])
        self.assertEqual(feed(m,monochrome(),10.25,15),[])
        self.assertFalse(m.observe(monochrome(),50))
        self.assertEqual(feed(m,monochrome(),50.25,55),[])

    def test_color_rearms_after_cooldown_and_cap(self):
        m=tape.ColorReconnectMonitor()
        self.assertEqual(feed(m,monochrome(),0,8),[8])
        m.new_stream()
        self.assertEqual(feed(m,color(),12,20),[])
        self.assertEqual(feed(m,monochrome(),20.25,37),[])
        self.assertEqual(feed(m,color(),37.25,44),[])
        self.assertTrue(m.armed)
        self.assertEqual(feed(m,monochrome(),44.25,52.25),[52.25])
        m.new_stream()
        self.assertEqual(feed(m,color(),80,86),[])
        self.assertEqual(feed(m,monochrome(),86.25,94.25),[94.25])
        m.new_stream()
        self.assertEqual(feed(m,color(),130,140),[])
        self.assertEqual(feed(m,monochrome(),140.25,160),[])
        self.assertEqual(m.retries,3)

    def test_intentional_monochrome_optout(self):
        m=tape.ColorReconnectMonitor(enabled=False)
        self.assertEqual(feed(m,monochrome(),0,25),[])
        self.assertEqual(m.retries,0)

class RecoveryIntegrationTests(unittest.TestCase):
    def test_capture_reopens_and_preserves_both_segments(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);raw=root/'source.mkv';out=root/'export.mp4'
            class Stop:
                stopped=False
                def is_set(self):return self.stopped
                def wait(self,_):return self.stopped
            stop=Stop();monitors=[];paths=[]
            def capture(exe,source,part,stop,events,monitor):
                monitors.append(monitor);paths.append(part)
                part.write_bytes(b'captured segment')
                if len(monitors)==1:
                    self.assertEqual(feed(monitor,monochrome(),0,8),[8])
                    raise tape.ColorReconnect('color loss')
                monitor.new_stream()
                self.assertEqual(feed(monitor,monochrome(),12,25),[])
                stop.stopped=True
            def finalize(exe,segments,out,events):
                self.assertEqual([p for p,_ in segments],paths)
                self.assertTrue(all(p.exists() for p in paths))
                out.write_bytes(b'finished recording')
                return []
            with patch.object(tape,'capture',side_effect=capture),patch.object(tape,'finalize_recording',side_effect=finalize):
                warnings=tape.recover_recording('ffmpeg','capture',raw,out,stop,queue.Queue(),[],time.monotonic())
            self.assertIs(monitors[0],monitors[1])
            self.assertEqual(len(paths),2);self.assertTrue(out.exists())
            self.assertTrue(any('1 automatic color reconnect' in w for w in warnings))

    def test_live_capture_reconnect_sends_graceful_quit_even_if_preview_queue_full(self):
        # Fake FFmpeg process continuously produces monochrome RGB preview
        # frames; it closes its raw capture only after receiving q on stdin.
        script="""import sys, threading, time
from pathlib import Path
frame=Path(sys.argv[1]).read_bytes()
dst=Path(sys.argv[2])
stop=threading.Event()
def listen():
    if sys.stdin.buffer.readline()==b'q\\n':
        dst.write_bytes(b'closed capture')
        stop.set()
threading.Thread(target=listen,daemon=True).start()
while not stop.is_set():
    sys.stdout.buffer.write(frame);sys.stdout.buffer.flush();time.sleep(.07)
"""
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);script_path=root/'fake.py';script_path.write_text(script)
            frame=root/'frame';frame.write_bytes(monochrome().tobytes())
            raw=root/'capture.mkv';events=queue.Queue()
            for i in range(6):events.put(('preview','old'))
            real_popen=subprocess.Popen
            def launch(_,**kw):return real_popen([sys.executable,str(script_path),str(frame),str(raw)],**kw)
            with patch.object(tape.sp,'Popen',side_effect=launch),patch.object(tape,'COLOR_LOSS_SECONDS',.2):
                with self.assertRaises(tape.ColorReconnect):
                    tape.capture('ffmpeg','device',raw,threading.Event(),events,tape.ColorReconnectMonitor())
            self.assertEqual(raw.read_bytes(),b'closed capture')
            self.assertTrue(any(k=='reconnecting' and 'Color loss' in v for k,v in events.queue))

if __name__=='__main__':unittest.main()
