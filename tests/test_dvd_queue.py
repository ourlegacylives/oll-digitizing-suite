import json
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import disc_ripper as disc

def make_job(base,name,dest=None):
    stage=base/f'stage-{name}';stage.mkdir()
    source=stage/'DVD source'/'VIDEO_TS';source.mkdir(parents=True)
    (source/'VTS_01_1.VOB').write_bytes(name.encode())
    target=dest or base/'output';target.mkdir(exist_ok=True)
    return disc.DvdJob(stage,source,target,name,'hb',len(name))

class FakeQueueEngine:
    def __init__(self,entered,release,completed,fail=()):
        self.entered=entered;self.release=release;self.completed=completed;self.fail=fail
        self.stop=None;self.events=None
    def check(self):
        if self.stop.is_set():raise disc.Cancelled()
    def encode_dvd(self,hb,source,stage,automatic):
        name=(source/'VTS_01_1.VOB').read_text()
        self.entered.put(name)
        self.events.put(('live_source',(source,1,120)))
        self.events.put(('live',(50,'Encoding',50,30,None)))
        while not self.release.wait(.02):self.check()
        self.check()
        if name in self.fail:raise RuntimeError('simulated failed title')
        ready=stage/'Verified';ready.mkdir()
        out=ready/'Title 01.mp4';out.write_bytes(name.encode())
        self.completed.append(name)
        return [(out,Path(out.name),True)]

class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.base=Path(self.temp.name)
        self.events=queue.Queue();self.entered=queue.Queue();self.release=threading.Event();self.completed=[]
        self.factory_calls=0;self.failure_names=set()
        def factory():
            self.factory_calls+=1
            return FakeQueueEngine(self.entered,self.release,self.completed,self.failure_names)
        self.q=disc.DvdQueue(self.events,threading.Lock(),engine_factory=factory)
    def tearDown(self):
        self.release.set()
        end=time.monotonic()+5
        while self.q.pending_count() and time.monotonic()<end:time.sleep(.02)
        self.q.close()
        if self.q.thread:self.q.thread.join(timeout=2)
        self.temp.cleanup()
    def wait_terminal(self,n):
        terminal={};end=time.monotonic()+5
        while len(terminal)<n and time.monotonic()<end:
            _,(key,kind,val)=self.events.get(timeout=max(.01,end-time.monotonic()))
            if kind in ('done','cancelled','failed'):terminal[key]=(kind,val)
        self.assertEqual(len(terminal),n)
        return terminal
    def test_read_second_disc_while_first_is_converting(self):
        first=make_job(self.base,'Client A',self.base/'dest A')
        self.q.submit(first);self.assertEqual(self.entered.get(timeout=3),'Client A')
        # The second physical disc is read while the first conversion is paused.
        physical=self.base/'disc B';physical.mkdir()
        src=physical/'VIDEO_TS';src.mkdir();(src/'VTS_01_1.VOB').write_bytes(b'Client B')
        secondstage=self.base/'stage B';secondstage.mkdir()
        local=disc.stage_dvd_source(physical,secondstage)
        dest=self.base/'dest B';dest.mkdir()
        second=disc.DvdJob(secondstage,local,dest,'Client B','hb',8)
        self.q.submit(second)
        self.assertEqual(self.q.pending_count(),2)
        self.assertEqual(self.q.reserved_bytes(),16)
        self.assertTrue(self.entered.empty(),'No two local encoders should run simultaneously')
        manifest=json.loads((secondstage/'Queue job.json').read_text())
        self.assertEqual(manifest['destination'],str(dest))
        self.assertEqual(manifest['name'],'Client B')
        self.release.set()
        result=self.wait_terminal(2)
        self.assertEqual(result[first.id][0],'done');self.assertEqual(result[second.id][0],'done')
        self.assertEqual((first.destination/'Client A.mp4').read_bytes(),b'Client A')
        self.assertEqual((second.destination/'Client B.mp4').read_bytes(),b'Client B')
        self.assertEqual(self.completed,['Client A','Client B'])
        self.assertEqual(self.factory_calls,1)
        self.assertFalse(first.stage.exists());self.assertFalse(second.stage.exists())
        self.assertEqual((src/'VTS_01_1.VOB').read_bytes(),b'Client B')
    def test_failure_keeps_local_copy_and_next_job_finishes(self):
        self.failure_names.add('bad')
        bad=make_job(self.base,'bad');good=make_job(self.base,'good')
        self.q.submit(bad);self.q.submit(good);self.release.set()
        result=self.wait_terminal(2)
        self.assertEqual(result[bad.id][0],'failed');self.assertEqual(result[good.id][0],'done')
        self.assertTrue((bad.source/'VTS_01_1.VOB').exists())
        self.assertEqual(json.loads((bad.stage/'Queue job.json').read_text())['state'],'needs attention')
        self.assertFalse((bad.destination/'bad.mp4').exists())
        self.assertTrue((good.destination/'good.mp4').exists())
    def test_cancelled_queued_and_running_jobs_keep_recovery_copy(self):
        first=make_job(self.base,'running');second=make_job(self.base,'waiting');third=make_job(self.base,'good')
        self.q.submit(first);self.assertEqual(self.entered.get(timeout=3),'running')
        self.q.submit(second);self.q.submit(third)
        self.assertTrue(self.q.cancel(second.id));self.assertTrue(self.q.cancel(first.id))
        self.release.set();result=self.wait_terminal(3)
        self.assertEqual(result[first.id][0],'cancelled');self.assertEqual(result[second.id][0],'cancelled')
        self.assertEqual(result[third.id][0],'done')
        for job in (first,second):
            self.assertTrue(job.source.exists());self.assertEqual(json.loads((job.stage/'Queue job.json').read_text())['state'],'cancelled')
            self.assertFalse((job.destination/f'{job.name}.mp4').exists())
    def test_unlimited_number_of_waiting_jobs_and_close_protection(self):
        jobs=[make_job(self.base,f'job{i}') for i in range(12)]
        for job in jobs:self.q.submit(job)
        self.assertEqual(self.q.pending_count(),12)
        self.assertEqual(self.q.storage_reservation(),(sum(j.source_bytes for j in jobs),max(j.source_bytes for j in jobs)))
        with self.assertRaisesRegex(RuntimeError,'finish before closing'):self.q.close()
        self.release.set();result=self.wait_terminal(12)
        self.assertTrue(all(k=='done' for k,_ in result.values()))

    def test_same_volume_fast_save_does_not_require_an_extra_full_file_of_space(self):
        job=make_job(self.base,'fastsave')
        probe=job.destination/'link-probe'
        try:disc.os.link(job.source/'VTS_01_1.VOB',probe)
        except OSError:self.skipTest('Local filesystem does not support hard links')
        else:probe.unlink()
        self.q.submit(job)
        self.assertEqual(self.entered.get(timeout=3),'fastsave')
        with patch.object(disc.shutil,'disk_usage',return_value=type('Space',(),{'free':0})()):
            self.release.set();result=self.wait_terminal(1)
        self.assertEqual(result[job.id][0],'done')
        self.assertEqual((job.destination/'fastsave.mp4').read_bytes(),b'fastsave')
        self.assertFalse(job.stage.exists())

    def test_output_storage_preflight_preserves_verified_video(self):
        job=make_job(self.base,'lowspace')
        self.q.submit(job)
        self.assertEqual(self.entered.get(timeout=3),'lowspace')
        with patch.object(disc.shutil,'disk_usage',return_value=type('Space',(),{'free':0})()),patch.object(disc,'same_filesystem',return_value=False):
            self.release.set()
            result=self.wait_terminal(1)
        kind,(path,detail)=result[job.id]
        self.assertEqual(kind,'failed')
        self.assertIn('Not enough space in the output folder',detail)
        self.assertTrue((path/'Verified'/'Title 01.mp4').is_file())
        self.assertFalse((job.destination/'lowspace.mp4').exists())

