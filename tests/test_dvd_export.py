import json
import queue
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import disc_ripper as disc

def title(index=1,length=120,chapters=()):
    return {'Index':index,'Duration':{'Ticks':length*90000},'ChapterList':[{'Duration':{'Ticks':x*90000}} for x in chapters]}

def info(actual,container=None,chapters=()):
    start=0;markers=[]
    for d in chapters:
        markers.append({'start_time':str(start),'end_time':str(start+d)});start+=d
    return {'streams':[{'codec_type':'video','codec_name':'h264','duration':str(actual)}],
        'format':{'duration':str(container if container is not None else actual)},'chapters':markers}

class DurationTests(unittest.TestCase):
    def test_video_stream_wins_over_trailing_container_timestamp(self):
        self.assertEqual(disc.dvd_duration_check(info(120,150),title()),120)
    def test_shortened_video_cannot_hide_behind_full_audio_duration(self):
        with self.assertRaisesRegex(RuntimeError,'duration mismatch'):
            disc.dvd_duration_check(info(70,120),title())
    def test_hms_and_time_base_fallbacks(self):
        t={'Duration':{'Hours':0,'Minutes':2,'Seconds':0}}
        probe=info(120);probe['streams'][0].pop('duration')
        probe['streams'][0].update(time_base='1/90000',duration_ts=10800000)
        self.assertEqual(disc.dvd_duration_check(probe,t),120)
    def test_reconcile_metadata_only_when_chapters_confirm(self):
        t=title(length=120,chapters=(56,56))
        self.assertEqual(disc.dvd_duration_check(info(112,chapters=(56,56)),t),112)
        for probe in (info(112),info(112,chapters=(112,)),info(112,chapters=(30,82)),info(56,chapters=(56,))):
            with self.assertRaises(RuntimeError):disc.dvd_duration_check(probe,t)
    def test_unrealistically_large_metadata_discrepancy_not_accepted(self):
        with self.assertRaises(RuntimeError):
            disc.dvd_duration_check(info(110,chapters=(55,55)),title(length=180,chapters=(55,55)))
    def test_short_title_truncation_not_accepted(self):
        with self.assertRaises(RuntimeError):disc.dvd_duration_check(info(1),title(length=4))
    def test_alternate_reader_checks_title_number_and_chapters(self):
        t=title(chapters=(60,60))
        self.assertTrue(disc.same_dvd_title(t,title(chapters=(60,60))))
        self.assertFalse(disc.same_dvd_title(t,title(index=2,chapters=(60,60))))
        self.assertFalse(disc.same_dvd_title(t,title(length=80,chapters=(40,40))))
        self.assertFalse(disc.same_dvd_title(t,title(chapters=(30,90))))

