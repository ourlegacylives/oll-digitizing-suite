import base64
import native_cd
import wave
import math
import plistlib
import os, sys, shutil, subprocess, threading, queue, tempfile, traceback, ctypes, re, json, time, errno
from pathlib import Path
from dataclasses import dataclass, field
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
BG='#101521'; PANEL='#1b2434'; FIELD='#2b384d'; NAVY='#1c2754'; GOLD='#f9b43b'; WHITE='#f5f7fc'; MUTED='#aebbd0'
ROOT=Path(__file__).resolve().parent
VIDEO={'.mp4','.mov','.avi','.mpeg','.mpg','.m4v','.wmv','.mts','.m2ts','.mkv','.dat','.vob','.3gp','.asf','.webm','.mod','.ts'}
PHOTO={'.jpg','.jpeg','.jpe','.png','.tif','.tiff','.bmp','.gif','.heic','.heif','.webp','.pcd','.raw','.cr2','.cr3','.nef','.dng','.arw','.orf','.rw2','.raf','.avif','.jp2','.j2k'}
AUDIO={'.wav','.mp3','.flac','.m4a','.wma','.ogg','.aac','.aiff','.aif','.mp2','.opus','.m4b','.au','.aifc','.mid','.midi','.ape','.amr','.ac3','.caf'}
DOCUMENT={'.pdf','.txt','.rtf','.doc','.docx','.xls','.xlsx','.ppt','.pptx','.odt','.ods','.odp','.csv','.wpd','.pages','.numbers','.key','.epub','.eml','.msg'}
SYSTEM_DIRS={'__macosx','system volume information','$recycle.bin','recycler','.trashes','.spotlight-v100','.fseventsd'}
SYSTEM_FILES={'thumbs.db','desktop.ini','.ds_store','autorun.inf','readme.htm','readme.html'}
WEB_UI_IMAGE=re.compile(r'(?i)(?:button|btn|icon|nav|sprite|spacer|pixel|arrow|bullet|separator|divider|loading|spinner|favicon|blank)(?:[_ -].*|\d+)?')

class Cancelled(Exception): pass
class InsufficientDvdStorage(RuntimeError): pass
class DvdStalled(RuntimeError): pass

DVD_STORAGE_BUFFER=1024**3
DVD_CRITICAL_FREE=128*1024**2
DVD_STALL_SECONDS=300
DVD_WAIT_NOTICE_SECONDS=60
DVD_SCAN_TIMEOUT_SECONDS=600
DVD_VERIFY_TIMEOUT_SECONDS=180

def storage_gb(value):
    return f'{max(0,value)/1024**3:.1f} GB'

def is_storage_error(exc):
    return getattr(exc,'errno',None) in (errno.ENOSPC,getattr(errno,'EDQUOT',-1)) or getattr(exc,'winerror',None) in (39,112)

def dvd_space_required(source_bytes,reserved_bytes=0,largest_pending_bytes=0,reserve_output=False):
    # Raw copy plus approximate final outputs for pending jobs, and one
    # extra staged output (the single active encoder/publication worker).
    # Keep a separate free-space cushion; actual encoded size can vary.
    return (source_bytes+DVD_STORAGE_BUFFER+reserved_bytes
            +(source_bytes+max(source_bytes,largest_pending_bytes) if reserve_output else 0))

def storage_warning(free,needed,where='Temporary storage'):
    return (f'{where}: {storage_gb(free)} available; approximately {storage_gb(needed)} needed.\n'
            f'Free about {max(0.1,math.ceil(max(0,needed-free)/1024**3*10)/10):.1f} GB more space, or let the existing DVD conversions finish.\n'
            'The DVD has not been queued. You can try again using the same name and destination.')


def safe_export_name(stem):
    stem=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',str(stem)).strip(' .') or 'Video'
    if re.fullmatch(r'(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])',stem.split('.')[0]):stem='_'+stem
    return stem

def same_filesystem(source,dest):
    """Use a same-volume fast path only when both existing paths agree."""
    try:return source.stat().st_dev==dest.stat().st_dev and not source.is_symlink()
    except OSError:return False

def try_fast_link(source,target):
    # A same-volume hard link creates the complete destination atomically,
    # without consuming extra media storage or replacing an existing name.
    # Keeping the original link until the entire export succeeds makes
    # rollback safe, including when exporting several titles.
    if not same_filesystem(source,target.parent):return False
    try:os.link(source,target)
    except FileExistsError:raise
    except (OSError,NotImplementedError):
        # FAT/exFAT, some network shares, permissions and other filesystems
        # may not support links. Fall back to the normal exclusive copy.
        return False
    return True

def check_copy_space(dest,needed):
    if needed<=0:return
    free=shutil.disk_usage(dest).free
    if free<needed:
        raise InsufficientDvdStorage(f'Not enough space in the output folder. {storage_gb(free)} available; {storage_gb(needed)} needed. Verified files are retained in the recovery folder.')

def publish_file(source,dest,stem,suffix,remove_source=True,check=lambda:None,progress=None):
    # Reserve a unique destination without overwriting an existing customer file.
    source=Path(source);dest=Path(dest)
    stem=safe_export_name(stem)
    size=source.stat().st_size
    n=1
    while True:
        check()
        target=dest/(stem+('' if n==1 else f' ({n})')+suffix)
        created=False
        try:
            if try_fast_link(source,target):
                created=True
                if progress:progress(size)
            else:
                # Check space only for real copies. A same-volume link needs
                # no additional file-sized allocation, even on a nearly full disk.
                if os.path.lexists(target):n+=1;continue
                check_copy_space(dest,size)
                with target.open('xb') as dst:
                    created=True
                    with source.open('rb') as src:
                        copied=0
                        while True:
                            check();chunk=src.read(8*1024*1024)
                            if not chunk:break
                            dst.write(chunk);copied+=len(chunk)
                            if progress:progress(copied)
            check()
            if target.stat().st_size!=size or source.stat().st_size!=size:
                raise IOError('Transferred file size does not match.')
            if remove_source:
                try:source.unlink()
                except FileNotFoundError:pass
            return target
        except FileExistsError:
            if not created:
                n+=1;continue
            # A collision after ownership was acquired is an unexpected
            # error, not permission to touch another existing customer file.
            try:target.unlink()
            except OSError:pass
            raise
        except BaseException:
            if created:
                try:target.unlink()
                except OSError:pass
            raise

def reserve_album_folder(dest,name):
    stem=safe_export_name(name); n=1
    while True:
        folder=dest/(stem+('' if n==1 else f' ({n})'))
        try:folder.mkdir();return folder
        except FileExistsError:n+=1

def publish_audio_outputs(outputs,stage,dest,name,mode,check=lambda:None):
    # Give every verified file its requested name locally before attempting NAS
    # writes. Keep the verified local set until all transfers have succeeded.
    if not outputs:raise RuntimeError('No complete audio files to export.')
    ready=stage/'Verified';ready.mkdir(exist_ok=True)
    files=[]
    for source,stem in outputs:
        check();files.append(source if source.parent==ready else publish_file(source,ready,stem,'.mp3',check=check))
    # Group only when there is more than one exported file.
    grouped=len(files)>1
    folder=reserve_album_folder(dest,name) if grouped else dest
    written=[]
    try:
        for source in files:
            check()
            written.append(publish_file(source,folder,source.stem,'.mp3',remove_source=False,check=check))
        check()
    except BaseException:
        # Roll back only files created by this attempt; existing customer files
        # are never overwritten. Verified originals remain in the local folder.
        for target in written:
            try:target.unlink()
            except OSError:pass
        if grouped:
            try:folder.rmdir()
            except OSError:pass
        raise
    for source in files:
        try:source.unlink()
        except OSError:pass
    try:ready.rmdir()
    except OSError:pass
    return folder if grouped else written[0]

def publish_disc_outputs(outputs,dest,name,check=lambda:None,report=None):
    """Publish only explicitly verified outputs; preserve data-disc paths.

    Each output is (staged path, relative output path, is_video). A group is
    reserved atomically and completed files are retained locally until every
    destination transfer succeeds.
    """
    if not outputs:raise RuntimeError('No complete files to export.')
    grouped=len(outputs)>1
    total=sum(source.stat().st_size for source,_,_ in outputs) if report else 0
    folder=reserve_album_folder(dest,name) if grouped else dest
    written=[];created_dirs=[]
    transferred=0
    try:
        for source,relative,is_video in outputs:
            check()
            relative=Path(relative)
            if relative.is_absolute() or not relative.name or '..' in relative.parts:
                raise ValueError('Unsafe disc file path.')
            parent=folder
            # Preserve the data-disc directory tree only for multi-file exports.
            for part in (relative.parts[:-1] if grouped else ()):
                parent=parent/safe_export_name(part)
                if not parent.exists():
                    parent.mkdir();created_dirs.append(parent)
            # A lone video retains the user's entered filename; multiple
            # titles/videos keep their individual names in the disc folder.
            stem=name if len(outputs)==1 and is_video else relative.stem
            size=source.stat().st_size if report else 0
            written.append(publish_file(source,parent,stem,relative.suffix,remove_source=False,check=check,
                progress=(lambda copied:report(min(1,(transferred+copied)/max(1,total)))) if report else None))
            transferred+=size
        check()
    except BaseException:
        for target in reversed(written):
            try:target.unlink()
            except OSError:pass
        for directory in reversed(created_dirs):
            try:directory.rmdir()
            except OSError:pass
        if grouped:
            try:folder.rmdir()
            except OSError:pass
        raise
    for source,_,_ in outputs:
        try:source.unlink()
        except OSError:pass
    return folder if grouped else written[0]

def stage_dvd_source(root,stage,check=lambda:None,report=lambda fraction:None,reserve_bytes=0,reserve_output=False,largest_pending_bytes=0):
    """Copy DVD-Video files once, sequentially, before any decoder opens them.
    Never use a partly copied file as a DVD source; retain it for recovery.
    """
    check()
    source=next((p for p in root.iterdir() if p.is_dir() and p.name.upper()=='VIDEO_TS'),root)
    entries=[]
    for p in sorted(source.iterdir(),key=lambda p:p.name.upper()):
        check()
        if re.fullmatch(r'(?:VIDEO_TS|VTS_\d{2}_\d{1,2})\.(?:IFO|BUP|VOB)',p.name,re.I) and p.is_file() and not p.is_symlink():
            entries.append((p,p.stat().st_size))
    if not entries or not any(p.suffix.lower()=='.vob' for p,_ in entries):
        raise RuntimeError('No DVD video files were found to copy.')
    total=sum(size for _,size in entries)
    if total<=0:raise RuntimeError('The DVD video files are empty.')
    free=shutil.disk_usage(stage).free
    needed=dvd_space_required(total,reserve_bytes,largest_pending_bytes,reserve_output)
    if free<needed:
        raise InsufficientDvdStorage('Not enough temporary disk space.\n\n'+storage_warning(free,needed))
    local=stage/'DVD source'/'VIDEO_TS'
    local.mkdir(parents=True)
    copied=0;last_report=0
    report(0)
    for path,expected in entries:
        check()
        target=local/path.name.upper()
        partial=local/(target.name+'.partial')
        size=0
        try:
            with path.open('rb') as src,partial.open('xb') as dst:
                while True:
                    check()
                    block=src.read(1024*1024)
                    if not block:break
                    dst.write(block);size+=len(block);copied+=len(block)
                    now=time.monotonic()
                    if now-last_report>=.25:
                        if shutil.disk_usage(stage).free<DVD_CRITICAL_FREE:
                            raise InsufficientDvdStorage('Temporary storage is nearly full. The DVD copy was stopped safely; partial files are retained. Free space or let existing jobs finish before trying again.')
                        report(min(1,copied/total));last_report=now
            if size!=expected:raise IOError(f'Copied {size} bytes; expected {expected}.')
            partial.rename(target)
        except Cancelled:raise
        except OSError as e:
            if is_storage_error(e):raise InsufficientDvdStorage('Temporary storage filled up while reading this DVD. No incomplete DVD has been queued. Free space or let existing jobs finish, then try again. Partial files are retained in the recovery folder.') from e
            raise RuntimeError(f'Could not copy DVD file {path.name}. The disc or drive may be unreadable, or temporary storage may be unavailable. No incomplete DVD will be encoded. Try cleaning the disc, another drive, or checking free space.\nDetails: {e}') from e
    check();report(1)
    return local

