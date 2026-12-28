import hashlib
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import disc_ripper as disc
import suite

class DiscOutputTests(unittest.TestCase):
    def create(self,root,names):
        stage=root/'stage';stage.mkdir();dest=root/'out';dest.mkdir()
        files=[]
        for i,name in enumerate(names):
            p=stage/f'audio-{i:03}.mp3';p.write_bytes(b'mp3 data'+bytes([i]));files.append((p,name))
        return files,stage,dest
    def test_multi_track_folder_and_custom_names(self):
        with tempfile.TemporaryDirectory() as td:
            files,stage,dest=self.create(Path(td),['Grandma interview','Track 02'])
            folder=disc.publish_audio_outputs(files,stage,dest,'Family CD','separate')
            self.assertEqual(folder,dest/'Family CD')
            self.assertEqual(sorted(p.name for p in folder.iterdir()),['Grandma interview.mp3','Track 02.mp3'])
            self.assertEqual(list(dest.iterdir()),[folder])
    def test_single_and_merged_file_export_directly(self):
        for mode in ('merge','separate'):
            with tempfile.TemporaryDirectory() as td:
                files,stage,dest=self.create(Path(td),['Family'])
                file=disc.publish_audio_outputs(files,stage,dest,'Family',mode)
                self.assertEqual(file,dest/'Family.mp3')
                self.assertTrue(file.is_file())
                self.assertEqual(list(dest.iterdir()),[file])
    def test_single_audio_existing_file_and_cancel(self):
        with tempfile.TemporaryDirectory() as td:
            files,stage,dest=self.create(Path(td),['Family'])
            old=dest/'Family.mp3';old.write_bytes(b'original')
            def check():
                if (dest/'Family (2).mp3').exists():raise disc.Cancelled()
            with self.assertRaises(disc.Cancelled):
                disc.publish_audio_outputs(files,stage,dest,'Family','merge',check)
            self.assertEqual(list(dest.iterdir()),[old])
            self.assertEqual(old.read_bytes(),b'original')
            verified=stage/'Verified'/'Family.mp3'
            self.assertTrue(verified.exists())
            file=disc.publish_audio_outputs([(verified,'Family')],stage,dest,'Family','merge')
            self.assertEqual(file,dest/'Family (2).mp3')
            self.assertEqual(old.read_bytes(),b'original')
    def test_same_name_never_overwrites_existing_album(self):
        with tempfile.TemporaryDirectory() as td:
            files,stage,dest=self.create(Path(td),['Track 01','Track 02'])
            old=dest/'Family CD';old.mkdir();(old/'Track 01.mp3').write_bytes(b'original')
            folder=disc.publish_audio_outputs(files,stage,dest,'Family CD','separate')
            self.assertEqual(folder,dest/'Family CD (2)')
            self.assertEqual((old/'Track 01.mp3').read_bytes(),b'original')
    def test_cancel_keeps_verified_local_tracks_and_removes_partial_album(self):
        with tempfile.TemporaryDirectory() as td:
            files,stage,dest=self.create(Path(td),['Track 01','Track 02'])
            def check():
                if (dest/'Family CD'/'Track 01.mp3').is_file():raise disc.Cancelled()
            with self.assertRaises(disc.Cancelled):
                disc.publish_audio_outputs(files,stage,dest,'Family CD','separate',check)
            self.assertFalse((dest/'Family CD').exists())
            self.assertEqual(len(list((stage/'Verified').glob('*.mp3'))),2)

class MonitorTests(unittest.TestCase):
    def test_stall_timeout(self):
        start=time.monotonic()
        with self.assertRaisesRegex(RuntimeError,'stopped responding'):
            list(suite.monitored_output([sys.executable,'-c','import time;time.sleep(15)'],idle_seconds=.35))
        self.assertLess(time.monotonic()-start,5)
    def test_progress_that_never_advances_is_stopped(self):
        code='import time;\nwhile True: print("out_time_us=0",flush=True);time.sleep(.05)'
        start=time.monotonic()
        with self.assertRaisesRegex(RuntimeError,'no media progress'):
            list(suite.monitored_output([sys.executable,'-c',code],idle_seconds=.35,media_progress=True))
        self.assertLess(time.monotonic()-start,5)
    def test_merge_adjacent_intervals(self):
        self.assertEqual(suite.merge_intervals([(4,7),(5,9),(9,12),(-1,1),(15,40)],20),[(0,1),(4,12),(15,20)])

@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg tools required')
class ProcessingTests(unittest.TestCase):
    def ff(self,*args):
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y',*args],check=True,timeout=30)
    def test_batch_blue_black_corrupt_unchanged_history_and_nested(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);nested=root/'Client';nested.mkdir()
            source=nested/'mixed.mp4';clean=root/'clean.mp4';bad=root/'bad.mp4';audible=root/'audible-black.mp4'
            self.ff('-f','lavfi','-i','testsrc2=size=160x120:rate=25:duration=4','-f','lavfi','-i','color=c=blue:s=160x120:r=25:d=4','-f','lavfi','-i','color=c=black:s=160x120:r=25:d=12','-f','lavfi','-i','testsrc2=size=160x120:rate=25:duration=4','-f','lavfi','-i','anullsrc=r=44100:cl=stereo:d=24','-filter_complex','[0:v][1:v][2:v][3:v]concat=n=4:v=1:a=0[v]','-map','[v]','-map','4:a','-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-c:a','aac',str(source))
            self.ff('-f','lavfi','-i','testsrc2=size=160x120:rate=25:duration=3','-c:v','libx264','-threads','2','-pix_fmt','yuv420p',str(clean))
            self.ff('-f','lavfi','-i','color=c=black:s=160x120:r=25:d=12','-f','lavfi','-i','sine=frequency=440:duration=12','-map','0:v','-map','1:a','-c:v','libx264','-threads','2','-c:a','aac',str(audible))
            bad.write_bytes(b'damaged input')
            original=hashlib.sha256(source.read_bytes()).hexdigest()
            class Worker:
                def __init__(self):self.events=queue.Queue();self.stop_event=threading.Event()
            def batch():
                w=Worker();suite.ProcessApp.work(w,root,recursive=True);return list(w.events.queue)
            events=batch()
            self.assertIn(('done','1 processed · 0 skipped · 2 unchanged · 1 failed'),events)
            output=root/'Processed'/'Client'/'mixed-mp4-processed.mp4'
            self.assertTrue(output.is_file())
            duration,_,audio=suite.probe_video(output)
            self.assertAlmostEqual(duration,8.4,delta=.5);self.assertIsNotNone(audio)
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),original)
            self.assertIn(('done','0 processed · 3 skipped · 0 unchanged · 1 failed'),batch())
            self.assertEqual(len(list((root/'Processed').rglob('*.mp4'))),1)
    def test_silent_video_with_no_audio(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'black.mp4'
            self.ff('-f','lavfi','-i','color=c=black:s=160x120:r=25:d=12','-c:v','libx264','-threads','2',str(p))
            runs,keep,audio,_,_=suite.blue_ranges(p)
            self.assertTrue(runs);self.assertIsNone(audio);self.assertFalse(keep)

if __name__=='__main__':unittest.main()
