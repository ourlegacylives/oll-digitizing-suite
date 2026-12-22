import contextlib
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import native_cd as cd
import disc_ripper as disc

class ReadTests(unittest.TestCase):
    def test_adapts_to_smaller_block(self):
        calls=[];retries=[]
        def io(code,payload,size):
            offset,count,mode=struct.unpack('<qII',payload)
            calls.append((offset//2048,count))
            self.assertEqual(mode,2)
            if count>2:raise OSError('I/O device error')
            return b'\x01'*size
        raw,n=cd.read_audio_block(io,75,16,lambda:None,lambda *info:retries.append(info),pause=lambda _:None)
        self.assertEqual(n,2);self.assertEqual(len(raw),4704)
        self.assertEqual([v[1] for v in calls],[16,16,8,8,4,4,2])
        self.assertTrue(all(pos==75 for pos,count in calls))
        self.assertTrue(retries)

    def test_single_sector_retry_recovers_without_padding(self):
        calls=[]
        def io(code,payload,size):
            calls.append(size)
            if len(calls)<4:raise OSError('temporary read error')
            return b'\x07'*size
        raw,n=cd.read_audio_block(io,0,1,lambda:None,pause=lambda _:None)
        self.assertEqual((raw,n),(b'\x07'*2352,1))
        self.assertEqual(len(calls),4)

    def test_permanent_failure_reports_sector_and_does_not_return_audio(self):
        def io(*args):raise OSError('I/O device error')
        with self.assertRaisesRegex(cd.DiscReadError,'sector 345'):
            cd.read_audio_block(io,345,16,lambda:None,pause=lambda _:None)

    def test_short_read_is_retried(self):
        calls=[]
        def io(code,payload,size):
            calls.append(size)
            return b'\x03'*(size-1 if len(calls)==1 else size)
        raw,n=cd.read_audio_block(io,0,4,lambda:None,pause=lambda _:None)
        self.assertEqual((len(raw),n),(4*2352,4))
        self.assertEqual(len(calls),2)

    def test_cancellation_interrupts_retries(self):
        def io(*args):raise OSError('I/O device error')
        def check():
            if called[0]:raise disc.Cancelled()
        called=[False]
        def pause(_):called[0]=True
        with self.assertRaises(disc.Cancelled):
            cd.read_audio_block(io,0,16,check,pause=pause)

    def test_extract_recovers_every_sector_in_order(self):
        # Two seconds of synthetic raw audio with distinct per-sector contents.
        start,end=0,150
        toc=bytes([0,18,1,1])+bytes([0,0,1,0,0,0,2,0])+bytes([0,0,0xaa,0,0,0,4,0])
        def io(code,payload,size):
            if code==0x24000:return toc
            offset,n,mode=struct.unpack('<qII',payload)
            if n>4:raise OSError('simulated drive does not support large reads')
            pos=offset//2048
            return b''.join(bytes([i%256])*2352 for i in range(pos,pos+n))
        @contextlib.contextmanager
        def drive(root):yield io
        with tempfile.TemporaryDirectory() as td,patch.object(cd,'drive',drive),patch.object(cd,'read_audio_block',wraps=lambda io,pos,n,check,retry: read_original(io,pos,n,check,retry,pause=lambda _:None)):
            target=Path(td)/'test.wav'
            progress=[]
            cd.extract('D:',1,target,lambda:None,progress.append,expected_range=(start,end))
            with wave.open(str(target),'rb') as r:
                self.assertEqual(r.getnframes(),150*588)
                self.assertEqual(r.readframes(r.getnframes()),b''.join(bytes([i%256])*2352 for i in range(150)))
            self.assertEqual(progress[-1],1)
read_original=cd.read_audio_block

class VerifiedOutputTests(unittest.TestCase):
    def test_verified_sources_publish_without_copying_or_self_collision(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);stage=p/'stage';stage.mkdir();ready=stage/'Verified';ready.mkdir();dest=p/'dest';dest.mkdir()
            one=ready/'Track 01.mp3';two=ready/'Track 02.mp3';one.write_bytes(b'one');two.write_bytes(b'two')
            folder=disc.publish_audio_outputs([(one,one.stem),(two,two.stem)],stage,dest,'Album','separate')
            self.assertEqual((folder/'Track 01.mp3').read_bytes(),b'one')
            self.assertEqual((folder/'Track 02.mp3').read_bytes(),b'two')
            self.assertFalse(ready.exists())

if __name__=='__main__':unittest.main()
