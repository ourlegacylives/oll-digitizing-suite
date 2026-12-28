import json
import queue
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
    def test_bounded_queue_and_close_protection(self):
        jobs=[make_job(self.base,f'job{i}') for i in range(4)]
        for job in jobs[:3]:self.q.submit(job)
        with self.assertRaisesRegex(RuntimeError,'queue is full'):self.q.submit(jobs[3])
        with self.assertRaisesRegex(RuntimeError,'finish before closing'):self.q.close()
        self.release.set();self.wait_terminal(3)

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