class OutputTests(unittest.TestCase):
    def create(self,root,files):
        dest=root/'output';dest.mkdir();stage=root/'stage';stage.mkdir();out=[]
        for i,(rel,video) in enumerate(files):
            actual=stage/str(i);actual.write_bytes(('file'+str(i)).encode());out.append((actual,Path(rel),video))
        return dest,out
    def test_multiple_dvd_titles_grouped(self):
        with tempfile.TemporaryDirectory() as td:
            dest,out=self.create(Path(td),[('Title 01.mp4',True),('Title 02.mp4',True)])
            folder=disc.publish_disc_outputs(out,dest,'Family memories')
            self.assertEqual(folder,dest/'Family memories')
            self.assertEqual(sorted(p.name for p in folder.iterdir()),['Title 01.mp4','Title 02.mp4'])
    def test_single_video_named_directly(self):
        with tempfile.TemporaryDirectory() as td:
            dest,out=self.create(Path(td),[('Title 03.mp4',True)])
            file=disc.publish_disc_outputs(out,dest,'Wedding')
            self.assertEqual(file,dest/'Wedding.mp4')
            self.assertEqual(file.read_bytes(),b'file0')
            self.assertEqual(list(dest.iterdir()),[file])
    def test_mixed_data_preserves_original_structure(self):
        with tempfile.TemporaryDirectory() as td:
            dest,out=self.create(Path(td),[('A/photo.jpg',False),('B/photo.jpg',False),('B/movie.mp4',True),('notes.txt',False),('sound.wav',False)])
            folder=disc.publish_disc_outputs(out,dest,'Data disc')
            self.assertEqual(sorted(p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()),['A/photo.jpg','B/movie.mp4','B/photo.jpg','notes.txt','sound.wav'])
    def test_existing_folder_and_cancel_safe(self):
        with tempfile.TemporaryDirectory() as td:
            dest,out=self.create(Path(td),[('A/one.jpg',False),('B/two.jpg',False)])
            old=dest/'Data';old.mkdir();(old/'test').write_text('old')
            def check():
                if (dest/'Data (2)'/'A'/'one.jpg').exists():raise disc.Cancelled()
            with self.assertRaises(disc.Cancelled):
                disc.publish_disc_outputs(out,dest,'Data',check)
            self.assertFalse((dest/'Data (2)').exists())
            self.assertEqual((old/'test').read_text(),'old')
            self.assertTrue(all(p.exists() for p,_,_ in out))
    def test_single_data_file_preserves_name(self):
        with tempfile.TemporaryDirectory() as td:
            dest,out=self.create(Path(td),[('A/notes.txt',False)])
            file=disc.publish_disc_outputs(out,dest,'Disc')
            self.assertEqual(file,dest/'notes.txt')
            self.assertTrue(file.exists())
            self.assertEqual(list(dest.iterdir()),[file])

    def test_single_disc_collision_gets_numbered_file(self):
        with tempfile.TemporaryDirectory() as td:
            dest,out=self.create(Path(td),[('Title 01.mp4',True)])
            old=dest/'Wedding.mp4';old.write_bytes(b'original')
            file=disc.publish_disc_outputs(out,dest,'Wedding')
            self.assertEqual(file,dest/'Wedding (2).mp4')
            self.assertEqual(file.read_bytes(),b'file0')
            self.assertEqual(old.read_bytes(),b'original')

    def test_single_file_cancel_rolls_back_new_file(self):
        with tempfile.TemporaryDirectory() as td:
            dest,out=self.create(Path(td),[('A/notes.txt',False)])
            def check():
                if (dest/'notes.txt').exists():raise disc.Cancelled()
            with self.assertRaises(disc.Cancelled):
                disc.publish_disc_outputs(out,dest,'Data',check)
            self.assertEqual(list(dest.iterdir()),[])
            self.assertTrue(out[0][0].exists())

class FakeDvdApp:
    dvd=disc.App.dvd
    def __init__(self,fail_every=False):
        self.events=queue.Queue();self.preferred_encoder=None;self.attempts=[];self.fail_every=fail_every
    def check(self):pass
    def hardware(self,hb):return []
    def scan_dvd_titles(self,hb,source,reader,log):
        return [title(1),title(2)]
    def command(self,args,report=None,log_path=None):
        out=Path(args[args.index('-o')+1]);out.write_bytes(b'video')
        self.attempts.append((args[args.index('-t')+1],'--no-dvdnav' in args))
    def verify_video(self,out,t):
        if t['Index']==1 and (self.fail_every or not self.attempts[-1][1]):
            raise RuntimeError('DVD title duration mismatch')

class WorkflowTests(unittest.TestCase):
    def test_dvd_alternate_reader_recovers_then_continues(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'disc';root.mkdir();stage=Path(td)/'stage';stage.mkdir()
            app=FakeDvdApp()
            out=app.dvd('HandBrakeCLI',root,stage,True)
            self.assertEqual(app.attempts,[('1',False),('1',True),('2',False)])
            self.assertEqual([p.name for p,_,_ in out],['Title 01.mp4','Title 02.mp4'])
    def test_persistent_failure_keeps_later_verified_title_and_report(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'disc';root.mkdir();stage=Path(td)/'stage';stage.mkdir()
            app=FakeDvdApp(fail_every=True)
            with self.assertRaisesRegex(RuntimeError,'1 of 2 DVD titles verified'):
                app.dvd('HandBrakeCLI',root,stage,True)
            self.assertEqual([p.name for p in (stage/'Verified').iterdir()],['Title 02.mp4'])
            self.assertTrue((stage/'DVD recovery report.txt').is_file())
            self.assertTrue(list((stage/'Attempts').glob('*.review.mp4')))

@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
class RealVideoTests(unittest.TestCase):
    def test_verification_of_real_synthetic_video(self):
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/'test.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=160x120:rate=25:duration=5','-c:v','libx264','-threads','1',str(out)],check=True)
            class App:
                verify_video=disc.App.verify_video
                def check(self):pass
                def command(self,args,report=None):
                    r=subprocess.run(args,capture_output=True,text=True,check=True)
                    if report:report(r.stdout+r.stderr)
            App().verify_video(out,title(length=5))
            with self.assertRaises(RuntimeError):App().verify_video(out,title(length=15))