def positive_seconds(value):
    try:
        result=float(value)
        return result if math.isfinite(result) and result>0 else None
    except (TypeError,ValueError):return None

def hb_duration(value):
    if not isinstance(value,dict):return None
    ticks=positive_seconds(value.get('Ticks'))
    if ticks:return ticks/90000
    try:return positive_seconds(float(value.get('Hours',0))*3600+float(value.get('Minutes',0))*60+float(value.get('Seconds',0)))
    except (ValueError,TypeError):return None

def title_chapters(title):
    durations=[hb_duration(ch.get('Duration')) for ch in title.get('ChapterList',[]) if isinstance(ch,dict)]
    return durations if durations and all(durations) and len(durations)==len(title.get('ChapterList',[])) else []

def close_duration(actual,expected):
    return abs(actual-expected)<=min(30,max(1.0,min(3.0,expected*.10),expected*.03))

def stream_duration(stream):
    seconds=positive_seconds(stream.get('duration'))
    if seconds:return seconds
    try:
        a,b=str(stream['time_base']).split('/')
        return positive_seconds(float(stream['duration_ts'])*float(a)/float(b))
    except (KeyError,TypeError,ValueError,ZeroDivisionError):return None

def dvd_duration_check(info,title):
    """Reject genuinely shortened output; reconcile inconsistent DVD metadata
    only when independent chapter boundaries corroborate the complete video."""
    video=next((v for v in info.get('streams',[]) if v.get('codec_type')=='video' and v.get('codec_name')=='h264'),{})
    actual=stream_duration(video) or positive_seconds(info.get('format',{}).get('duration'))
    expected=hb_duration(title.get('Duration'))
    chapters=title_chapters(title)
    if not expected and chapters:expected=sum(chapters)
    if not actual or not expected:raise RuntimeError('DVD duration could not be verified.')
    if close_duration(actual,expected):return actual
    if len(chapters)>1 and close_duration(actual,sum(chapters)):
        # Only accept a modest title-vs-chapter metadata discrepancy, and
        # require real chapter markers matching every source chapter.
        observed=info.get('chapters',[])
        try:
            starts=[float(c['start_time']) for c in observed]
            ends=[float(c['end_time']) for c in observed]
            measured=[end-start for start,end in zip(starts,ends)]
            valid=(len(measured)==len(chapters) and abs(starts[0])<=1.0
                and all(abs(starts[i]-ends[i-1])<=1.0 for i in range(1,len(starts)))
                and close_duration(ends[-1],actual)
                and all(a>0 and close_duration(a,b) for a,b in zip(measured,chapters)))
        except (ValueError,TypeError,KeyError,IndexError):valid=False
        if valid and abs(expected-sum(chapters))<=min(60,max(5,expected*.08)):
            return actual
    raise RuntimeError(f'DVD title duration mismatch: expected {clock(expected)}, exported {clock(actual)}. The video may be incomplete and needs review.')

def same_dvd_title(original,alternative):
    if original.get('Index')!=alternative.get('Index'):return False
    a,b=hb_duration(original.get('Duration')),hb_duration(alternative.get('Duration'))
    if not a or not b or not close_duration(a,b):return False
    oc,ac=title_chapters(original),title_chapters(alternative)
    if oc and ac and (len(oc)!=len(ac) or not all(close_duration(x,y) for x,y in zip(oc,ac))):return False
    return True


