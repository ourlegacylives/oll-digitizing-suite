import tempfile
import unittest
from pathlib import Path
import disc_ripper as disc

class DataDiscFilterTests(unittest.TestCase):
    def make_files(self,root,names):
        for name in names:
            p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'customer data')
    def test_mixed_media_documents_and_web_clutter(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            keep=['home.mp4','audio.WAV','images/Family.JPG','notes.docx',
                  'letter.pdf','album_files/family.png','album_files/portrait.jpg',
                  'images/icon.jpg','slides.pptx','photo.CR3','account.csv']
            skip=['setup.exe','viewer.DLL','project.PSD','album.html','album_files/icon_1.png',
                  'album_files/arrow.gif','album_files/style.css','album_files/script.js',
                  'Thumbs.db','desktop.ini','__MACOSX/Family.jpg','images/._Family.JPG',
                  'System Volume Information/a.jpg']+[f'pages/page{i}.html' for i in range(300)]
            self.make_files(root,keep+skip)
            items=disc.scan(root)
            selected,omitted=disc.select_disc_items(root,items)
            self.assertEqual({p.relative_to(root).as_posix() for _,p in selected},set(keep))
            self.assertEqual({p.relative_to(root).as_posix() for _,p in omitted},set(skip))
            self.assertEqual(len(list(root.rglob('*.html'))),301)
            all_items,omitted=disc.select_disc_items(root,items,True)
            self.assertEqual(all_items,items)
            self.assertFalse(omitted)
    def test_only_clutter_is_not_a_successful_export(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.make_files(root,['index.htm','viewer.dll','work.psd'])
            selected,omitted=disc.select_disc_items(root,disc.scan(root))
            self.assertEqual(selected,[])
            self.assertEqual(len(omitted),3)
    def test_single_useful_file_with_hundreds_of_web_files_is_not_grouped(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);root=base/'disc';root.mkdir();dest=base/'output';dest.mkdir();stage=base/'stage';stage.mkdir()
            self.make_files(root,['images/family.jpg']+[f'pages/{i}.html' for i in range(200)])
            selected,omitted=disc.select_disc_items(root,disc.scan(root))
            self.assertEqual(len(omitted),200)
            outputs=[]
            for kind,p in selected:
                copy=stage/p.name;copy.write_bytes(p.read_bytes());outputs.append((copy,p.relative_to(root),False))
            file=disc.publish_disc_outputs(outputs,dest,'Family disc')
            self.assertEqual(file,dest/'family.jpg')
            self.assertEqual(list(dest.iterdir()),[file])
            self.assertTrue((root/'images/family.jpg').exists())
    def test_dvd_and_audio_cd_are_not_filtered(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            self.make_files(root,['VIDEO_TS/VTS_01_0.IFO','VIDEO_TS/VTS_01_1.VOB','index.html'])
            dvd=disc.scan(root)
            self.assertEqual(dvd,[('DVD title set',root/'VIDEO_TS/VTS_01_0.IFO')])
            self.assertEqual(disc.select_disc_items(root,dvd),(dvd,[]))
            audio=[('Audio CD track',root/'Track01.cda'),('Audio CD track',root/'Track02.cda')]
            self.assertEqual(disc.select_disc_items(root,audio),(audio,[]))
