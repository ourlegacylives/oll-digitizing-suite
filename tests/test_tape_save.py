import queue
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tape_digitizer as tape

FF=shutil.which('ffmpeg')
PROBE=shutil.which('ffprobe')

@unittest.skipUnless(FF and PROBE,'FFmpeg and FFprobe required')
class TapeSaveTests(unittest.TestCase):
    def make(self,path,seconds=2,audio=True,color=None):
        src=f'color=c={color}:size=160x120:rate=25:duration={seconds}' if color else f'testsrc2=size=160x120:rate=25:duration={seconds}'
        cmd=[FF,'-v','error','-y','-f','lavfi','-i',src]
        if audio:cmd+=['-f','lavfi','-i',f'sine=frequency=440:duration={seconds}','-c:a','aac']
        cmd+=['-c:v','libx264','-threads:v','1','-pix_fmt','yuv420p',str(path)]
        subprocess.run(cmd,check=True,timeout=30)
    def test_real_capture_with_unreadable_reconnect_segment_saves_good_video(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);good=root/'good.mkv';bad=root/'bad.mkv';out=root/'finished.mp4'
            self.make(good);bad.write_bytes(b'\x1a\x45\xdf\xa3' + b'broken header')
            w=tape.finalize_recording(FF,[(good,[]),(bad,[])],out,queue.Queue())
            self.assertTrue(out.is_file())
            self.assertTrue(any('1 capture segment' in x for x in w),w)
            self.assertAlmostEqual(tape.verify_saved(FF,out)[0],2,delta=.3)
            self.assertTrue(good.exists() and bad.exists())
    def test_header_only_capture_is_not_treated_as_video(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'empty.mkv'
            subprocess.run([FF,'-v','error','-y','-f','lavfi','-i','testsrc2=size=160x120:rate=25','-t','0','-c:v','libx264','-threads:v','1',str(p)],check=True)
            self.assertTrue(p.stat().st_size>0)
            with self.assertRaises(tape.UnreadableRecording):tape.video_sample(FF,p)
    def test_analysis_failure_saves_untrimmed_and_warns(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p=root/'original.mkv';out=root/'final.mp4';self.make(p,3)
            with patch.object(tape,'intervals',side_effect=RuntimeError('Cannot determine format after EOF')):
                warnings=tape.finalize_recording(FF,[(p,[(0,1)])],out,queue.Queue())
            self.assertTrue(any('without cleanup' in w for w in warnings),warnings)
            self.assertAlmostEqual(tape.verify_saved(FF,out)[0],3,delta=.3)
            self.assertTrue(p.exists())
            self.assertTrue(list((root/'OLL Recovery').glob('*-report.txt')))
    def test_clean_pause_cut_and_preserve_audio(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p=root/'original.mkv';out=root/'final.mp4';self.make(p,4)
            warnings=tape.finalize_recording(FF,[(p,[(1,2)])],out,queue.Queue())
            dur,audio=tape.verify_saved(FF,out)
            self.assertAlmostEqual(dur,3,delta=.4);self.assertTrue(audio)
            self.assertFalse(any('without cleanup' in w for w in warnings),warnings)
    def test_all_unreadable_no_fake_success(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p=root/'invalid.mkv';out=root/'nothing.mp4';p.write_bytes(b'invalid')
            with self.assertRaisesRegex(RuntimeError,'No playable footage'):
                tape.finalize_recording(FF,[(p,[])],out,queue.Queue())
            self.assertFalse(out.exists());self.assertTrue(p.exists())
    def test_valid_segments_around_bad_segment_join_with_audio(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);a=root/'first.mkv';b=root/'broken.mkv';c=root/'second.mkv';out=root/'final.mp4'
            self.make(a,2);b.write_bytes(b'bad');self.make(c,2,audio=False)
            warnings=tape.finalize_recording(FF,[(a,[]),(b,[]),(c,[])],out,queue.Queue(),untrimmed=True)
            dur,audio=tape.verify_saved(FF,out)
            self.assertAlmostEqual(dur,4,delta=.4);self.assertTrue(audio)
            self.assertTrue(any('no audio' in w for w in warnings),warnings)
            self.assertTrue(any('1 capture segment' in w for w in warnings),warnings)
    def test_known_blue_only_not_claimed_as_success(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p=root/'blue.mkv';out=root/'final.mp4';self.make(p,2,color='blue')
            with self.assertRaisesRegex(RuntimeError,'No playable footage'):
                tape.finalize_recording(FF,[(p,[])],out,queue.Queue())
            self.assertFalse(out.exists());self.assertTrue(p.exists())

class RecoveryFileTests(unittest.TestCase):
    def test_recovery_groups_one_session_in_order(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);sid='a'*32
            parts=[root/f'{sid}-{i:04}.mkv' for i in (1,0,10)]
            for p in parts:p.write_bytes(b'capture')
            (root/('b'*32+'-0000.mkv')).write_bytes(b'unrelated')
            (root/(sid+'-0000.mp4')).write_bytes(b'processed')
            self.assertEqual(tape.recovery_segments(parts[0]),[parts[1],parts[0],parts[2]])
    def test_publish_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);a=root/'source';b=root/'out.mp4';a.write_bytes(b'new');b.write_bytes(b'old')
            with self.assertRaises(RuntimeError):tape.publish_recording(a,b)
            self.assertEqual(b.read_bytes(),b'old');self.assertEqual(a.read_bytes(),b'new')
