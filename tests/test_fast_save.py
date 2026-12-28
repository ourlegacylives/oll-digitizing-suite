import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import disc_ripper as disc

class FastSaveTests(unittest.TestCase):
    def create(self,root):
        stage=root/'stage';stage.mkdir();dest=root/'export';dest.mkdir()
        p=stage/'verified.mp4';p.write_bytes(b'original:'*4096)
        return p,dest
    def require_hardlink(self,source,dest):
        probe=dest/'probe'
        try:os.link(source,probe)
        except OSError:self.skipTest('Test filesystem does not support hard links')
        else:probe.unlink()
    def test_same_volume_move_never_reads_or_copies_media_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            source,dest=self.create(Path(td));self.require_hardlink(source,dest)
            inode=source.stat().st_ino;expected=source.read_bytes()
            original_open=Path.open
            def no_source_read(path,*args,**kwargs):
                if path==source:raise AssertionError('Redundant source read')
                return original_open(path,*args,**kwargs)
            with patch.object(Path,'open',no_source_read),patch.object(disc.shutil,'disk_usage',return_value=type('Space',(),{'free':0})()):
                out=disc.publish_file(source,dest,'Film','.mp4')
            self.assertFalse(source.exists())
            self.assertEqual(out.stat().st_ino,inode)
            self.assertEqual(out.read_bytes(),expected)
    def test_group_fast_links_remain_recoverable_until_whole_export_commits(self):
        with tempfile.TemporaryDirectory() as td:
            source,dest=self.create(Path(td));self.require_hardlink(source,dest)
            second=source.parent/'second.mp4';second.write_bytes(b'uncopied footage')
            outputs=[(source,Path('Title 01.mp4'),True),(second,Path('Title 02.mp4'),True)]
            first_target=dest/'Disc'/'Title 01.mp4';second_target=dest/'Disc'/'Title 02.mp4'
            def check():
                if second_target.exists():
                    self.assertTrue(os.path.samefile(first_target,source))
                    self.assertTrue(os.path.samefile(second_target,second))
                    raise disc.Cancelled()
            with self.assertRaises(disc.Cancelled):
                disc.publish_disc_outputs(outputs,dest,'Disc',check)
            self.assertEqual(list(dest.iterdir()),[])
            self.assertTrue(source.exists());self.assertTrue(second.exists())
            inodes=[source.stat().st_ino,second.stat().st_ino]
            result=disc.publish_disc_outputs(outputs,dest,'Disc')
            self.assertEqual([p.stat().st_ino for p in sorted(result.iterdir())],inodes)
            self.assertFalse(source.exists());self.assertFalse(second.exists())
    def test_unsupported_link_falls_back_to_copy_without_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            source,dest=self.create(Path(td));expected=source.read_bytes()
            old=dest/'Film.mp4';old.write_bytes(b'previous customer')
            progress=[]
            with patch.object(disc.os,'link',side_effect=OSError(errno.EOPNOTSUPP,'links unsupported')):
                out=disc.publish_file(source,dest,'Film','.mp4',progress=progress.append)
            self.assertEqual(out.name,'Film (2).mp4')
            self.assertEqual(out.read_bytes(),expected)
            self.assertEqual(old.read_bytes(),b'previous customer')
            self.assertEqual(progress[-1],len(expected))
            self.assertFalse(source.exists())
    def test_cross_volume_avoids_link_and_reports_progress(self):
        with tempfile.TemporaryDirectory() as td:
            source,dest=self.create(Path(td));expected=source.read_bytes();progress=[]
            with patch.object(disc,'same_filesystem',return_value=False),patch.object(disc.os,'link') as link:
                out=disc.publish_disc_outputs([(source,Path('Title 01.mp4'),True)],dest,'Film',report=progress.append)
            link.assert_not_called()
            self.assertEqual(progress[-1],1.0)
            self.assertEqual(out.read_bytes(),expected)
    def test_copy_low_space_refuses_without_changing_source_or_dest(self):
        with tempfile.TemporaryDirectory() as td:
            source,dest=self.create(Path(td))
            with patch.object(disc,'same_filesystem',return_value=False),patch.object(disc.shutil,'disk_usage',return_value=type('Space',(),{'free':0})()):
                with self.assertRaisesRegex(disc.InsufficientDvdStorage,'Not enough space'):
                    disc.publish_file(source,dest,'Film','.mp4')
            self.assertTrue(source.exists());self.assertEqual(list(dest.iterdir()),[])
    def test_mid_group_cross_volume_copy_cancel_keeps_all_verified_files(self):
        with tempfile.TemporaryDirectory() as td:
            source,dest=self.create(Path(td));second=source.parent/'other.mp4';second.write_bytes(b'second')
            files=[(source,Path('one.mp4'),True),(second,Path('two.mp4'),True)]
            def check():
                if (dest/'Disc'/'two.mp4').exists():raise disc.Cancelled()
            with patch.object(disc,'same_filesystem',return_value=False):
                with self.assertRaises(disc.Cancelled):
                    disc.publish_disc_outputs(files,dest,'Disc',check)
            self.assertTrue(source.exists());self.assertTrue(second.exists())
            self.assertEqual(list(dest.iterdir()),[])