def drives():
    if os.name=='nt':
        return [f'{c}:\\' for c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ' if ctypes.windll.kernel32.GetDriveTypeW(f'{c}:\\')==5]
    if sys.platform=='darwin':
        try:
            info=plistlib.loads(subprocess.check_output(['diskutil','list','-plist'],timeout=5))
            result=[]
            for disk in info.get('AllDisks',[]):
                try:
                    d=plistlib.loads(subprocess.check_output(['diskutil','info','-plist',disk],timeout=3))
                    mount=d.get('MountPoint'); media=str(d.get('OpticalMediaType',''))
                    if mount and (d.get('OpticalDeviceType') or media or d.get('FilesystemType')=='cddafs'):result.append(mount)
                except Exception:continue
            return sorted(set(result))
        except Exception:return []
    return [str(p) for base in ['/media','/run/media','/Volumes'] if Path(base).exists() for p in Path(base).glob('*') if p.is_dir()]

def executable(name):
    suffix='.exe' if os.name=='nt' else ''
    for p in [ROOT/'bin'/(name+suffix),ROOT/(name+suffix),Path('C:/ffmpeg/bin')/(name+suffix)]:
        if p.is_file(): return str(p)
    return shutil.which(name) or (shutil.which(name.lower()) if sys.platform=='darwin' else None)

def scan(root):
    if os.name=='nt' and len(str(root))<=3:
        try:
            audio_tracks=native_cd.tracks(root)
        except OSError as exc:
            if any(p.suffix.lower()=='.cda' for p in root.iterdir()):raise exc
            audio_tracks=None
        if audio_tracks:
            try:
                visible={int(re.search(r'\d+',p.stem).group()) for p in root.iterdir() if p.suffix.lower()=='.cda' and re.search(r'\d+',p.stem)}
            except OSError: visible=set()
            if visible-set(audio_tracks):
                raise OSError('The drive reports fewer audio tracks than Windows Explorer. Reinsert the disc and retry.')
            return [('Audio CD track',root/f'Track{n:02}.cda') for n in sorted(audio_tracks)]
    if not root.is_dir(): raise ValueError('The disc cannot be read. Insert a disc, wait a few seconds, and scan again.')
    # Check the DVD directory first; avoid traversing unrelated damaged files.
    entries=list(root.iterdir())
    folder=next((p for p in entries if p.name.upper()=='VIDEO_TS'),None)
    if folder is not None:
        dvd=sorted(p for p in folder.iterdir() if re.fullmatch(r'VTS_\d\d_0\.IFO',p.name,re.I))
        if dvd:return [('DVD title set',p) for p in dvd]
        if any(p.suffix.lower() in ('.ifo','.vob') for p in folder.iterdir()):return [('DVD title set',folder)]
    if sys.platform=='darwin':
        tracks=sorted(p for p in entries if p.is_file() and p.suffix.lower() in ('.aiff','.aif') and re.match(r'^\d+',p.name))
        if tracks:return [('Mac audio CD track',p) for p in tracks]
    files=sorted(p for p in root.rglob('*') if p.is_file() and not p.is_symlink())
    dvd=[p for p in files if p.parent.name.upper()=='VIDEO_TS' and re.fullmatch(r'VTS_\d\d_0\.IFO',p.name,re.I)]
    if dvd: return [('DVD title set',p) for p in dvd]
    items=[]
    for p in files:
        ext=p.suffix.lower()
        if ext=='.cda': kind='Audio CD track'
        elif ext in VIDEO: kind='Video' if ext!='.dat' or p.parent.name.upper() in ('MPEGAV','MPEG2') else 'Other file'
        elif ext in PHOTO: kind='Photo'
        elif ext in AUDIO: kind='Audio file'
        elif ext in DOCUMENT: kind='Document'
        else: kind='Other file'
        items.append((kind,p))
    if not items: raise ValueError('No readable files were found. Audio CDs require a drive that exposes CDA tracks in Windows Explorer.')
    return items

def select_disc_items(root,items,include_all=False):
    """Keep likely customer files; skip ancillary data by default, never delete it.

    Preserve recognized media even inside website/album directories. Only skip
    known system paths or obvious UI graphics in an actual HTML companion bundle.
    The Setup override restores every scanned file, regardless of extension.
    """
    if include_all or any(kind in ('DVD title set','Audio CD track','Mac audio CD track') for kind,_ in items):
        return list(items),[]
    html_companions=set()
    for _,path in items:
        if path.suffix.casefold() in ('.html','.htm','.xhtml'):
            for ending in ('_files','-files','.files','_fichiers'):
                html_companions.add((path.parent/path.stem).as_posix().casefold()+ending)
    kept=[];skipped=[]
    for kind,path in items:
        rel=path.relative_to(root)
        system=any(part.casefold() in SYSTEM_DIRS for part in rel.parts[:-1]) or path.name.casefold() in SYSTEM_FILES or path.name.startswith('._')
        web_icon=(kind=='Photo' and WEB_UI_IMAGE.fullmatch(path.stem) and
                  any(parent.as_posix().casefold() in html_companions for parent in path.parents))
        if kind=='Other file' or system or web_icon:
            skipped.append((kind,path))
        else:
            kept.append((kind,path))
    return kept,skipped

def clock(seconds):
    if seconds is None or seconds < 0: return '—'
    seconds=int(seconds); return f'{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}'

def hb_progress(line):
    m=re.search(r'Encoding:.*?([0-9]+(?:\.[0-9]+)?)\s*%',line)
    if not m:return None
    fps=re.search(r'([0-9.]+)\s*fps',line,re.I)
    eta=re.search(r'ETA\s+(\d+)h(\d+)m(\d+)s',line,re.I)
    return min(100,float(m[1])), float(fps[1]) if fps else None, sum(int(x)*y for x,y in zip(eta.groups(),(3600,60,1))) if eta else None

def preview_candidates(kind, p):
    if kind != 'DVD title set':
        return [p]
    folder = p if p.is_dir() else p.parent
    files = sorted(x for x in folder.iterdir() if re.fullmatch(r'VTS_\d{2}_[1-9]\d*\.VOB', x.name, re.I))
    prefix = '' if p.is_dir() else p.name[:6].upper()
    return sorted(files, key=lambda x: (not x.name.upper().startswith(prefix), x.name.upper()))

def decode_preview(ff, kind, p, width, height):
    errors=[]
    for candidate in preview_candidates(kind,p)[:3]:
        for seek in ([None] if kind=='Photo' else ['5',None]):
            args=[ff,'-nostdin','-v','error']
            if seek: args+=['-ss',seek]
            args+=['-i',str(candidate),'-map','0:v:0','-frames:v','1','-vf',f'scale=iw*sar:ih,setsar=1,scale={width}:{height}:force_original_aspect_ratio=decrease','-f','image2pipe','-vcodec','png','-threads','1','pipe:1']
            try:
                r=subprocess.run(args,capture_output=True,timeout=8,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if r.returncode==0 and r.stdout.startswith(b'\x89PNG\r\n\x1a\n'):
                    return base64.b64encode(r.stdout).decode('ascii')
                errors.append(r.stderr.decode(errors='replace')[-500:] or 'No frame decoded.')
            except (OSError,subprocess.TimeoutExpired) as e: errors.append(str(e))
    raise RuntimeError('\n'.join(errors[-3:]) or 'No DVD video segments found.')

def live_frame(ff, source, seconds, dvd_title=None):
    # A separate, bounded read-only sample. DVD jobs pass the local staging copy.
    args=[ff,'-nostdin','-v','error','-threads','1']
    if dvd_title is not None:
        args+=['-f','dvdvideo','-title',str(dvd_title)]
    args+=['-ss',str(max(0,seconds)),'-i',str(source),'-map','0:v:0','-frames:v','1','-vf','scale=iw*sar:ih,setsar=1,scale=480:270:force_original_aspect_ratio=decrease','-c:v','png','-threads','1','-f','image2pipe','pipe:1']
    r=subprocess.run(args,capture_output=True,timeout=4,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if r.returncode or not r.stdout.startswith(b'\x89PNG\r\n\x1a\n'):
        raise RuntimeError('Live frame unavailable')
    return base64.b64encode(r.stdout).decode('ascii')


from embedded import Embedded
class App(Embedded):
    def __init__(self, master):
        super().__init__(master); self.title('OLL Disc Digitizing • 1.14'); self.geometry(f'{min(1180,self.winfo_screenwidth()-60)}x{min(760,self.winfo_screenheight()-100)}'); self.minsize(720,480); self.configure(bg=BG)
        self.events=queue.Queue(); self.stop=threading.Event(); self.busy=False; self.items=[]; self.all_items=[]; self.skipped_items=[]; self.scanned=None; self.proc=None; self.started=None; self.last_update=None; self.eta=None; self.fps=None; self.percent=0
        self.file_encoder=None; self.preferred_encoder=None; self.hb_capabilities={}; self.preview_token=0; self.preview_proc=None; self.preview_image=None; self.live_target=None; self.live_worker=False; self.live_read_lock=threading.Lock(); self.dvd_queue=DvdQueue(self.events,self.live_read_lock); self.queue_rows={};self.queue_preview_source=None;self.queue_preview_id=None; self.live_last=0; self.live_generation=0; self.live_failures=0; self.source=tk.StringVar(); self.dest=tk.StringVar(value=str(Path.home()/'Videos')); self.name=tk.StringVar(value=''); self.audio=tk.StringVar(value='MP3'); self.other=tk.BooleanVar(value=False)
        self.report_callback_exception=self.callback_error
        s=ttk.Style(self); s.theme_use('clam')
        s.configure('TButton',background=FIELD,foreground=WHITE,padding=12,font=('Segoe UI',13)); s.map('TButton',background=[('active','#414d63')]); s.configure('Gold.TButton',background=GOLD,foreground=BG,font=('Segoe UI',15,'bold'),padding=14); s.map('Gold.TButton',background=[('disabled','#766343'),('active','#ffd078')]); s.configure('TCombobox',padding=8); s.configure('Treeview',background=PANEL,fieldbackground=PANEL,foreground=WHITE,rowheight=30); s.configure('Treeview.Heading',background=FIELD,foreground=WHITE); s.map('Treeview',background=[('selected',NAVY)]); s.configure('Horizontal.TProgressbar',background=GOLD,troughcolor=FIELD,borderwidth=0)
        header=tk.Frame(self,bg=NAVY,padx=24,pady=12); header.pack(fill='x'); self.logo=tk.PhotoImage(file=str(ROOT/'logo.png')).subsample(2); self.iconphoto(True,self.logo); tk.Label(header,image=self.logo,bg=NAVY).pack(side='left'); title=tk.Frame(header,bg=NAVY); title.pack(side='left',padx=15); self.label(title,'OUR LEGACY LIVES',11,GOLD,NAVY).pack(anchor='w'); self.label(title,'Disc Digitizing',26,WHITE,NAVY).pack(anchor='w')
        body=tk.Frame(self,bg=BG,padx=24,pady=16); body.pack(fill='both',expand=True)
        top=tk.Frame(body,bg=PANEL,padx=16,pady=12); top.pack(fill='x'); top.columnconfigure(1,weight=1)
        self.label(top,'File name',12,WHITE).grid(row=0,column=0,sticky='w',pady=(0,8))
        self.name_entry=ttk.Entry(top,textvariable=self.name,font=('Segoe UI',12)); self.name_entry.grid(row=0,column=1,sticky='ew',padx=12,pady=(0,8))
        self.destbtn=ttk.Button(top,text='Choose folder',command=self.choose_dest); self.destbtn.grid(row=1,column=0,sticky='w'); self.dest_label=tk.Label(top,textvariable=self.dest,bg=PANEL,fg=MUTED,anchor='w',font=('Segoe UI',11)); self.dest_label.grid(row=1,column=1,sticky='ew',padx=12); self.dest_label.bind('<Configure>',lambda e:self.dest_label.configure(wraplength=max(100,e.width)))
        self.summary=self.label(top,'Insert a disc to begin.',12,WHITE); self.summary.grid(row=2,column=0,columnspan=2,sticky='w',pady=(8,0))
        footer=tk.Frame(body,bg=BG); footer.pack(side='bottom',fill='x')
        self.status=self.label(footer,'Ready',16,GOLD,BG); self.status.pack(anchor='w'); self.progress=ttk.Progressbar(footer,maximum=100); self.progress.pack(fill='x',pady=(5,3)); self.metrics=self.label(footer,'',11,MUTED,BG); self.metrics.pack(anchor='w'); self.notice=self.label(footer,'Source disc protected • Read-only',10,'#65cf91',BG); self.notice.pack(anchor='w')
        row=tk.Frame(footer,bg=BG); row.pack(fill='x',pady=(8,0)); self.start=ttk.Button(row,text='Start Ripping',style='Gold.TButton',command=self.start_rip,state='disabled'); self.start.pack(side='left',fill='x',expand=True); self.cancel=ttk.Button(row,text='Cancel',command=self.cancel_job,state='disabled'); self.cancel.pack(side='left',padx=8); ttk.Button(row,text='Open output',command=self.open_output).pack(side='left'); self.settings=ttk.Button(row,text='Setup',command=self.show_setup); self.settings.pack(side='right',padx=(8,0))
        queuebar=tk.Frame(body,bg=PANEL,padx=12,pady=5);queuebar.pack(fill='x',pady=(6,0))
        self.queue_indicator=self.label(queuebar,'DVD queue • No jobs',11,MUTED)
        self.queue_indicator.pack(side='left',fill='x',expand=True)
        ttk.Button(queuebar,text='View queue',command=self.show_dvd_queue).pack(side='right')
        self.queue_window=None
        self.preview_caption=self.label(body,'Disc preview',10,MUTED,BG); self.preview_caption.pack(anchor='w',pady=(6,0)); self.preview=tk.Label(body,bg='black',fg=WHITE,text='Preview will appear here',font=('Segoe UI',15)); self.preview.pack(fill='both',expand=True,pady=12); self.preview.bind('<Double-Button-1>',lambda e:self.preview_selected())
        self.setup_window=tk.Toplevel(self); self.setup_window.withdraw(); self.setup_window.title('Disc setup'); self.setup_window.geometry('650x500'); self.setup_window.configure(bg=PANEL); self.setup_window.transient(self.root); self.setup_window.protocol('WM_DELETE_WINDOW',self.setup_window.withdraw)
        panel=tk.Frame(self.setup_window,bg=PANEL,padx=16,pady=12); panel.pack(fill='both',expand=True); self.label(panel,'Disc drive',13).pack(anchor='w'); self.combo=ttk.Combobox(panel,textvariable=self.source,state='readonly'); self.combo.pack(fill='x'); self.scanbtn=ttk.Button(panel,text='Retry reading disc',command=self.start_scan); self.scanbtn.pack(anchor='w',pady=8)
        self.include_all_btn=tk.Checkbutton(panel,text='Include all data-disc files (advanced)',variable=self.other,command=self.update_disc_selection,bg=PANEL,fg=WHITE,activebackground=PANEL,activeforeground=WHITE,selectcolor=FIELD,font=('Segoe UI',11),anchor='w')
        self.include_all_btn.pack(fill='x',pady=(0,2))
        self.label(panel,'Normally, only media and common documents are saved.',10,MUTED).pack(anchor='w',pady=(0,8))
        self.tree=ttk.Treeview(panel,height=4,columns=('type','file'),show='headings',selectmode='browse'); self.tree.heading('type',text='Type'); self.tree.heading('file',text='File / title'); self.tree.column('type',width=130,stretch=False); self.tree.column('file',width=280); self.tree.pack(fill='both',expand=True); self.previewbtn=ttk.Button(panel,text='Preview selected',command=self.preview_selected); self.previewbtn.pack(anchor='w',pady=8); ttk.Button(panel,text='Close setup',command=self.setup_window.withdraw).pack(anchor='e')
        self.last_output=None; self.auto_key=None; self.auto_pending=False; self.refresh(); self.source.trace_add('write',self.invalidate); self.after(500,self.auto_detect); self.after(100,self.poll); self.protocol('WM_DELETE_WINDOW',self.close)
    def show_setup(self):
        self.setup_window.deiconify(); self.setup_window.lift()
    def label(self,p,t,size=11,color=WHITE,bg=PANEL,bold=False): return tk.Label(p,text=t,font=('Segoe UI',size,'bold' if bold else 'normal'),fg=color,bg=bg,anchor='w')
    def callback_error(self,*exc): messagebox.showerror('Something went wrong',str(exc[1]))
    def update_disc_selection(self):
        if self.scanned is None:return
        self.items,self.skipped_items=select_disc_items(self.scanned,self.all_items,self.other.get())
        self.tree.delete(*self.tree.get_children())
        for kind,p in self.items:self.tree.insert('', 'end',values=(kind,str(p.relative_to(self.scanned))))
        count=len(self.items); skipped=len(self.skipped_items)
        if count:
            self.summary.configure(text=f'{count} items to export'+(f' • {skipped} extra files skipped' if skipped else ' • All files included' if self.other.get() else '')+' • Ready')
        else:
            self.summary.configure(text=f'No media/documents found • {skipped} extra files skipped')
    def invalidate(self,*_):
        self.preview_token+=1; self.preview.configure(image='',text='Preview will appear here',height=3); self.scanned=None; self.items=[]; self.all_items=[]; self.skipped_items=[]; self.start.configure(state='normal' if self.source.get() and not self.busy else 'disabled'); self.tree.delete(*self.tree.get_children()); self.summary.configure(text='Waiting to read disc…')
    def refresh(self):
        if self.busy:return
        d=drives(); self.combo.configure(values=d)
        if d and self.source.get() not in d:self.source.set(d[0])
        elif not d and self.source.get():self.source.set('')
    def auto_detect(self):
        # Probe only on a worker: an empty or damaged optical drive may respond slowly.
        if not self.busy and not self.auto_pending and self.preview_proc is None:
            self.refresh(); source=self.source.get(); self.auto_pending=True
            def probe():
                key=None
                try:
                    if source:
                        root=Path(source)
                        entries=tuple(sorted(p.name for p in root.iterdir()))
                        if entries:
                            serial=None
                            if os.name=='nt':
                                number=ctypes.c_uint32(); ok=ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(source),None,0,ctypes.byref(number),None,None,None,0)
                                if ok:serial=number.value
                            key=(source,serial,entries)
                except OSError:pass
                finally:self.events.put(('detected',(source,key)))
            threading.Thread(target=probe,daemon=True).start()
        self.after(2500,self.auto_detect)
    def browse(self):
        if self.busy:return
        p=filedialog.askdirectory();
        if p:self.source.set(p)
    def choose_dest(self):
        if self.busy:return
        p=filedialog.askdirectory(initialdir=self.dest.get() if Path(self.dest.get()).is_dir() else str(Path.home()));
        if p:self.dest.set(p)
    def set_busy(self,b):
        self.busy=b
        self.live_generation+=1; self.live_target=None; self.live_failures=0; self.live_last=0
        self.preview_caption.configure(text='Disc preview')
        self.name_entry.configure(state='disabled' if b else 'normal')
        self.previewbtn.configure(state='disabled' if b else 'normal'); self.include_all_btn.configure(state='disabled' if b else 'normal')
        if b:self.preview_token+=1
        if not b:self.progress.stop(); self.progress.configure(mode='determinate')
        self.scanbtn.configure(state='disabled' if b else 'normal'); self.cancel.configure(state='normal' if b else 'disabled'); self.combo.configure(state='disabled' if b else 'readonly'); self.destbtn.configure(state='disabled' if b else 'normal'); self.start.configure(state='normal' if not b and self.source.get() else 'disabled')
    def launch(self,fn):
        self.stop.clear(); self.started=time.monotonic(); self.last_update=self.started; self.eta=None; self.fps=None; self.percent=0; self.engine_name=''; self.set_busy(True)
        def run():
            try:fn()
            except Cancelled:self.events.put(('cancelled',None))
            except Exception as e:self.events.put(('error',str(e)))
        threading.Thread(target=run,daemon=True).start()
    def start_scan(self, rip_after=False):
        if self.busy:return
        if self.preview_proc is not None:
            self.status.configure(text='Finishing preview…'); self.after(300,lambda:self.start_scan(rip_after) if not self.busy else None); return
        if not self.source.get().strip():raise ValueError('Choose a disc drive first.')
        root=Path(self.source.get()); self.invalidate(); self.status.configure(text='Reading disc…'); self.progress.configure(mode='indeterminate',value=0); self.progress.start(15)
        def work():
            # Let an already-running detection probe release the optical drive.
            while self.auto_pending:
                if self.stop.wait(.1):raise Cancelled()
            for attempt in range(3):
                self.check()
                try:
                    items=scan(root); break
                except (OSError,ValueError) as e:
                    if attempt==2:
                        raise RuntimeError(f'Could not read {root} after three attempts. Check that the disc is seated and opens in File Explorer, then click Retry reading disc.\n\nDetails: {e}') from e
                    self.events.put(('phase','Waiting for the disc drive…'))
                    if self.stop.wait(2):raise Cancelled()
            self.check(); self.events.put(('scan',(root,items,rip_after)))
        self.launch(work)
    def check(self):
        if self.stop.is_set():raise Cancelled()
    def command(self,args,report=None,log_path=None):
        self.check()
        with tempfile.TemporaryDirectory() as td, (Path(td)/'engine.log').open('wb') as log, (Path(td)/'engine.log').open('rb') as reader:
            p=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)); self.proc=p
            try:
                while p.poll() is None:
                    if self.stop.wait(.2):
                        p.terminate()
                        try:p.wait(timeout=4)
                        except subprocess.TimeoutExpired:p.kill();p.wait()
                        raise Cancelled()
                    if report:
                        data=reader.read(65536)
                        if data:report(data.decode(errors='replace'))
                if report:
                    data=reader.read()
                    if data:report(data.decode(errors='replace'))
                if p.returncode:
                    reader.seek(0,2); reader.seek(max(0,reader.tell()-4000)); raise RuntimeError('Conversion failed.\n'+reader.read().decode(errors='replace'))
            finally:
                self.proc=None
                if log_path is not None:
                    log.flush()
                    shutil.copyfile(Path(td)/'engine.log',log_path)

    def start_rip(self):
        if self.busy:return
        if self.preview_proc is not None:
            self.status.configure(text='Finishing preview…'); self.after(300,self.start_rip); return
        if not self.name.get().strip():
            messagebox.showerror('File name required','Enter a file name at the top of the window.'); self.name_entry.focus_set(); return
        self.start_scan(rip_after=True)
    def audio_options(self,items,name):
        dialog=tk.Toplevel(self); dialog.title('Audio export'); dialog.transient(self.winfo_toplevel()); dialog.geometry('650x520'); dialog.configure(bg=PANEL)
        mode=tk.StringVar(value='separate' if len(items)>1 else 'merge'); result=[]; entries=[]
        self.label(dialog,f'{len(items)} audio tracks / files detected',16).pack(anchor='w',padx=16,pady=12)
        for value,label in [('separate','Separate tracks in a folder (recommended)'),('merge','One combined audio file')]:
            ttk.Radiobutton(dialog,text=label,value=value,variable=mode).pack(anchor='w',padx=16,pady=4)
        footer=tk.Frame(dialog,bg=PANEL); footer.pack(side='bottom',fill='x',padx=16,pady=12)
        area=tk.Frame(dialog,bg=PANEL); area.pack(fill='both',expand=True,padx=16,pady=8)
        canvas=tk.Canvas(area,bg=PANEL,highlightthickness=0); scroll=ttk.Scrollbar(area,orient='vertical',command=canvas.yview); canvas.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); canvas.pack(side='left',fill='both',expand=True)
        rows=tk.Frame(canvas,bg=PANEL); window=canvas.create_window((0,0),window=rows,anchor='nw'); rows.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all'))); canvas.bind('<Configure>',lambda e:canvas.itemconfigure(window,width=e.width)); rows.columnconfigure(1,weight=1)
        for i,(kind,path) in enumerate(items):
            self.label(rows,f'Track {i+1:02}',12).grid(row=i,column=0,sticky='w',pady=5)
            var=tk.StringVar(value=f'Track {i+1:02}'); entry=ttk.Entry(rows,textvariable=var,font=('Segoe UI',12)); entry.grid(row=i,column=1,sticky='ew',padx=8,pady=5); entries.append((var,entry))
        def toggle(*args):
            for var,entry in entries:entry.configure(state='normal' if mode.get()=='separate' else 'disabled')
        mode.trace_add('write',toggle); toggle()
        def accept():
            names=[re.sub(r'[<>:\x22/\\|?*\x00-\x1f]','_',v.get()).strip(' .') for v,e in entries] if mode.get()=='separate' else [name]
            names=[re.sub(r'(?i)\.mp3$','',n).strip(' .') for n in names]
            if any(not n for n in names) or len(set(n.casefold() for n in names))!=len(names):
                messagebox.showerror('Check names','Enter a different, non-empty name for every track.',parent=dialog); return
            result.append((mode.get(),names)); dialog.destroy()
        ttk.Button(footer,text='Cancel',command=dialog.destroy).pack(side='right'); ttk.Button(footer,text='Start ripping',style='Gold.TButton',command=accept).pack(side='left',fill='x',expand=True,padx=(0,8))
        dialog.grab_set(); self.wait_window(dialog); return result[0] if result else None

    def rip_scanned(self):
        if self.busy or not self.scanned:return
        if self.preview_proc is not None:raise ValueError('Wait for the preview to finish.')
        automatic=True
        root=self.scanned; items,skipped=select_disc_items(root,self.all_items,self.other.get()); dest=Path(self.dest.get()).expanduser().resolve(); name=re.sub(r'[<>:\x22/\\|?*\x00-\x1f]','_',self.name.get()).strip(' .') or 'Video'; audio=self.audio.get(); ff=executable('ffmpeg'); hb=executable('HandBrakeCLI')
        if not items:
            self.status.configure(text='No media or documents to export')
            messagebox.showinfo('Nothing to export','Only extra or unsupported data files were found. Nothing was changed on the disc.\n\nTo copy everything, open Setup and check Include all data-disc files, then try again.')
            return
        cd_tracks=[(k,p) for k,p in items if k in ('Audio CD track','Mac audio CD track')]
        if cd_tracks:items=cd_tracks
        audio_only=bool(cd_tracks)
        if audio_only:
            items.sort(key=lambda item: [int(x) if x.isdigit() else x.casefold() for x in re.split(r'(\d+)',str(item[1]))])
        name=re.sub(r'(?i)\.(mp3|wav|mp4)$','',name).strip(' .') or 'Video'
        if dest==root or root in dest.parents:raise ValueError('Choose a destination outside the disc.')
        if (os.name=='nt' and ctypes.windll.kernel32.GetDriveTypeW(str(dest.anchor))==5) or (sys.platform=='darwin' and (dest==root.resolve() or root.resolve() in dest.parents)):raise ValueError('Optical drives are read-only in this application. Choose a hard drive or network folder.')
        if (audio_only or any(k in ('Video','DVD title set','Audio CD track','Mac audio CD track') for k,p in items)) and not ff:raise ValueError('FFmpeg is missing. Run the installation script or put ffmpeg.exe in the bin folder.')
        if any(k=='DVD title set' for k,p in items) and not hb:raise ValueError('HandBrakeCLI is missing. Run the installation script or put HandBrakeCLI.exe in the bin folder.')
        if any(k=='DVD title set' for k,p in items) and not executable('ffprobe'):raise ValueError('FFprobe is required to verify DVD exports. Run Install tools.')
        mode,names='merge',[name]
        if audio_only and len(items)>1:
            options=self.audio_options(items,name)
            if options is None:return
            mode,names=options
        dest.mkdir(parents=True,exist_ok=True); self.progress.configure(mode='determinate',value=0)
        if any(k=='DVD title set' for k,p in items):
            self.read_dvd_for_queue(root,dest,name,hb)
            return
        def work():
            stage=Path(tempfile.mkdtemp(prefix='OLL-disc-')); failures=[]; total=len(items)
            try:
                if audio_only:
                    expected_frames=0
                    toc=None
                    if any(k=='Audio CD track' for k,p in items):
                        toc=native_cd.tracks(root)
                        listed=[int(re.search(r'\d+',p.stem).group()) for k,p in items if k=='Audio CD track']
                        if listed!=sorted(toc):raise IOError('Audio track list changed or is incomplete. Rescan the disc.')
                    with tempfile.TemporaryDirectory(prefix='oll-audio-') as td:
                        temp=Path(td); joined=temp/'joined.wav'; outputs=[]; unreadable=[]
                        ready=stage/'Verified';ready.mkdir()
                        def encode(source,frames,stem,index):
                            out=temp/f'audio-{index:03}.mp3'
                            self.command([ff,'-nostdin','-n','-i',str(source),'-map_metadata','-1','-c:a','libmp3lame','-b:a','320k',str(out)])
                            verified=temp/'verified.wav'
                            self.command([ff,'-nostdin','-v','error','-xerror','-n','-i',str(out),'-ac','2','-ar','44100','-c:a','pcm_s16le',str(verified)])
                            with wave.open(str(verified),'rb') as reader:
                                if abs(reader.getnframes()-frames)>2205:raise IOError('MP3 duration does not match extracted audio.')
                            verified.unlink(); named=publish_file(out,ready,stem,'.mp3',check=self.check);outputs.append((named,stem))
                        with wave.open(str(joined),'wb') as combined:
                            combined.setparams((2,2,44100,0,'NONE','not compressed'))
                            for i,(kind,p) in enumerate(items):
                                self.check(); self.events.put(('progress',(90*i/total,f'Reading audio {i+1} of {total}')))
                                part=temp/'part.wav'
                                if kind=='Audio CD track':
                                    track=int(re.search(r'\d+',p.stem).group())
                                    try:
                                        native_cd.extract(root,track,part,self.check,
                                            lambda fraction:self.events.put(('progress',(90*(i+fraction)/total,f'Reading track {track:02} ({i+1} of {total})'))),
                                            retry=lambda pos,n,a:self.events.put(('phase',f'Retrying track {track:02} — reading smaller blocks…')),
                                            expected_range=toc[track])
                                    except native_cd.DiscReadError as exc:
                                        part.unlink(missing_ok=True)
                                        # A merged output cannot represent a complete disc
                                        # after even one lost sector. Separate mode can still
                                        # recover the other intact tracks for review.
                                        if mode!='separate':raise
                                        unreadable.append(str(exc));continue
                                else:
                                    self.command([ff,'-nostdin','-y','-i',str(p),'-map','0:a:0','-vn','-ac','2','-ar','44100','-c:a','pcm_s16le',str(part)])
                                with wave.open(str(part),'rb') as reader:
                                    if (reader.getnchannels(),reader.getsampwidth(),reader.getframerate())!=(2,2,44100) or not reader.getnframes():raise IOError('Invalid or empty audio track.')
                                    frames=reader.getnframes()
                                    if kind=='Audio CD track' and frames!=(toc[track][1]-toc[track][0])*588:raise IOError(f'Track {track} is incomplete.')
                                    expected_frames+=frames; copied=0
                                    while True:
                                        self.check(); data=reader.readframes(65536)
                                        if not data:break
                                        if mode=='merge':combined.writeframesraw(data)
                                        copied+=len(data)//4
                                    if copied!=frames:raise IOError(f'Incomplete audio: {p.name}')
                                if mode=='separate':encode(part,frames,names[i],i)
                                part.unlink()
                        if unreadable:
                            raise RuntimeError(f'{len(unreadable)} audio track(s) could not be read. {len(outputs)} complete track(s) recovered. No incomplete album was exported.\n\n'+'\n'.join(unreadable))
                        if mode=='merge':encode(joined,expected_frames,name,0)
                        self.events.put(('progress',(97,'Transferring verified audio')))
                        try:published=publish_audio_outputs(outputs,stage,dest,name,mode,self.check)
                        except OSError as e:raise RuntimeError('Audio is ready, but the destination could not be written. Verified audio remains in the local recovery folder.') from e
                    try:stage.rmdir()
                    except OSError:pass
                    self.events.put(('audio_done',(published,total,expected_frames/44100,mode))); return
                outputs=[]
                ready=stage/'Verified';ready.mkdir()
                workdir=stage/'Attempts';workdir.mkdir()
                for i,(kind,p) in enumerate(items):
                    self.check();self.events.put(('progress',(100*i/total,f'{i+1} of {total} • {p.name}')))
                    try:
                        rel=p.relative_to(root)
                        is_video=kind=='Video'
                        if is_video:
                            temp_out=workdir/f'video-{i:04}.mp4'
                            self.fast_video(ff,p,temp_out,i,total)
                            rel=rel.with_suffix('.mp4')
                        else:
                            temp_out=workdir/f'data-{i:04}.partial'
                            with p.open('rb') as src,temp_out.open('xb') as dst:
                                while True:
                                    self.check();chunk=src.read(1024*1024)
                                    if not chunk:break
                                    dst.write(chunk)
                            if temp_out.stat().st_size!=p.stat().st_size:raise IOError('Copied file size does not match.')
                        parent=ready.joinpath(*[safe_export_name(part) for part in rel.parts[:-1]])
                        parent.mkdir(parents=True,exist_ok=True)
                        completed=publish_file(temp_out,parent,rel.stem,rel.suffix,check=self.check)
                        outputs.append((completed,completed.relative_to(ready),is_video))
                    except Cancelled:raise
                    except Exception as e:failures.append(f'{p.name}: {e}')
                if failures:raise RuntimeError('Some disc items could not be verified. No incomplete disc was exported.\n\n'+'\n\n'.join(failures))
                self.check()
                self.events.put(('progress',(97,'Transferring verified disc files')))
                published=publish_disc_outputs(outputs,dest,name,self.check)
                # Staged copies are no longer needed after a successful transfer.
                with self.live_read_lock:
                    shutil.rmtree(stage,ignore_errors=True)
                self.events.put(('done',(published,len(outputs),len(skipped))))
            except Cancelled:self.events.put(('partial',stage));raise
            except Exception as e:
                self.events.put(('partial',stage))
                if isinstance(e,OSError) and getattr(e,'winerror',None) in (21,23,27,1117):
                    message=f'The disc or drive could not read a section. Clean and reinsert the disc, then try again. If other discs also fail, try another drive.\n\nDetails: {e}'
                else:message=str(e)
                raise RuntimeError(f'{message}\n\nRecovery folder (complete files are in Verified if available):\n{stage}\n\nClick Open output to inspect it. Do not deliver incomplete files.') from e
        self.last_output=None;self.launch(work)
    def read_dvd_for_queue(self,root,dest,name,hb):
        entered=self.name.get()
        def work():
            stage=Path(tempfile.mkdtemp(prefix='OLL-disc-'))
            try:
                reserved,largest=self.dvd_queue.storage_reservation()
                source=stage_dvd_source(root,stage,self.check,
                    lambda fraction:self.events.put(('progress',(100*fraction,'Reading DVD • do not eject yet'))),
                    reserve_bytes=reserved,reserve_output=True,largest_pending_bytes=largest)
                self.check()
                job=DvdJob(stage,source,dest,name,hb,sum(p.stat().st_size for p in source.iterdir() if p.is_file()))
                self.dvd_queue.submit(job)
                self.events.put(('dvd_copied',entered))
            except InsufficientDvdStorage as e:
                detail=str(e)
                try:stage.rmdir()
                except OSError:
                    self.events.put(('partial',stage));detail+=f'\n\nRecovery folder: {stage}'
                self.events.put(('storage_warning',detail))
            except Cancelled:self.events.put(('partial',stage));raise
            except Exception as e:
                self.events.put(('partial',stage))
                raise RuntimeError(f'{e}\n\nRecovery folder:\n{stage}') from e
        self.launch(work)

    def fast_video(self,ff,source,out,index,total):
        # Benchmark actual encoder initialization on synthetic frames, never on the disc.
        configs={
            'h264_qsv':['-c:v','h264_qsv','-preset','veryfast','-global_quality','20'],
            'h264_nvenc':['-c:v','h264_nvenc','-preset','p4','-cq','20','-b:v','0'],
            'h264_amf':['-c:v','h264_amf','-quality','speed','-rc','cqp','-qp_i','20','-qp_p','20'],
            'libx264':['-c:v','libx264','-preset','veryfast','-crf','18']}
        if self.file_encoder is None:
            self.events.put(('phase','Checking fastest video encoder…'))
            scores=[]
            for name,opts in configs.items():
                self.check(); started=time.monotonic()
                try:
                    r=subprocess.run([ff,'-nostdin','-v','error','-f','lavfi','-i','testsrc2=size=720x480:rate=30','-frames:v','90',*opts,'-f','null','-'],capture_output=True,timeout=12,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    if r.returncode==0:scores.append((time.monotonic()-started,name))
                except (OSError,subprocess.TimeoutExpired):pass
            self.file_encoder=[name for _,name in sorted(scores)]
        probe=executable('ffprobe'); duration=0
        if probe:
            try:
                r=subprocess.run([probe,'-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(source)],capture_output=True,text=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)); duration=float(r.stdout.strip())
            except Exception:pass
        self.events.put(('live_source',(source,None,duration))); label=f'Ripping video {index+1} of {total}'; pending=''; fps=None
        def report(chunk):
            nonlocal pending,fps
            pending+=chunk; lines=pending.split('\n'); pending=lines.pop()[-8192:]
            for line in lines:
                key,_,value=line.strip().partition('=')
                try:
                    if key=='fps':fps=float(value)
                    if key=='out_time_us' and duration>0:
                        sec=int(value)/1000000; pct=min(99.9,max(0,100*sec/duration)); self.events.put(('live',(100*(index+pct/100)/total,label,pct,fps,None)))
                except ValueError:pass
        choices=list(dict.fromkeys(self.file_encoder+['libx264']))
        for name in choices:
            self.check(); self.events.put(('engine',name)); pending=''
            try:
                self.command([ff,'-nostdin','-n','-hide_banner','-loglevel','error','-progress','pipe:1','-nostats','-i',str(source),'-map','0:v:0','-map','0:a:0?','-vf','yadif=deint=interlaced,pad=ceil(iw/2)*2:ceil(ih/2)*2',*configs[name],'-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-movflags','+faststart',str(out)],report)
                self.verify_video(out); return
            except Cancelled:raise
            except Exception:
                if name=='libx264':raise
                if out.exists():out.rename(out.with_name(out.name+'.'+name+'.partial'))
                self.events.put(('phase','Trying another video encoder…'))

    def scan_dvd_titles(self,hb,source,reader,log):
        args=[hb,'-i',str(source),'-t','0','--scan','--json','--previews','1',*reader]
        self.events.put(('watchdog',None))
        with log.open('wb') as f:
            p=subprocess.Popen(args,stdout=f,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));self.proc=p
            start=last=time.monotonic();size=0;warned=False
            try:
                while p.poll() is None:
                    if self.stop.wait(.2):raise Cancelled()
                    now=time.monotonic();current=log.stat().st_size
                    if current>size:
                        size=current;last=now
                        if warned:self.events.put(('watchdog',None));warned=False
                    if now-start>=DVD_SCAN_TIMEOUT_SECONDS or now-last>=DVD_STALL_SECONDS:
                        raise DvdStalled('DVD title scan stopped progressing or exceeded its time limit.')
                    if now-last>=DVD_WAIT_NOTICE_SECONDS and not warned:
                        self.events.put(('watchdog','Waiting for DVD title scan…'));warned=True
            finally:
                if p.poll() is None:
                    p.kill();p.wait()
                self.proc=None;self.events.put(('watchdog',None))
        raw=log.read_text(errors='replace')
        marker=raw.find('Title Set:');start=raw.find('{',marker) if marker>=0 else -1
        if p.returncode or start<0:raise RuntimeError('DVD titles could not be read. See '+log.name)
        try:titles=json.JSONDecoder().raw_decode(raw[start:])[0].get('TitleList',[])
        except (ValueError,AttributeError):raise RuntimeError('DVD scan did not return readable title information.')
        if not titles:raise RuntimeError('No playable DVD titles found. See '+log.name)
        return titles

    def dvd(self,hb,root,stage,automatic):
        self.events.put(('phase','Copying DVD to this computer…'))
        source=stage_dvd_source(root,stage,self.check,lambda fraction:self.events.put(('progress',(20*fraction,'Reading DVD once • saving temporary copy'))))
        return App.encode_dvd(self,hb,source,stage,automatic)

    def encode_dvd(self,hb,source,stage,automatic=True):
        self.events.put(('progress',(20,'DVD copied • scanning local copy…')))
        work=stage/'Attempts';ready=stage/'Verified'
        work.mkdir(exist_ok=True);ready.mkdir(exist_ok=True)
        reader=[];alternate=None;alternate_error=None;alternate_scanned=False
        try:titles=self.scan_dvd_titles(hb,source,reader,work/'dvd-scan.log')
        except Cancelled:raise
        except Exception:
            self.events.put(('progress',(20,'Trying another reader on local copy…')))
            reader=['--no-dvdnav']
            titles=self.scan_dvd_titles(hb,source,reader,work/'dvd-scan-alternate.log')
        outputs=[];failures=[]
        chosen=self.select_dvd_encoder(hb,stage) if automatic else 'x264'
        for i,t in enumerate(titles):
            self.check();idx=t['Index'];duration=hb_duration(t.get('Duration')) or sum(title_chapters(t))
            self.events.put(('live_source',(source,idx,duration)));label=f'Encoding DVD title {i+1} of {len(titles)} • local copy'
            self.events.put(('progress',(20+75*i/len(titles),label)))
            pending='';high_water=0;attempt_label=label
            def report(chunk):
                nonlocal pending,high_water
                pending+=chunk
                lines=re.split(r'[\r\n]',pending);pending=lines.pop()[-8192:]
                for line in lines:
                    result=hb_progress(line)
                    if result:
                        pct,fps,eta=result;high_water=max(high_water,pct);self.events.put(('live',(20+75*(i+high_water/100)/len(titles),attempt_label,pct,fps,eta)))
            # A hardware encoder is used only after a synthetic benchmark.
            # A failed hardware encode falls back to CPU and is disabled for
            # subsequent titles/jobs. One alternate-reader retry stays available.
            attempts=[(reader,chosen,False)]
            if chosen!='x264':attempts.append((reader,'x264',False))
            if not reader:attempts.append((['--no-dvdnav'],'x264',True))
            errors=[];success=False
            for n,(read_flags,encoder,needs_scan) in enumerate(attempts,1):
                self.check()
                if needs_scan:
                    attempt_label=f'Retrying title {idx} once • local copy only'
                    self.events.put(('progress',(20+75*(i+high_water/100)/len(titles),attempt_label)))
                    try:
                        if not alternate_scanned:
                            alternate_scanned=True
                            try:alternate=self.scan_dvd_titles(hb,source,read_flags,work/'dvd-scan-alternate.log')
                            except Cancelled:raise
                            except Exception as e:alternate_error=str(e)
                        if alternate_error is not None:raise RuntimeError(alternate_error)
                        match=next((x for x in alternate if x.get('Index')==idx),None)
                        if not match or not same_dvd_title(t,match):
                            raise RuntimeError('Alternate reader did not confirm the same title and duration.')
                    except Cancelled:raise
                    except Exception as e:errors.append(str(e));continue
                elif n>1:
                    attempt_label=f'Retrying title {idx} with software • local copy'
                    self.events.put(('progress',(20+75*(i+high_water/100)/len(titles),attempt_label)))
                pending='';self.events.put(('engine',encoder))
                out=work/f'Title {idx:02} attempt {n}.mp4'
                base=[hb,'-i',str(source),'-t',str(idx),'-o',str(out),'-f','av_mp4','--all-audio','-E','av_aac','-B','192','--crop','0:0:0:0','--markers',*read_flags]
                options=dvd_encoder_options(encoder,automatic)
                log=work/f'Title {idx:02} attempt {n}.log'
                try:
                    self.command(base+options,report,log_path=log)
                    high_water=100
                    self.events.put(('progress',(20+75*(i+1)/len(titles),f'Checking title {idx} • verifying video and duration')))
                    self.verify_video(out,t)
                    self.events.put(('progress',(20+75*(i+1)/len(titles),f'Saving verified title {idx}')))
                    verified=publish_file(out,ready,f'Title {idx:02}','.mp4',check=self.check)
                    outputs.append((verified,verified.relative_to(ready),True))
                    success=True
                    break
                except Cancelled:raise
                except Exception as e:
                    if isinstance(e,InsufficientDvdStorage) or is_storage_error(e):raise
                    errors.append(f'{encoder}: {e}')
                    if encoder!='x264':
                        self.disable_dvd_encoder(hb);chosen='x264'
                    if out.exists():out.rename(out.with_suffix('.review.mp4'))
                    self.events.put(('progress',(20+75*(i+high_water/100)/len(titles),f'Title {idx} needs review' if n==len(attempts) else f'Title {idx} needs a local retry')))
            if not success:
                failures.append(f'Title {idx:02}: {errors[-1] if errors else "Unable to verify"}'+(f' (original: {errors[0]})' if len(errors)>1 else ''))
            self.events.put(('progress',(20+75*(i+1)/len(titles),label+(' • finished' if success else ' • needs review'))))
        if failures:
            report=stage/'DVD recovery report.txt'
            report.write_text(f'{len(outputs)} of {len(titles)} titles verified.\n\n'+'\n\n'.join(failures),encoding='utf-8')
            raise RuntimeError(f'{len(outputs)} of {len(titles)} DVD titles verified. The remaining titles need review.\n'+ '\n'.join(failures[:3])+'\nSee DVD recovery report.txt for details. Verified titles are in the Verified folder; failed attempts remain separate.')
        return outputs

    def verify_video(self,out,title=None):
        self.check()
        if not out.is_file() or not out.stat().st_size:raise RuntimeError('Encoder produced no video.')
        ff=executable('ffmpeg');probe=executable('ffprobe');duration=None
        if probe:
            r=subprocess.run([probe,'-v','error','-show_streams','-show_format','-show_chapters','-of','json',str(out)],capture_output=True,text=True,errors='replace',timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if r.returncode:raise RuntimeError('MP4 verification failed: '+r.stderr)
            info=json.loads(r.stdout);streams=info.get('streams',[])
            if not any(x.get('codec_type')=='video' and x.get('codec_name')=='h264' for x in streams):raise RuntimeError('Export has no H.264 video.')
            if title and title.get('AudioList') and not any(x.get('codec_type')=='audio' for x in streams):raise RuntimeError('Export is missing audio.')
            if title:duration=dvd_duration_check(info,title)
            else:
                duration=positive_seconds(info.get('format',{}).get('duration'))
                if not duration:raise RuntimeError('Export has no playable duration.')
        elif title:raise RuntimeError('FFprobe is required to verify DVD exports.')
        self.command([ff,'-nostdin','-v','error','-xerror','-i',str(out),'-map','0:v:0','-frames:v','1','-f','null','-'])
        if title and duration and duration>3:
            # Decode near the end as well; a successful zero-frame invocation
            # does not prove that a video is present at that timestamp.
            progress=[]
            self.command([ff,'-nostdin','-v','error','-xerror','-ss',str(max(0,duration-2)),'-i',str(out),'-map','0:v:0','-frames:v','1','-progress','pipe:1','-nostats','-f','null','-'],progress.append)
            if not any(int(n)>0 for n in re.findall(r'(?m)^frame=\s*(\d+)', ''.join(progress))):
                raise RuntimeError('No decodable video frame near the expected end of the DVD title.')
    def hardware(self,hb):
        if hb in self.hb_capabilities:
            return [e for e in ('qsv_h264','nvenc_h264','vce_h264','vt_h264') if re.search(r'\b'+e+r'\b',self.hb_capabilities[hb])]

        try:
            r=subprocess.run([hb,'--help'],capture_output=True,text=True,errors='replace',timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            listing=r.stdout+r.stderr
            self.hb_capabilities[hb]=listing
            return [e for e in ('qsv_h264','nvenc_h264','vce_h264','vt_h264') if re.search(r'\b'+e+r'\b',listing)]
        except Exception:return []
    def select_dvd_encoder(self,hb,stage):
        return 'x264' # standalone legacy path; queued jobs use the benchmark
    def disable_dvd_encoder(self,hb):
        pass
    def preview_selected(self, automatic=False):
        if self.busy or self.preview_proc is not None:return
        selected=self.tree.selection()
        if not selected:
            if not automatic: messagebox.showinfo('Preview','Select a video or photo in Setup first.')
            return
        kind,p=self.items[self.tree.index(selected[0])]
        if kind not in ('Video','Photo','DVD title set'):return
        ff=executable('ffmpeg')
        if not ff:
            self.preview.configure(image='',text='Preview needs FFmpeg. Ripping may still work.')
            if not automatic:messagebox.showerror('Preview','FFmpeg is missing. Place ffmpeg.exe beside the app or in bin.')
            return
        self.preview_token+=1; token=self.preview_token
        self.preview.configure(image='',text='Loading preview…')
        width=max(160,min(960,self.preview.winfo_width()-12)); height=max(90,min(540,self.preview.winfo_height()-12))
        self.preview_proc=True
        def work():
            try:self.events.put(('preview',(token,decode_preview(ff,kind,p,width,height),None,automatic)))
            except Exception as e:self.events.put(('preview',(token,None,str(e),automatic)))
            finally:self.preview_proc=None
        threading.Thread(target=work,daemon=True).start()
    def request_live_frame(self,pct,background=False):
        if background:
            if self.busy or self.preview_proc is not None or not self.dvd_queue.pending_count():return
        elif not self.busy or self.stop.is_set():return
        if not self.live_target or self.live_worker or self.live_failures>=2:return
        now=time.monotonic()
        if now-self.live_last<8:return
        source,title,duration=self.live_target
        if duration<=0:return
        ff=executable('ffmpeg')
        if not ff:return
        self.live_last=now; self.live_worker=True; generation=self.live_generation
        seconds=min(max(0,duration-1),duration*pct/100)
        def work():
            with self.live_read_lock:
                data=None
                try:data=live_frame(ff,source,seconds,title)
                except Exception:
                    if title is not None:
                        try:
                            files=preview_candidates('DVD title set',source)
                            # Only approximate a single title set; never guess across unrelated recordings.
                            if len({f.name[:6].upper() for f in files})==1 and title==1:
                                sizes=[f.stat().st_size for f in files]; offset=sum(sizes)*min(.999,pct/100)
                                for f,size in zip(files,sizes):
                                    if offset<size:
                                        probe=executable('ffprobe'); local=0
                                        if probe:
                                            r=subprocess.run([probe,'-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(f)],capture_output=True,text=True,timeout=3,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                                            local=max(0,float(r.stdout.strip())*offset/max(1,size)-1)
                                        data=live_frame(ff,f,local); break
                                    offset-=size
                        except Exception:pass
                finally:self.events.put(('live_frame',(generation,data)))
        threading.Thread(target=work,daemon=True).start()

    def auto_preview(self):
        self.preview_selected(automatic=True)
    def cancel_job(self):self.stop.set();self.status.configure(text='Cancelling safely…')
    def poll(self):
        try:
            while True:
                k,v=self.events.get_nowait()
                if k=='dvd_queue':self.handle_dvd_event(*v)
                elif k=='dvd_copied':
                    self.percent=100;self.progress.configure(value=100);self.set_busy(False)
                    self.status.configure(text='DVD copied • remove it and insert the next')
                    self.summary.configure(text='Safe to eject • conversion continues in the background')
                    if self.name.get()==v:self.name.set('')
                    self.name_entry.focus_set()
                elif k=='storage_warning':
                    self.set_busy(False);self.status.configure(text='Not enough storage • try again when space is free')
                    messagebox.showwarning('Not enough storage',v)
                elif k=='detected':
                    self.auto_pending=False; source,key=v
                    if not self.busy and source==self.source.get() and key!=self.auto_key:
                        self.auto_key=key
                        if key is None:self.invalidate(); self.status.configure(text='Insert a disc'); self.summary.configure(text='Insert a disc to begin.')
                        else:self.start_scan()
                elif k=='scan':
                    self.scanned,self.all_items,rip_after=v; self.update_disc_selection()
                    self.status.configure(text='Ready to rip' if self.items else 'No media or documents found'); self.set_busy(False)
                    if rip_after:
                        audio_items=[(kind,p) for kind,p in self.items if kind in ('Audio CD track','Mac audio CD track')]
                        if len(audio_items)==1 and not any(kind in ('Video','DVD title set') for kind,p in self.items):
                            if not messagebox.askyesno('Confirm audio track count','Only ONE audio track/file was detected.\n\nDoes this disc really contain only one audio track?\n\nChoose No if it contains more tracks. Nothing will be exported.'):
                                self.status.configure(text='Stopped — track count needs checking'); continue
                        self.after_idle(self.rip_scanned)
                    elif self.items:
                        first=next((i for i,(kind,p) in enumerate(self.items) if kind in ('Video','Photo')),None)
                        if first is not None:
                            self.tree.selection_set(self.tree.get_children()[first]); self.after_idle(self.auto_preview)
                elif k=='preview':
                    token,data,error,automatic=v
                    if token==self.preview_token:
                        if not error:
                            try:
                                self.preview_image=tk.PhotoImage(data=data,format='png'); self.preview.configure(image=self.preview_image,text='',height=0)
                            except tk.TclError as e:error=str(e)
                        if error:
                            self.preview.configure(text='Preview unavailable — you can still rip the disc',image='')
                            if not automatic:messagebox.showerror('Preview unavailable',error)
                elif k=='live_source':
                    self.live_generation+=1; self.live_target=v; self.live_failures=0; self.live_last=0
                    self.preview_caption.configure(text='DVD preview • local copy' if v[1] is not None else 'Waiting for live preview…')
                elif k=='live_frame':
                    generation,data=v; self.live_worker=False
                    if (self.busy or self.dvd_queue.pending_count()) and generation==self.live_generation:
                        if data:
                            try:
                                self.preview_image=tk.PhotoImage(data=data,format='png'); self.preview.configure(image=self.preview_image,text='',height=0)
                                self.preview_caption.configure(text=('Converting '+self.queue_rows[self.queue_preview_id]['name'][:32]+' • local DVD preview') if not self.busy and self.queue_preview_id in self.queue_rows else 'Live preview • sampled from source')
                            except tk.TclError:pass
                        else:
                            self.live_failures+=1
                            if self.live_failures>=2:self.preview_caption.configure(text='Live preview unavailable • ripping continues')
                elif k=='engine':self.notice.configure(text='Encoder: '+v+' • Source read-only'); self.engine_name=v
                elif k=='phase':
                    self.progress.configure(mode='indeterminate'); self.progress.start(15); self.status.configure(text=v); self.last_update=time.monotonic()
                elif k=='progress':
                    self.progress.stop(); self.progress.configure(mode='determinate',value=v[0]); self.percent=v[0]; self.status.configure(text=v[1]); self.last_update=time.monotonic(); self.eta=None; self.fps=None
                elif k=='live':
                    self.progress.stop(); self.progress.configure(mode='determinate')
                    pct,label,titlepct,self.fps,self.eta=v; self.percent=pct; self.last_update=time.monotonic(); self.progress.configure(value=pct); self.status.configure(text=f'{label} • {titlepct:.1f}%'); self.request_live_frame(titlepct)
                elif k=='audio_done':
                    dest,count,seconds,mode=v; self.last_output=dest; self.percent=100; self.progress.configure(value=100); self.status.configure(text=f'Completed: {count} audio tracks/files'); self.set_busy(False); messagebox.showinfo('Disc complete',f'{count} audio tracks/files exported ({mode}) • {clock(seconds)}\n\nFiles saved to:\n{dest}')
                elif k=='done':
                    path,count,skipped=v; self.last_output=path;self.percent=100;self.progress.configure(value=100);self.set_busy(False)
                    details=f'{count} file'+('s' if count!=1 else '')+' saved'+(f' • {skipped} extra files skipped' if skipped else '')
                    self.status.configure(text=details)
                    messagebox.showinfo('Disc complete',f'{details}\n\nSaved to:\n{path}')
                elif k=='error':self.status.configure(text='Unable to read or export disc');self.set_busy(False);messagebox.showerror('Disc needs attention',v)
                elif k=='partial':self.last_output=v
                elif k=='cancelled':self.status.configure(text='Cancelled • incomplete files retained if created');self.set_busy(False)
        except queue.Empty:pass
        finally:
            if self.started is not None and self.busy:
                now=time.monotonic(); speed=f'{self.fps:.1f} fps' if self.fps is not None else '—'; remaining=clock(max(0,self.eta-(now-self.last_update))) if self.eta is not None else '—'
                self.metrics.configure(text=f'{self.percent:.1f}% overall | Elapsed {clock(now-self.started)} | Title ETA {remaining} | {speed}')
                self.notice.configure(text=('Encoder: '+self.engine_name+' • Read-only' if self.engine_name else 'Source disc protected • Read-only') if now-self.last_update<60 else 'No progress update for 60+ seconds • engine may still be working')
            elif self.started is not None:
                self.metrics.configure(text=f'{self.percent:.1f}% overall | Elapsed {clock(time.monotonic()-self.started)}'); self.started=None; self.notice.configure(text='Source disc protected • Read-only')
            self.after(100,self.poll)
    def has_background_jobs(self):
        return self.dvd_queue.pending_count()>0 or any(r['state'] in ('Waiting','Converting','Cancelling') for r in self.queue_rows.values())

    def show_dvd_queue(self):
        if self.queue_window is not None and self.queue_window.winfo_exists():
            self.queue_window.deiconify();self.queue_window.lift();return
        w=tk.Toplevel(self);self.queue_window=w;w.title('DVD processing queue');w.geometry('720x400');w.minsize(580,320);w.transient(self.root);w.configure(bg=PANEL);w.protocol('WM_DELETE_WINDOW',w.withdraw)
        self.label(w,'DVD processing queue',18,WHITE,PANEL,True).pack(anchor='w',padx=16,pady=(14,2))
        self.label(w,'Keep digitizing discs while these convert.',11,MUTED).pack(anchor='w',padx=16,pady=(0,10))
        area=tk.Frame(w,bg=PANEL);area.pack(fill='both',expand=True,padx=16)
        self.queue_tree=ttk.Treeview(area,columns=('disc','state','progress'),show='headings',selectmode='browse')
        for key,label,width in [('disc','Disc name',310),('state','Status',190),('progress','Progress',90)]:
            self.queue_tree.heading(key,text=label);self.queue_tree.column(key,width=width,stretch=key=='disc')
        scroll=ttk.Scrollbar(area,orient='vertical',command=self.queue_tree.yview);self.queue_tree.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');self.queue_tree.pack(fill='both',expand=True)
        self.queue_tree.tag_configure('failed',foreground='#ffb0a6');self.queue_tree.tag_configure('complete',foreground='#8cdda9')
        self.queue_tree.bind('<<TreeviewSelect>>',lambda _:self.update_queue_selection())
        self.queue_detail=tk.Label(w,bg=PANEL,fg=MUTED,anchor='w',justify='left',wraplength=650,text='Select a disc to see details.',font=('Segoe UI',10));self.queue_detail.pack(fill='x',padx=16,pady=8)
        buttons=tk.Frame(w,bg=PANEL);buttons.pack(fill='x',padx=16,pady=(0,14))
        self.queue_open=ttk.Button(buttons,text='Open files',command=self.open_queue_files,state='disabled');self.queue_open.pack(side='left')
        self.queue_cancel=ttk.Button(buttons,text='Cancel job',command=self.cancel_queue_job,state='disabled');self.queue_cancel.pack(side='left',padx=8)
        ttk.Button(buttons,text='Close',command=w.withdraw).pack(side='right')
        self.refresh_queue_view()
    def refresh_queue_view(self):
        rows=list(self.queue_rows.values())
        active=[r for r in rows if r['state']=='Converting']
        waiting=sum(r['state'] in ('Waiting','Cancelling') for r in rows)
        failed=sum(r['state']=='Needs attention' for r in rows)
        finished=sum(r['state']=='Complete' for r in rows)
        if active:
            r=active[0];name=r['name'][:28]+('…' if len(r['name'])>28 else '')
            activity=r.get('activity','')
            summary=f'DVD queue • {name} {r["progress"]:.0f}%'+(f' • {activity}' if activity else '')+f' • {waiting} waiting'
        else:summary=f'DVD queue • {waiting} waiting • {finished} complete' if rows else 'DVD queue • No jobs'
        if failed:summary+=f' • {failed} need attention'
        self.queue_indicator.configure(text=summary,fg='#ffb0a6' if failed else WHITE if active else MUTED)
        if self.queue_window is None or not self.queue_window.winfo_exists():return
        for key,r in self.queue_rows.items():
            vals=(r['name'],r['state'],f'{r["progress"]:.0f}%')
            tags=('failed',) if r['state']=='Needs attention' else ('complete',) if r['state']=='Complete' else ()
            if self.queue_tree.exists(key):self.queue_tree.item(key,values=vals,tags=tags)
            else:self.queue_tree.insert('','end',iid=key,values=vals,tags=tags)
        self.update_queue_selection()

    def update_queue_selection(self):
        sel=self.queue_tree.selection();r=self.queue_rows.get(sel[0]) if sel else None
        self.queue_detail.configure(text=((r.get('watchdog') or r['detail'])[:420] if r else 'Select a disc to see details.'))
        self.queue_open.configure(state='normal' if r and r.get('path') and r['state'] not in ('Waiting','Converting','Cancelling') else 'disabled')
        self.queue_cancel.configure(state='normal' if r and r['state'] in ('Waiting','Converting') else 'disabled')

    def open_queue_files(self):
        sel=self.queue_tree.selection()
        if sel:
            p=self.queue_rows[sel[0]].get('path')
            if p:self.open_path(p)

    def cancel_queue_job(self):
        sel=self.queue_tree.selection()
        if not sel:return
        key=sel[0];r=self.queue_rows[key]
        if messagebox.askyesno('Cancel DVD conversion?',f"Cancel {r['name']}? The local DVD copy and recovery files will be kept.",parent=self.queue_window):
            if self.dvd_queue.cancel(key):
                r['state']='Cancelling';r['detail']='Stopping safely; local copy retained.';self.refresh_queue_view()

    def handle_dvd_event(self,key,k,v):
        if k=='queued':
            self.queue_rows[key]={'name':v,'state':'Waiting','progress':0,'detail':'DVD copied. Waiting for conversion.','path':None}
        else:
            r=self.queue_rows.get(key)
            if not r:return
            if k=='started':r.update(state='Converting',detail='Preparing local DVD copy…',activity='Preparing')
            elif k=='progress':
                pct,label=v
                activity=('Retrying' if 'retry' in label.lower() else 'Verifying' if 'checking' in label.lower() else ('Saving '+label.rsplit('•',1)[-1].strip() if '%' in label else 'Saving') if 'saving' in label.lower() else 'Scanning' if 'scanning' in label.lower() else 'Encoding')
                r.update(progress=max(r['progress'],max(0,min(99,(pct-20)*100/77))),detail=label,activity=activity,watchdog=None)
            elif k=='phase':r['detail']=v
            elif k=='watchdog':
                r['watchdog']=v
                if v:r['activity']='Waiting for progress'
                elif r.get('activity')=='Waiting for progress':r['activity']='Working'
            elif k=='engine':r['detail']='Encoder: '+v
            elif k=='live_source':self.queue_preview_id=key;self.queue_preview_source=v
            elif k=='live':
                pct,label,titlepct,fps,eta=v
                detail=f'{label} • title {titlepct:.1f}%'+(f' • {fps:.0f} fps' if fps else '')+(f' • ETA {clock(eta)}' if eta is not None else '')
                activity=f'Retry {titlepct:.0f}%' if 'retry' in label.lower() else f'Title {titlepct:.0f}%'
                r.update(progress=max(r['progress'],max(0,min(99,(pct-20)*100/77))),detail=detail)
                if not r.get('watchdog'):r['activity']=activity
                if not self.busy and self.queue_preview_id==key and self.queue_preview_source:
                    if self.live_target!=self.queue_preview_source:
                        self.live_generation+=1;self.live_target=self.queue_preview_source;self.live_failures=0;self.live_last=0
                    self.request_live_frame(titlepct,background=True)
            elif k=='done':
                path,count=v;r.update(state='Complete',progress=100,detail=f'{count} file(s) saved to {path}',path=path,watchdog=None,activity='');self.last_output=path
            elif k in ('failed','cancelled'):
                path,detail=v;r.update(state='Needs attention' if k=='failed' else 'Cancelled',detail=detail,path=path,watchdog=None,activity='');self.last_output=path
            if k in ('done','failed','cancelled') and self.queue_preview_id==key:
                self.queue_preview_id=None;self.queue_preview_source=None
                if not self.busy:self.live_generation+=1;self.live_target=None
        self.refresh_queue_view()

    def open_path(self,p):
        p=Path(p)
        if p.is_file():p=p.parent
        if not p.is_dir():raise ValueError('The output folder does not exist yet.')
        if os.name=='nt':os.startfile(p)
        else:subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(p)])

    def dispose(self):
        self.dvd_queue.close()
        for w in (self.queue_window,self.setup_window):
            if w is not None and w.winfo_exists():w.destroy()
        super().dispose()

    def open_output(self):
        self.open_path(self.last_output or Path(self.dest.get()))
    def close(self):
        if self.busy:
            if messagebox.askyesno('Operation in progress','Cancel the operation? Close the app after cancellation finishes.'):self.cancel_job()
        elif self.has_background_jobs():
            messagebox.showinfo('DVD queue running','Wait for the DVD queue to finish, or cancel jobs in View queue.')
        else:self.dispose()


def dvd_encoder_options(encoder,automatic=True):
    quality='18' if encoder=='x264' else '20'
    args=['-e',encoder,'-q',quality,'--comb-detect','--decomb']
    if encoder=='x264':args+=['--encoder-preset','veryfast' if automatic else 'fast']
    elif encoder=='qsv_h264':args+=['--encoder-preset','speed']
    return args


class DvdEngine:
    """Independent local-only worker: no Tk widgets and no optical drive handle."""
    scan_dvd_titles=App.scan_dvd_titles
    encode_dvd=App.encode_dvd
    verify_video=App.verify_video
    hardware=App.hardware
    check=App.check
    def __init__(self):
        self.events=None;self.stop=threading.Event();self.proc=None
        self.hb_capabilities={};self.encoder_cache={}
    def disable_dvd_encoder(self,hb):
        self.encoder_cache[hb]='x264'
    def command(self,args,report=None,log_path=None):
        # Watch media progress instead of counting repeated console messages.
        # Output growth also counts; verification has its own absolute limit.
        self.check()
        encoding='-o' in args and '-t' in args
        out=Path(args[args.index('-o')+1]) if encoding else None
        self.events.put(('watchdog',None))
        with tempfile.TemporaryDirectory(prefix='oll-dvd-log-') as td:
            path=Path(log_path) if log_path is not None else Path(td)/'engine.log'
            with path.open('wb') as log,path.open('rb') as reader:
                p=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                self.proc=p;started=last=time.monotonic();last_space_check=0;size=0;position=(-1,-1.0);pending='';warned=False
                try:
                    while p.poll() is None:
                        if self.stop.wait(.2):raise Cancelled()
                        now=time.monotonic();advanced=False
                        data=reader.read(65536)
                        if data:
                            chunk=data.decode(errors='replace')
                            if report:report(chunk)
                            pending+=chunk;lines=re.split(r'[\r\n]',pending);pending=lines.pop()[-8192:]
                            for line in lines:
                                result=hb_progress(line)
                                if result:
                                    task=re.search(r'(?i)task\s+(\d+)\s+of\s+\d+',line)
                                    current=(int(task[1]) if task else 0,result[0])
                                    if current>position:position=current;advanced=True
                        if out is not None:
                            if now-last_space_check>=2:
                                last_space_check=now
                                if shutil.disk_usage(out.parent).free<DVD_CRITICAL_FREE:
                                    raise InsufficientDvdStorage('Temporary storage is nearly full. Conversion was stopped safely; recovery files are retained.')
                            try:current_size=out.stat().st_size
                            except FileNotFoundError:current_size=0
                            if current_size>size:size=current_size;advanced=True
                        if advanced:
                            last=now
                            if warned:self.events.put(('watchdog',None));warned=False
                        elapsed=now-(last if encoding else started)
                        if encoding and elapsed>=DVD_STALL_SECONDS:
                            raise DvdStalled('DVD encoder made no progress for five minutes. This attempt was stopped; the local copy will be used for recovery.')
                        if not encoding and elapsed>=DVD_VERIFY_TIMEOUT_SECONDS:
                            raise DvdStalled('DVD verification did not finish within its time limit.')
                        if elapsed>=DVD_WAIT_NOTICE_SECONDS and not warned:
                            self.events.put(('watchdog','No encoder progress • checking for a stall…' if encoding else 'Verification is still running…'));warned=True
                    if report:
                        data=reader.read()
                        if data:report(data.decode(errors='replace'))
                    if p.returncode:
                        reader.seek(0,2);reader.seek(max(0,reader.tell()-4000));tail=reader.read().decode(errors='replace')
                        if re.search(r'no space left|disk (?:is )?full|not enough space|insufficient disk space|disk quota exceeded',tail,re.I):
                            raise InsufficientDvdStorage('Temporary storage ran out during DVD conversion. Verified and recovery files are retained.')
                        raise RuntimeError('Conversion failed.\n'+tail)
                finally:
                    if p.poll() is None:
                        try:
                            p.terminate();p.wait(timeout=4)
                        except subprocess.TimeoutExpired:
                            p.kill();p.wait()
                    self.proc=None;self.events.put(('watchdog',None))
    def bounded(self,args,timeout=30):
        self.check()
        with tempfile.TemporaryFile() as log:
            p=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.proc=p;end=time.monotonic()+timeout
            try:
                while p.poll() is None:
                    if self.stop.wait(.1):
                        p.kill();p.wait();raise Cancelled()
                    if time.monotonic()>end:
                        p.kill();p.wait();raise RuntimeError('Encoder test timed out.')
                log.seek(0);out=log.read().decode(errors='replace')
                if p.returncode:raise RuntimeError(out[-1200:] or 'Encoder test failed.')
                return out
            finally:self.proc=None
    def select_dvd_encoder(self,hb,stage):
        if hb in self.encoder_cache:return self.encoder_cache[hb]
        options=self.hardware(hb)
        ff=executable('ffmpeg');probe=executable('ffprobe')
        if not options or not ff or not probe:
            self.encoder_cache[hb]='x264';return 'x264'
        self.events.put(('progress',(20,'Testing fastest available encoder (once per session)')))
        scores={}
        try:
            with tempfile.TemporaryDirectory(prefix='encoder-test-',dir=stage) as td:
                td=Path(td);sample=td/'sample.mp4'
                # Original synthetic pixels, no disc access and no client material.
                self.bounded([ff,'-nostdin','-v','error','-f','lavfi','-i','testsrc2=size=720x480:rate=30000/1001','-t','24','-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',str(sample)])
                for encoder in ['x264',*dict.fromkeys(options)]:
                    self.check()
                    out=td/f'{encoder}.mp4';started=time.monotonic()
                    try:
                        self.bounded([hb,'-i',str(sample),'-o',str(out),'-f','av_mp4','--crop','0:0:0:0',*dvd_encoder_options(encoder)],timeout=35)
                        elapsed=time.monotonic()-started
                        info=json.loads(self.bounded([probe,'-v','error','-show_streams','-show_format','-of','json',str(out)],timeout=12))
                        dvd_duration_check(info,{'Duration':{'Ticks':24*90000}})
                        if not any(v.get('codec_type')=='video' and v.get('codec_name')=='h264' for v in info.get('streams',[])):
                            raise RuntimeError('Test did not produce H.264.')
                        self.bounded([ff,'-nostdin','-v','error','-xerror','-i',str(out),'-map','0:v:0','-f','null','-'],timeout=12)
                        scores[encoder]=elapsed
                    except Cancelled:raise
                    except Exception:continue
        except Cancelled:raise
        except Exception:pass
        # Require a measurable improvement rather than blindly preferring GPU.
        cpu=scores.get('x264',float('inf'))
        hardware=[(t,e) for e,t in scores.items() if e!='x264' and t<cpu*.95]
        chosen=min(hardware)[1] if hardware else 'x264'
        self.encoder_cache[hb]=chosen
        return chosen


@dataclass(frozen=True)
class DvdJob:
    stage:Path
    source:Path
    destination:Path
    name:str
    hb:str
    source_bytes:int
    stop:threading.Event=field(default_factory=threading.Event,compare=False,repr=False)
    @property
    def id(self):return self.stage.name


class QueueEvents:
    def __init__(self,events,key):self.events=events;self.key=key
    def put(self,event):
        kind,value=event
        self.events.put(('dvd_queue',(self.key,kind,value)))


class DvdQueue:
    """One local encode worker. A separate foreground reader can fill its queue."""
    def __init__(self,events,preview_lock,engine_factory=DvdEngine):
        self.events=events;self.preview_lock=preview_lock
        self.jobs={};self.lock=threading.Lock();self.pending=queue.Queue();self.closed=False
        self.engine_factory=engine_factory;self.thread=None
    def pending_count(self):
        with self.lock:return len(self.jobs)
    def reserved_bytes(self):
        with self.lock:return sum(job.source_bytes for job in self.jobs.values())
    def storage_reservation(self):
        with self.lock:
            sizes=[job.source_bytes for job in self.jobs.values()]
            return sum(sizes),max(sizes,default=0)
    def manifest(self,job,state,detail=''):
        # Snapshot the original destination/name independently of any later UI edits.
        temp=job.stage/'Queue job.json.tmp'
        temp.write_text(json.dumps({'name':job.name,'destination':str(job.destination),
            'source':str(job.source),'state':state,'detail':detail},indent=2),encoding='utf-8')
        temp.replace(job.stage/'Queue job.json')
    def submit(self,job):
        with self.lock:
            if self.closed:raise RuntimeError('DVD queue is closed.')
            if job.id in self.jobs:raise RuntimeError('This DVD is already queued.')
            self.manifest(job,'waiting')
            self.jobs[job.id]=job
            self.events.put(('dvd_queue',(job.id,'queued',job.name)))
            self.pending.put(job)
            if self.thread is None:
                self.thread=threading.Thread(target=self.run,daemon=True,name='OLL DVD conversions');self.thread.start()
    def cancel(self,key):
        with self.lock:
            job=self.jobs.get(key)
            if job is None:return False
            job.stop.set()
            return True
    def close(self):
        with self.lock:
            if self.jobs:raise RuntimeError('Wait for the DVD queue to finish before closing.')
            if not self.closed:
                self.closed=True
                if self.thread is not None:self.pending.put(None)
    def run(self):
        engine=None
        while True:
            job=self.pending.get()
            if job is None:return
            events=QueueEvents(self.events,job.id)
            try:
                if job.stop.is_set():raise Cancelled()
                events.put(('started',None))
                self.manifest(job,'converting')
                # Reuse the same engine and benchmark cache across every DVD.
                if engine is None:engine=self.engine_factory()
                engine.events=events;engine.stop=job.stop
                engine.check()
                outputs=engine.encode_dvd(job.hb,job.source,job.stage,True)
                engine.check()
                events.put(('progress',(97,'Saving verified videos')))
                needed=sum(path.stat().st_size for path,_,_ in outputs if not same_filesystem(path,job.destination))
                check_copy_space(job.destination,needed)
                last_transfer_report=0
                def transfer_progress(fraction):
                    nonlocal last_transfer_report
                    now=time.monotonic()
                    if fraction>=1 or now-last_transfer_report>=.3:
                        last_transfer_report=now
                        events.put(('progress',(97,f'Saving verified videos • {fraction*100:.0f}%')))
                published=publish_disc_outputs(outputs,job.destination,job.name,engine.check,report=transfer_progress)
                with self.preview_lock:
                    shutil.rmtree(job.stage,ignore_errors=True)
                terminal=('done',(published,len(outputs)))
            except Cancelled:
                detail='Cancelled. Local DVD copy and recovery files are retained.'
                try:self.manifest(job,'cancelled',detail)
                except OSError:pass
                terminal=('cancelled',(job.stage,detail))
            except Exception as e:
                detail=f'{e}\n\nRecovery folder: {job.stage}'
                try:self.manifest(job,'needs attention',detail)
                except OSError:pass
                terminal=('failed',(job.stage,detail))
            # Terminal event precedes making the queue available for application exit.
            with self.lock:
                events.put(terminal)
                self.jobs.pop(job.id,None)