class StorageTests(unittest.TestCase):
    def test_reserves_for_all_pending_outputs_and_single_largest_staging_job(self):
        base=disc.DVD_STORAGE_BUFFER
        self.assertEqual(disc.dvd_space_required(100,200,150,True),base+100+200+100+150)
        self.assertEqual(disc.dvd_space_required(300,200,150,True),base+300+200+300+300)
    def test_refusal_before_copy_when_pending_reserve_would_exceed_free_space(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'disc';source=root/'VIDEO_TS';source.mkdir(parents=True)
            (source/'VTS_01_1.VOB').write_bytes(b'1234567890')
            stage=Path(td)/'stage';stage.mkdir()
            required=disc.dvd_space_required(10,40,20,True)
            with patch.object(disc.shutil,'disk_usage',return_value=type('Space',(),{'free':required-1})()):
                with self.assertRaisesRegex(disc.InsufficientDvdStorage,'available; approximately'):
                    disc.stage_dvd_source(root,stage,reserve_bytes=40,reserve_output=True,largest_pending_bytes=20)
            self.assertEqual(list(stage.iterdir()),[])
            with patch.object(disc.shutil,'disk_usage',return_value=type('Space',(),{'free':required})()):
                local=disc.stage_dvd_source(root,stage,reserve_bytes=40,reserve_output=True,largest_pending_bytes=20)
            self.assertEqual((local/'VTS_01_1.VOB').read_bytes(),b'1234567890')

class WatchdogTests(unittest.TestCase):
    def engine(self):
        engine=disc.DvdEngine();engine.events=queue.Queue();return engine
    def test_repeated_same_percent_is_detected_as_stalled(self):
        with tempfile.TemporaryDirectory() as td:
            engine=self.engine();out=Path(td)/'test.mp4';log=Path(td)/'test.log'
            code='import time;\nwhile True:\n print("Encoding: task 1 of 1, 24.00 %",flush=True);time.sleep(.05)'
            started=time.monotonic()
            with patch.object(disc,'DVD_STALL_SECONDS',.4),patch.object(disc,'DVD_WAIT_NOTICE_SECONDS',.1):
                with self.assertRaises(disc.DvdStalled):
                    engine.command([sys.executable,'-u','-c',code,'-t','1','-o',str(out)],log_path=log)
            self.assertLess(time.monotonic()-started,4)
            self.assertIsNone(engine.proc)
            self.assertIn('24.00 %',log.read_text())
            self.assertTrue(any(k=='watchdog' and v for k,v in engine.events.queue))
    def test_output_growth_prevents_false_stall_despite_unchanged_percent(self):
        with tempfile.TemporaryDirectory() as td:
            engine=self.engine();out=Path(td)/'test.mp4'
            code='import time,sys;\nwith open(sys.argv[-1],"wb") as f:\n for i in range(12):\n  f.write(b"x"*100);f.flush();print("Encoding: task 1 of 1, 24.00 %",flush=True);time.sleep(.08)'
            with patch.object(disc,'DVD_STALL_SECONDS',.4),patch.object(disc,'DVD_WAIT_NOTICE_SECONDS',.1):
                engine.command([sys.executable,'-u','-c',code,'-t','1','-o',str(out)])
            self.assertEqual(out.stat().st_size,1200)
    def test_verification_timeout_terminates_unresponsive_process(self):
        engine=self.engine()
        with patch.object(disc,'DVD_VERIFY_TIMEOUT_SECONDS',.4),patch.object(disc,'DVD_WAIT_NOTICE_SECONDS',.1):
            with self.assertRaisesRegex(disc.DvdStalled,'verification did not finish'):
                engine.command([sys.executable,'-c','import time; time.sleep(10)'])
        self.assertIsNone(engine.proc)
    def test_scan_watchdog_terminates_stalled_process(self):
        with tempfile.TemporaryDirectory() as td:
            engine=self.engine();log=Path(td)/'scan.log';real=disc.subprocess.Popen
            def simulate(args,**kwargs):
                return real([sys.executable,'-c','import time;time.sleep(10)'],**kwargs)
            with patch.object(disc.subprocess,'Popen',side_effect=simulate),patch.object(disc,'DVD_STALL_SECONDS',.4),patch.object(disc,'DVD_WAIT_NOTICE_SECONDS',.1):
                with self.assertRaisesRegex(disc.DvdStalled,'title scan stopped progressing'):
                    engine.scan_dvd_titles('hb',Path(td),[],log)
            self.assertIsNone(engine.proc)


class BenchmarkTests(unittest.TestCase):
    def test_benchmark_faster_verified_hardware_and_cache(self):
        with tempfile.TemporaryDirectory() as td:
            engine=disc.DvdEngine();engine.events=queue.Queue()
            duration=[0.0];calls=[]
            def bounded(args,timeout=30):
                calls.append(args)
                if args[0]=='hb':
                    enc=args[args.index('-e')+1]
                    duration[0]+={'x264':4,'qsv_h264':1,'nvenc_h264':.5}[enc]
                    if enc=='nvenc_h264':raise RuntimeError('GPU did not initialize')
                    Path(args[args.index('-o')+1]).write_bytes(b'video')
                    return ''
                if args[0]=='probe':
                    return json.dumps({'streams':[{'codec_name':'h264','codec_type':'video','duration':'24'}],'format':{'duration':'24'}})
                return ''
            with patch.object(engine,'hardware',return_value=['qsv_h264','nvenc_h264']),patch.object(engine,'bounded',side_effect=bounded),patch.object(disc,'executable',side_effect=lambda name:'probe' if name=='ffprobe' else 'ff'),patch.object(disc.time,'monotonic',side_effect=lambda:duration[0]):
                self.assertEqual(engine.select_dvd_encoder('hb',Path(td)),'qsv_h264')
                count=len(calls)
                self.assertEqual(engine.select_dvd_encoder('hb',Path(td)),'qsv_h264')
                self.assertEqual(len(calls),count)
                engine.disable_dvd_encoder('hb')
                self.assertEqual(engine.select_dvd_encoder('hb',Path(td)),'x264')
                self.assertEqual(len(calls),count)
    def test_no_hardware_skips_benchmark(self):
        engine=disc.DvdEngine();engine.events=queue.Queue()
        with patch.object(engine,'hardware',return_value=[]),patch.object(engine,'bounded') as bounded:
            self.assertEqual(engine.select_dvd_encoder('hb',Path('.')),'x264')
            bounded.assert_not_called()
