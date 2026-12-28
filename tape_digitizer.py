import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
import subprocess as sp, threading, queue, shutil, re, os, json, time, uuid, sys, tempfile, math
import numpy as np
from embedded import silent_black_ranges
from PIL import Image, ImageTk
ROOT=Path(__file__).resolve().parent
BG='#101521'; PANEL='#1b2434'; FIELD='#2b384d'; NAVY='#1c2754'; GOLD='#f9b43b'; WHITE='#f5f7fc'; MUTED='#aebbd0'
CFG=Path.home()/'.oll-tape.json'
FLAGS=getattr(sp,'CREATE_NO_WINDOW',0)
def ffmpeg():
    for p in (ROOT/'bin'/('ffmpeg.exe' if os.name=='nt' else 'ffmpeg'),ROOT/('ffmpeg.exe' if os.name=='nt' else 'ffmpeg'),Path('C:/ffmpeg/bin/ffmpeg.exe')):
        if p.exists(): return str(p)
    return shutil.which('ffmpeg')
def blue(a):
    x=a[::4,::4].astype(np.int16); r,g,b=x[:,:,0],x[:,:,1],x[:,:,2]
    return ((b>90)&(b-r>45)&(b-g>30)).mean()>.995 and max(x.std(axis=(0,1)))<12

# Color detection is deliberately conservative. White/black fields, blue
# standby screens, borders and low-detail frames are not evidence of color loss.
COLOR_LOSS_SECONDS=8.0
COLOR_RETURN_SECONDS=5.0
COLOR_RETRY_COOLDOWN=30.0
COLOR_RETRY_LIMIT=3

def picture_color(frame):
    h,w=frame.shape[:2]
    if h<20 or w<20:return 'unknown'
    x=frame[h//10:h-h//10:3,w//10:w-w//10:3].astype(np.int16)
    chroma=x.max(axis=2)-x.min(axis=2)
    luma=x.mean(axis=2)
    low,high=np.percentile(luma,[10,90])
    # A full-field blank or nearly black/white picture isn't active footage.
    if high-low<18 or high<25 or low>230:return 'unknown'
    visible=(luma>18)&(luma<242)
    if visible.mean()<.15:return 'unknown'
    # Ignore flat fields framed by black bars and blue standby images.
    visible_pixels=x[visible]
    vlow,vhigh=np.percentile(luma[visible],[10,90])
    if vhigh-vlow<12:return 'unknown'
    r,g,b=visible_pixels.T
    if ((b>90)&(b-r>45)&(b-g>30)).mean()>.97 and max(visible_pixels.std(axis=0))<15:return 'unknown'
    colorful=float((chroma[visible]>=18).mean())
    if colorful>=.08:return 'color'
    if colorful<=.025:return 'mono'
    return 'unknown'

class ColorReconnectMonitor:
    """One retry per sustained loss, rearmed by actual color, with a hard cap.

    State is retained when FFmpeg releases/reopens the capture device so a
    genuine monochrome tape doesn't repeatedly interrupt the recording.
    """
    def __init__(self,enabled=True,max_retries=COLOR_RETRY_LIMIT):
        self.enabled=enabled;self.max_retries=max_retries
        self.retries=0;self.armed=True;self.last_retry=None
        self.new_stream()

    def new_stream(self):
        self.last_sample=None;self.mono_since=None;self.color_since=None

    def observe(self,frame,now):
        if not self.enabled or self.retries>=self.max_retries:return False
        if self.last_sample is not None:
            gap=now-self.last_sample
            if 0<=gap<.2:return False
            if gap>1.5 or gap<0:self.mono_since=None;self.color_since=None
        self.last_sample=now
        kind=picture_color(frame)
        if kind=='color':
            self.mono_since=None
            if self.color_since is None:self.color_since=now
            if (not self.armed and now-self.color_since>=COLOR_RETURN_SECONDS
                and now-self.last_retry>=COLOR_RETRY_COOLDOWN):
                self.armed=True
            return False
        self.color_since=None
        if kind!='mono' or not self.armed:
            self.mono_since=None;return False
        if self.mono_since is None:self.mono_since=now
        if now-self.mono_since<COLOR_LOSS_SECONDS:return False
        self.armed=False;self.last_retry=now;self.retries+=1;self.mono_since=None
        return True

class ColorReconnect(RuntimeError):
    """A recording segment was closed to reopen a suspected color-loss device."""


def capture_input(source, buffer):
    if sys.platform=='darwin':
        return ['-f','avfoundation','-framerate','30','-i',source]
    return ['-f','dshow','-rtbufsize',buffer,'-i',source]

def source_name(video,audio=None):
    if sys.platform=='darwin':return video.split(' ',1)[0]+':'+(audio.split(' ',1)[0] if audio else 'none')
    return 'video='+video+(':audio='+audio if audio else '')

def devices(exe):
    if sys.platform=='darwin':
        p=sp.run([exe,'-hide_banner','-f','avfoundation','-list_devices','true','-i',''],capture_output=True,text=True,errors='replace',timeout=15)
        v=[];a=[];target=None
        for line in p.stderr.splitlines():
            if 'AVFoundation video devices:' in line:target=v
            elif 'AVFoundation audio devices:' in line:target=a
            elif target is not None:
                m=re.search(r'\[(\d+)\]\s+(.+)$',line)
                if m and not m[2].startswith('Capture screen'):target.append(m[1]+' '+m[2])
        return v,a

    p=sp.run([exe,'-hide_banner','-list_devices','true','-f','dshow','-i','dummy'],capture_output=True,text=True,errors='replace',creationflags=FLAGS,timeout=15)
    return parse_dshow(p.stderr)

def parse_dshow(output):
    v=[]; a=[]; target=None
    for line in output.splitlines():
        if 'DirectShow video devices' in line: target=v; continue
        if 'DirectShow audio devices' in line: target=a; continue
        if 'Alternative name' in line: continue
        m=re.search(r'"(.+)"\s+\((video|audio)\)',line)
        if m: dest=v if m[2]=='video' else a; name=m[1]
        else:
            m=re.search(r'\[dshow @ [^\]]+\]\s+"(.+)"\s*$',line)
            if not m or target is None: continue
            dest=target; name=m[1]
        if name not in dest: dest.append(name)
    return v,a

AUTO_STOP_SECONDS=900

def capture(exe,source,raw,stop,events,color_monitor=None):
    # FFmpeg writes a recoverable Matroska master while sending a small preview to stdout.
    cmd=[exe,'-hide_banner','-loglevel','warning','-y',*capture_input(source,'512M'),'-map','0:v:0','-map','0:a:0','-c:v','libx264','-preset','ultrafast','-tune','zerolatency','-crf','16','-pix_fmt','yuv420p','-af','aresample=async=1000:first_pts=0','-c:a','aac','-b:a','256k','-ar','48000',str(raw),'-map','0:v:0','-vf','fps=10,scale=480:270:force_original_aspect_ratio=decrease,pad=480:270:(ow-iw)/2:(oh-ih)/2','-an','-pix_fmt','rgb24','-c:v','rawvideo','-threads','1','-f','fifo','-fifo_format','rawvideo','-queue_size','3','-drop_pkts_on_overflow','1','pipe:1']
    with open(raw.with_suffix('.log'),'wb') as log:
        p=sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,stderr=log,creationflags=FLAGS)
        last_frame=[time.monotonic()]
        stalled_flag=threading.Event();color_flag=threading.Event()
        if color_monitor is not None:color_monitor.new_stream()
        def watch():
            while p.poll() is None:
                if stop.wait(.5):
                    try: p.stdin.write(b'q\n'); p.stdin.flush()
                    except OSError: pass
                    try: p.wait(timeout=25)
                    except sp.TimeoutExpired:
                        p.kill()
                    return
                stalled=time.monotonic()-last_frame[0]>12
                if color_flag.is_set() or stalled:
                    if not color_flag.is_set():
                        stalled_flag.set()
                        events.put(('reconnecting','Capture interrupted — saving segment and reconnecting…'))
                    try: p.stdin.write(b'q\n'); p.stdin.flush()
                    except OSError: pass
                    try: p.wait(timeout=8)
                    except sp.TimeoutExpired: p.kill()
                    return
        watcher=threading.Thread(target=watch,daemon=True);watcher.start()
        while True:
            data=p.stdout.read(480*270*3)
            if len(data)!=480*270*3: break
            now=time.monotonic()
            gap=now-last_frame[0]
            last_frame[0]=now
            # Inspect the capture even when Tk's preview queue is full.
            frame=np.frombuffer(data,dtype=np.uint8).reshape(270,480,3)
            if not stop.is_set() and not color_flag.is_set() and color_monitor is not None:
                if color_monitor.observe(frame,now):
                    color_flag.set()
                    events.put(('reconnecting','Color loss detected — saving segment and reconnecting…'))
            if color_flag.is_set() or events.qsize()>=4:continue
            active=(frame.max(axis=2)>35)
            cols=np.where(active.mean(axis=0)>.8)[0]; rows=np.where(active.mean(axis=1)>.5)[0]
            crop=frame[rows[0]:rows[-1]+1,cols[0]:cols[-1]+1] if len(cols)>100 and len(rows)>100 else frame
            events.put(('preview',(data,blue(crop),now,gap)))
        code=p.wait();watcher.join(timeout=1)
        for stream in (p.stdin,p.stdout):
            try:stream.close()
            except OSError:pass
    if color_flag.is_set():
        raise ColorReconnect('Sustained monochrome picture; reopened capture connection.')
    if stalled_flag.is_set() or code or not raw.exists() or not stop.is_set():
        detail=raw.with_suffix('.log').read_text(errors='replace')[-3500:]
        raise RuntimeError('Capture stopped unexpectedly. Check that OBS is closed and the selected picture and sound sources are correct.\n\nTechnical details:\n'+detail)

def intervals(raw,pauses,events,exe=None):
    # Analyze actual recorded timestamps, not preview timing. Keep short blue flashes.
    runs=[]; start=None; end=0; step=1/30
    # Use the existing FFmpeg executable instead of PyAV. Sample at 10 fps.
    step=0.1
    exe=exe or ffmpeg()
    if not exe: raise RuntimeError('FFmpeg is required to save recordings.')
    import tempfile
    with tempfile.TemporaryFile() as log:
        with sp.Popen([exe,'-nostdin','-v','error','-i',str(raw),'-map','0:v:0','-vf','fps=10,scale=160:120','-an','-pix_fmt','rgb24','-c:v','rawvideo','-threads:v','1','-f','rawvideo','pipe:1'],stdout=sp.PIPE,stderr=log,creationflags=FLAGS) as proc:
            i=0
            while True:
                data=proc.stdout.read(160*120*3)
                if not data: break
                if len(data)!=160*120*3: raise RuntimeError('Incomplete video frame during analysis.')
                t=i*step; end=t+step
                if blue(np.frombuffer(data,dtype=np.uint8).reshape(120,160,3)):
                    if start is None: start=t
                elif start is not None:
                    if t-start>=.6: runs.append((start,t))
                    start=None
                if i%100==0: events.put(('status',f'Checking footage… {int(t//60)} min'))
                i+=1
            code=proc.wait()
            log.seek(0);details=log.read().decode(errors='replace')
            if code or details.strip() or not i:
                raise RuntimeError('Could not analyze recording: '+(details[-2000:] or 'No decoded video frames.'))
        if start is not None and end-start>=.6: runs.append((start,end))
    events.put(('status','Checking extended black screens and audio…'))
    runs.extend((max(0,a+.2),min(end,b-.2)) for a,b in silent_black_ranges(raw,exe))
    cuts=sorted(runs+[(max(0,a),min(end,b)) for a,b in pauses]); keep=[]; pos=0
    for a,b in cuts:
        if b<=pos: continue
        if a>pos: keep.append((pos,a))
        pos=max(pos,b)
    if end>pos: keep.append((pos,end))
    return keep

class NoUsableFootage(RuntimeError):
    """A readable recording contained only removed blank or paused footage."""

class UnreadableRecording(RuntimeError):
    """No usable decoded picture could be obtained."""

def record_detail(log,text):
    with log.open('a',encoding='utf-8') as f:f.write(str(text)+'\n')

def probe_tool(exe):
    name='ffprobe.exe' if os.name=='nt' else 'ffprobe'
    neighbor=Path(exe).with_name(name)
    return str(neighbor) if neighbor.is_file() else shutil.which('ffprobe')

def media_info(exe,path):
    probe=probe_tool(exe)
    if not probe:return None
    result=sp.run([probe,'-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,text=True,errors='replace',timeout=35,creationflags=FLAGS)
    if result.returncode:raise RuntimeError('Media could not be inspected: '+result.stderr[-1000:])
    return json.loads(result.stdout)

def seconds(value):
    try:
        n=float(value)
        return n if math.isfinite(n) and n>0 else None
    except (TypeError,ValueError):return None

def video_sample(exe,path,at=None):
    # Header-only MKV files can have a video stream and nonzero size but
    # contain no video packets at all. Require a real decoded frame.
    args=[exe,'-nostdin','-v','error']
    if at is not None:args+=['-ss',str(at)]
    args+=['-i',str(path),'-map','0:v:0','-an','-frames:v','1','-vf','scale=32:32','-pix_fmt','rgb24','-c:v','rawvideo','-threads:v','1','-f','rawvideo','pipe:1']
    try:
        result=sp.run(args,capture_output=True,timeout=60,creationflags=FLAGS)
    except (OSError,sp.TimeoutExpired) as e:
        raise UnreadableRecording(f'Picture could not be checked: {e}') from e
    if result.returncode or len(result.stdout)!=32*32*3:
        detail=result.stderr.decode(errors='replace')[-1000:]
        raise UnreadableRecording('No decodable video frame: '+detail)
    return True

def verify_saved(exe,path,expected=None):
    if not path.is_file() or path.stat().st_size==0:raise RuntimeError('Saved file is empty.')
    video_sample(exe,path)
    info=media_info(exe,path)
    if info is None:return None,False
    streams=info.get('streams',[])
    video=next((x for x in streams if x.get('codec_type')=='video'),None)
    if video is None or video.get('codec_name')!='h264':raise RuntimeError('Saved file has no H.264 picture.')
    duration=seconds(video.get('duration')) or seconds(info.get('format',{}).get('duration'))
    if not duration:raise RuntimeError('Saved video has no valid duration.')
    if expected and abs(duration-expected)>min(12,max(1.5,expected*.02)):
        raise RuntimeError(f'Saved video duration differs from the intended footage ({duration:.1f}s vs {expected:.1f}s).')
    if duration>3:video_sample(exe,path,max(0,duration-2))
    return duration,any(x.get('codec_type')=='audio' for x in streams)

def run_save(args,log):
    result=sp.run(args,creationflags=FLAGS,capture_output=True)
    detail=result.stderr.decode(errors='replace').strip()
    if detail:record_detail(log,detail[-12000:])
    if result.returncode:raise RuntimeError('FFmpeg could not save this video. See the recovery log.')
    return bool(detail)

def publish_recording(source,out):
    # Never replace an existing customer recording. The source is a fully
    # verified temporary file. A hard link avoids a second large copy.
    try:os.link(source,out)
    except FileExistsError:raise RuntimeError('A file with this name already exists. Choose a different name.')
    except OSError:
        created=False
        try:
            with out.open('xb') as dst:
                created=True
                with source.open('rb') as src:shutil.copyfileobj(src,dst,1024*1024)
            if out.stat().st_size!=source.stat().st_size:raise RuntimeError('Transferred file is incomplete.')
        except BaseException:
            if created:out.unlink(missing_ok=True)
            raise

SAVE_FILTER='bwdif=mode=send_frame:parity=auto:deint=interlaced,scale=trunc(iw*sar/2)*2:ih,setsar=1'
NORMAL_FILTER='scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30'

def encode_piece(exe,raw,out,log,span=None,normalize=False):
    args=[exe,'-nostdin','-v','error','-n']
    if span:args+=['-ss',str(span[0])]
    args+=['-i',str(raw),'-map','0:v:0','-map','0:a:0?']
    if span:args+=['-t',str(span[1]-span[0])]
    args+=['-vf',NORMAL_FILTER if normalize else SAVE_FILTER,'-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-b:a','256k','-ar','48000']
    if normalize:args+=['-ac','2']
    args+=['-movflags','+faststart',str(out)]
    errors=run_save(args,log)
    duration,has_audio=verify_saved(exe,out,span[1]-span[0] if span else None)
    try:
        source_info=media_info(exe,raw)
        if source_info and any(x.get('codec_type')=='audio' for x in source_info.get('streams',[])) and not has_audio:
            errors=True;record_detail(log,'Source audio was not present in the saved clip.')
    except Exception as exc:
        # A damaged or unfinished master can have recoverable frames even
        # when metadata inspection fails.
        errors=True;record_detail(log,f'Original metadata could not be checked: {exc}')
    return duration,has_audio,errors

def join_clips(exe,clips,out,work,log):
    # Only paths generated in our own work folder reach the concat list.
    listing=work/(uuid.uuid4().hex+'-join.txt')
    listing.write_text(''.join(f"file '{p.name}'\n" for p in clips),encoding='utf-8')
    expected=[]
    for p in clips:
        duration,_=verify_saved(exe,p)
        if duration:expected.append(duration)
    trouble=run_save([exe,'-nostdin','-v','error','-n','-f','concat','-safe','0','-i',str(listing),'-c','copy','-movflags','+faststart',str(out)],log)
    verify_saved(exe,out,sum(expected) if len(expected)==len(clips) else None)
    return trouble

def export(exe,raw,out,pauses,events,work,log,untrimmed=False):
    # Return warnings rather than discarding playable footage because an
    # optional cleanup stage failed. Preserve the source even after success.
    video_sample(exe,raw)
    warnings=[]
    keep=None
    if not untrimmed:
        try:keep=intervals(raw,pauses,events,exe)
        except Exception as exc:
            record_detail(log,f'{raw.name}: blank-screen analysis failed: {exc}')
            warnings.append('Blank-screen cleanup failed; footage was saved without cleanup (including any pauses).')
    if keep==[]:raise NoUsableFootage('Only blank or paused footage was found.')
    if keep is not None:
        try:
            clips=[];trouble=False
            for i,span in enumerate(keep):
                events.put(('status',f'Saving footage… {i+1} of {len(keep)}'))
                part=work/(uuid.uuid4().hex+'.mp4')
                _,_,problem=encode_piece(exe,raw,part,log,span)
                trouble|=problem;clips.append(part)
            if len(clips)==1:
                clips[0].rename(out);verify_saved(exe,out)
            else:trouble|=join_clips(exe,clips,out,work,log)
            if trouble:warnings.append('Some decoding or audio warnings occurred; review the saved footage.')
            return warnings
        except Exception as exc:
            record_detail(log,f'{raw.name}: trimmed export failed: {exc}')
            out.unlink(missing_ok=True)
            warnings.append('Trimmed export failed; footage was saved without cleanup (including any pauses).')
    events.put(('status','Saving available footage without cleanup…'))
    _,_,trouble=encode_piece(exe,raw,out,log)
    if trouble:warnings.append('Some decoding or audio warnings occurred; review the saved footage.')
    return warnings

def finalize_recording(exe,segments,out,events,untrimmed=False):
    """Recover all playable segments; never allow an empty reconnect file to
    block other recordings. Leave original segments and diagnostics intact."""
    recovery=out.parent/'OLL Recovery';recovery.mkdir(exist_ok=True)
    work=Path(tempfile.mkdtemp(prefix='save-',dir=recovery))
    log=work/'Recovery report.txt';warnings=[];outputs=[];blank=0;failed=0
    if untrimmed:warnings.append('Manual recovery: footage is untrimmed and may include pauses or blank screens.')
    if not probe_tool(exe):warnings.append('FFprobe is unavailable: duration and audio verification were limited.')
    record_detail(log,'Recording: '+str(out))
    for i,(raw,pauses) in enumerate(segments):
        events.put(('status',f'Checking recording segment {i+1} of {len(segments)}…'))
        target=work/(uuid.uuid4().hex+'.mp4')
        try:
            notes=export(exe,raw,target,pauses,events,work,log,untrimmed)
            for note in notes:
                if note not in warnings:warnings.append(note)
            outputs.append(target)
        except NoUsableFootage as exc:
            blank+=1;record_detail(log,f'{raw.name}: {exc}')
        except Exception as exc:
            failed+=1;record_detail(log,f'{raw.name}: not usable: {exc}')
            events.put(('status','One segment could not be read — checking remaining footage…'))
    if failed:warnings.append(f'{failed} capture segment(s) could not be saved. Review for missing footage.')
    if not outputs:
        raise RuntimeError(f'No playable footage could be saved. {failed} unreadable segment(s), {blank} blank/paused segment(s). Originals retained.\nDetails: {log}')
    final=work/'final.mp4'
    if len(outputs)==1:
        outputs[0].rename(final)
    else:
        normalized=[]
        # Standardize video and audio before concat, including silence for
        # segments with no audio stream (explicitly reported to the operator).
        for i,p in enumerate(outputs):
            events.put(('status',f'Joining recovered footage… {i+1} of {len(outputs)}'))
            n=work/(uuid.uuid4().hex+'.mp4')
            duration,has_audio=verify_saved(exe,p)
            try:
                if has_audio or duration is None:
                    _,_,trouble=encode_piece(exe,p,n,log,normalize=True)
                else:
                    trouble=run_save([exe,'-nostdin','-v','error','-n','-i',str(p),'-f','lavfi','-i','anullsrc=r=48000:cl=stereo','-map','0:v:0','-map','1:a:0','-t',str(duration),'-vf',NORMAL_FILTER,'-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-b:a','256k','-ar','48000','-ac','2',str(n)],log)
                    verify_saved(exe,n,duration)
                    if 'One recovered segment had no audio; silence was added for that segment.' not in warnings:warnings.append('One recovered segment had no audio; silence was added for that segment.')
                verify_saved(exe,n,duration)
                normalized.append(n)
                if trouble and 'Some decoding or audio warnings occurred; review the saved footage.' not in warnings:warnings.append('Some decoding or audio warnings occurred; review the saved footage.')
            except Exception as exc:
                record_detail(log,f'Joining segment {i+1} failed: {exc}')
                raise RuntimeError('Playable clips were recovered but could not be joined. Original captures and individual saved clips are retained.\nDetails: '+str(log)) from exc
        if join_clips(exe,normalized,final,work,log):warnings.append('The final join reported warnings; review the saved footage.')
    _,has_audio=verify_saved(exe,final)
    if probe_tool(exe) and not has_audio:warnings.append('The saved recording has no audio stream. Review the original capture.')
    publish_recording(final,out)
    # A successful publication must not be reported as a failed save merely
    # because writing a diagnostic report or cleaning temporary files fails.
    try:
        for warning in warnings:record_detail(log,warning)
        if warnings:
            report=recovery/(work.name+'-report.txt')
            shutil.copyfile(log,report)
        shutil.rmtree(work,ignore_errors=True)
    except OSError:
        warnings.append('Temporary recovery files were retained; the video was saved.')
    return warnings

def recover_recording(exe,source,raw,out,stop,events,pauses,started,reconnect_color=True):
    segments=[];interruptions=0;color_reconnects=0;attempt=0
    monitor=ColorReconnectMonitor(enabled=reconnect_color)
    while not stop.is_set():
        part=raw.with_name(f'{raw.stem}-{attempt:04d}.mkv');attempt+=1
        offset=time.monotonic()-started
        try:capture(exe,source,part,stop,events,monitor)
        except Exception as exc:
            if isinstance(exc,ColorReconnect):
                color_reconnects+=1
                if not stop.is_set():events.put(('reconnecting','Reopening capture card to restore color…'))
            else:
                interruptions+=1
                if not stop.is_set():events.put(('reconnecting','Reconnect capture card — unplug and plug it back in if needed. Retrying automatically…'))
            with open(raw.with_suffix('.interruptions.txt'),'a',encoding='utf-8') as log:
                log.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} — {exc}\n')
        if part.exists():
            segments.append((part,offset,time.monotonic()-started))
        if not stop.is_set():stop.wait(3)
    # Pauses can span multiple segments; recompute from final pause list
    # below using saved offsets rather than guessing during capture.
    if not segments:raise RuntimeError('No recording was captured. Check the capture card.')
    warnings=finalize_recording(exe,[(part,[(max(0,a-offset),min(end,b)-offset) for a,b in pauses if b>offset and a<end]) for part,offset,end in segments],out,events)
    if interruptions:warnings.insert(0,f'{interruptions} capture interruption(s). Review for missing footage.')
    if color_reconnects:warnings.insert(0,f'{color_reconnects} automatic color reconnect(s). Review the picture and possible brief recording gaps.')
    return warnings

def recovery_segments(selected):
    # Older OLL captures use a UUID and four (or more) digit segment index.
    # Choose a single original, then join only that exact recording session.
    selected=Path(selected)
    match=re.fullmatch(r'([0-9a-f]{32})-(\d{4,})\.mkv',selected.name,re.I)
    if not match:return [selected]
    pattern=re.compile(re.escape(match[1])+r'-(\d{4,})\.mkv',re.I)
    found=[]
    for p in selected.parent.iterdir():
        m=pattern.fullmatch(p.name)
        if m and p.is_file():found.append((int(m[1]),p))
    return [p for _,p in sorted(found)]
def obs_connect(password):
    import websocket, hashlib, base64
    ws=websocket.create_connection('ws://127.0.0.1:4455',timeout=5)
    try:
        hello=json.loads(ws.recv())['d']; ident={'rpcVersion':1,'eventSubscriptions':0}
        if 'authentication' in hello:
            auth=hello['authentication']; digest=lambda v:base64.b64encode(hashlib.sha256(v.encode()).digest()).decode()
            ident['authentication']=digest(digest(password+auth['salt'])+auth['challenge'])
        ws.send(json.dumps({'op':1,'d':ident}))
        if json.loads(ws.recv()).get('op')!=2:raise RuntimeError('OBS authentication failed')
        return ws
    except Exception:
        ws.close();raise

def obs_request(ws,kind,**data):
    rid=uuid.uuid4().hex;ws.send(json.dumps({'op':6,'d':{'requestType':kind,'requestId':rid,'requestData':data}}))
    while True:
        msg=json.loads(ws.recv()); d=msg.get('d',{})
        if msg.get('op')==7 and d.get('requestId')==rid:
            if not d['requestStatus']['result']:raise RuntimeError(kind+': '+d['requestStatus'].get('comment','OBS request failed'))
            return d.get('responseData',{})

def obs_frame(ws):
    import base64,io
    scene=obs_request(ws,'GetCurrentProgramScene')['currentProgramSceneName']
    image=obs_request(ws,'GetSourceScreenshot',sourceName=scene,imageFormat='jpg',imageWidth=480,imageHeight=270,imageCompressionQuality=70)['imageData']
    im=Image.open(io.BytesIO(base64.b64decode(image.split(',',1)[1]))).convert('RGB');im.thumbnail((480,270))
    canvas=Image.new('RGB',(480,270));canvas.paste(im,((480-im.width)//2,(270-im.height)//2));return canvas.tobytes()

def obs_record(exe,password,out,stop,events):
    ws=obs_connect(password); path=None; owned=False
    try:
        if obs_request(ws,'GetRecordStatus')['outputActive']:raise RuntimeError('Stop the existing OBS recording first.')
        obs_request(ws,'StartRecord');owned=True
        events.put(('status','OBS recording — monitor the capture in OBS if picture stalls.'))
        while not stop.wait(.5):
            try:
                status=obs_request(ws,'GetRecordStatus')
                if not status['outputActive']:
                    owned=False;break
                data=obs_frame(ws)
                if events.qsize()<4:events.put(('obs_preview',data))
            except Exception as exc:
                events.put(('status','OBS connection or preview interrupted — check OBS. '+str(exc)))
                ws.close()
                while not stop.wait(2):
                    try:ws=obs_connect(password);break
                    except Exception:pass
        if not owned:raise RuntimeError('OBS recording ended unexpectedly. Check OBS recording folder.')
        if not ws.connected:ws=obs_connect(password)
        if not obs_request(ws,'GetRecordStatus')['outputActive']:raise RuntimeError('OBS is no longer recording. Original file remains in OBS recording folder.')
        path=Path(obs_request(ws,'StopRecord')['outputPath']);owned=False
        if not path.is_file():raise RuntimeError('OBS recording not found: '+str(path))
        return finalize_recording(exe,[(path,[])],out,events)
    finally:
        ws.close()
        if owned:events.put(('status','Check OBS: recording may still be active. Original footage is retained.'))

from embedded import Embedded
class App(Embedded):
    def __init__(self, master):
        super().__init__(master); self.title('OLL Tape Digitizing'); self.geometry(f'{min(1000,self.winfo_screenwidth()-80)}x{min(650,self.winfo_screenheight()-110)}'); self.minsize(640,420); self.configure(bg=BG)
        try: self.cfg=json.loads(CFG.read_text())
        except Exception: self.cfg={}
        self.events=queue.Queue(); self.busy=False; self.paused=None; self.pauses=[]; self.stop=threading.Event(); self.exe=ffmpeg(); self.photo=None; self.recording=False; self.preview_stop=None; self.preview_thread=None; self.preview_generation=0; self.preview_detail="";self.idle_color_monitor=None;self.idle_color_key=None
        s=ttk.Style(self); s.theme_use('clam'); s.configure('TButton',background=FIELD,foreground=WHITE,padding=(12,9),font=('Segoe UI',12)); s.configure('Gold.TButton',background=GOLD,foreground=BG,font=('Segoe UI',15,'bold'),padding=(12,10)); s.map('Gold.TButton',background=[('disabled','#766343'),('active','#ffd078')]); s.map('TButton',background=[('disabled','#293344'),('active','#40516b')],foreground=[('disabled','#9ba9bd'),('active',WHITE),('!disabled',WHITE)]); s.map('Gold.TButton',foreground=[('disabled','#d1c6b2'),('!disabled',BG)]); s.configure('TEntry',fieldbackground=FIELD,foreground=WHITE,insertcolor=WHITE,padding=9); s.configure('TCombobox',padding=8)
        h=tk.Frame(self,bg=NAVY,padx=18,pady=6); h.pack(fill='x'); self.logo=tk.PhotoImage(file=str(ROOT/'logo.png')).subsample(2); self.iconphoto(True,self.logo); tk.Label(h,image=self.logo,bg=NAVY).pack(side='left'); t=tk.Frame(h,bg=NAVY); t.pack(side='left',padx=15); self.label(t,'OUR LEGACY LIVES',11,GOLD,NAVY).pack(anchor='w'); self.label(t,'Tape Digitizing',26,WHITE,NAVY).pack(anchor='w')
        body=tk.Frame(self,bg=BG,padx=16,pady=8); body.pack(fill='both',expand=True)
        top=tk.Frame(body,bg=PANEL,padx=12,pady=6); top.pack(fill='x'); self.folder=tk.StringVar(value=self.cfg.get('folder',str(Path.home()/'Videos'))); self.name=tk.StringVar(value=time.strftime('Tape %Y-%m-%d %H-%M')); self.label(top,'Recording name',13).grid(row=0,column=0,sticky='w'); ttk.Entry(top,textvariable=self.name,font=('Segoe UI',14)).grid(row=0,column=1,sticky='ew',padx=12); ttk.Button(top,text='Choose folder',command=self.choose).grid(row=1,column=0,sticky='w',pady=4); self.label(top,self.folder.get(),11,MUTED,textvariable=self.folder).grid(row=1,column=1,sticky='w',padx=12); top.columnconfigure(1,weight=1); ttk.Button(top,text='Open folder',command=self.open_folder).grid(row=1,column=2,sticky='e');self.recover_button=ttk.Button(top,text='Recover recording',command=self.recover_saved);self.recover_button.grid(row=0,column=2,sticky='e')
        self.preview_holder=tk.Frame(body,bg='black',height=80); self.preview_holder.pack_propagate(False); self.preview=tk.Label(self.preview_holder,bg='black',fg=WHITE,text='Connecting to capture card…',font=('Segoe UI',15)); self.preview.place(relwidth=1,relheight=1)
        self.status=tk.StringVar(value='Ready to digitize'); self.label(body,'',16,GOLD,BG,textvariable=self.status).pack(anchor='w'); self.clock=tk.StringVar(value=''); self.label(body,'',12,MUTED,BG,textvariable=self.clock).pack(anchor='w')
        bar=tk.Frame(body,bg=BG); bar.pack(fill='x',pady=10); self.start=ttk.Button(bar,text='Start Digitizing',style='Gold.TButton',command=self.begin); self.start.pack(side='left',fill='x',expand=True); self.pause=ttk.Button(bar,text='Pause',command=self.toggle,state='disabled'); self.pause.pack(side='left',padx=8); self.finish=ttk.Button(bar,text='Finish & Save',command=self.end,state='disabled'); self.finish.pack(side='left'); self.cancel_stop=ttk.Button(bar,text='Keep recording',command=self.cancel_auto,state='disabled');self.cancel_stop.pack(side='left',padx=6); self.settings=ttk.Button(bar,text='Setup',command=self.setup); self.settings.pack(side='right',padx=(8,0)); bar.pack_forget(); bar.pack(side='bottom',fill='x',pady=(6,0)); self.preview_holder.pack(fill='both',expand=True,pady=6); self.protocol('WM_DELETE_WINDOW',self.close); self.after(33,self.poll); self.after(300,self.restart_preview)
    def label(self,p,text,size=12,fg=WHITE,bg=PANEL,**kw): return tk.Label(p,text=text,font=('Segoe UI',size),fg=fg,bg=bg,**kw)
    def stop_preview(self):
        self.preview_generation+=1
        if self.preview_stop: self.preview_stop.set()
        if self.preview_thread and self.preview_thread.is_alive(): self.preview_thread.join(timeout=5)
        return not (self.preview_thread and self.preview_thread.is_alive())
    def restart_preview(self):
        if self.busy:return
        if not self.stop_preview():
            self.status.set('Reconnecting picture…');self.after(2000,self.restart_preview);return
        if self.cfg.get('engine')=='obs':
            self.preview.config(image='',text='OBS engine — preview in OBS until recording starts');self.status.set('Ready — configure capture scene in OBS');return
        if not self.exe or not self.cfg.get('video'):
            self.preview.config(image='',text='Connect your capture card, then choose Setup');self.status.set('Waiting for equipment');return
        self.preview.config(image='',text='Connecting to capture card…');self.status.set('Connecting…')
        stop=threading.Event();self.preview_stop=stop;generation=self.preview_generation
        source=source_name(self.cfg['video']);exe=self.exe
        enabled=self.cfg.get('reconnect_color',True) is not False
        key=(source,enabled)
        if self.idle_color_monitor is None or key!=self.idle_color_key:
            self.idle_color_monitor=ColorReconnectMonitor(enabled=enabled);self.idle_color_key=key
        monitor=self.idle_color_monitor;monitor.new_stream()
        def run():
            proc=None
            try:
                import tempfile
                with tempfile.TemporaryFile() as log:
                    proc=sp.Popen([exe,'-hide_banner','-loglevel','warning',*(['-f','dshow','-rtbufsize','128M','-i',source] if sys.platform!='darwin' else capture_input(source,'128M')),'-an','-vf','fps=25,scale=480:270:force_original_aspect_ratio=decrease,pad=480:270:(ow-iw)/2:(oh-ih)/2','-pix_fmt','rgb24','-f','rawvideo','pipe:1'],stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=log,creationflags=FLAGS)
                    last_frame=[time.monotonic()]
                    def watch():
                        while not stop.wait(.5) and proc.poll() is None:
                            if time.monotonic()-last_frame[0]>30:break
                        if proc.poll() is None:proc.kill()
                    threading.Thread(target=watch,daemon=True).start()
                    while not stop.is_set():
                        data=proc.stdout.read(480*270*3)
                        if len(data)!=480*270*3:break
                        last_frame[0]=time.monotonic()
                        if not stop.is_set() and monitor.observe(np.frombuffer(data,dtype=np.uint8).reshape(270,480,3),last_frame[0]):
                            # Finish this preview process before scheduling a new
                            # connection. The monitor latch survives the restart.
                            self.events.put(('idle_color_reconnect',generation));stop.set();break
                        if self.events.qsize()<4:self.events.put(('idle_preview',(generation,data)))
                    if not stop.is_set():
                        log.seek(0);detail=log.read().decode(errors='replace')[-2500:];self.events.put(('preview_error',(generation,detail)))
            except Exception as e:
                if not stop.is_set():self.events.put(('preview_error',(generation,str(e))))
            finally:
                stop.set()
                if proc is not None:
                    if proc.poll() is None:proc.kill()
                    proc.wait()
                    if proc.stdout is not None:proc.stdout.close()
        self.preview_thread=threading.Thread(target=run,daemon=True);self.preview_thread.start()
    def open_folder(self):
        try:
            p=Path(self.folder.get()); p.mkdir(parents=True,exist_ok=True)
            if os.name=='nt':os.startfile(str(p))
            else:sp.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(p)])
        except Exception as e: messagebox.showerror('Cannot open folder',str(e))
    def choose(self):
        if self.busy:return
        p=filedialog.askdirectory(initialdir=self.folder.get());
        if p:self.folder.set(p); self.savecfg()
    def savecfg(self):
        self.cfg['folder']=self.folder.get(); CFG.write_text(json.dumps(self.cfg))
    def setup(self):
        if self.busy:return
        if not self.exe: messagebox.showerror('Setup needed','Install FFmpeg using the installation script, then reopen the app.'); return
        if not self.stop_preview():
            messagebox.showinfo('Capture card','Please wait for the preview to disconnect, then try again.');return
        w=tk.Toplevel(self); w.title('Capture card setup'); w.configure(bg=PANEL); w.geometry('650x620'); w.transient(self); w.grab_set()
        vs=tk.StringVar(value=self.cfg.get('video','')); aus=tk.StringVar(value=self.cfg.get('audio','')); boxes=[]
        for label,var in [('Picture source',vs),('Sound source',aus)]:
            self.label(w,label).pack(anchor='w',padx=16,pady=(12,2)); box=ttk.Combobox(w,textvariable=var,state='readonly');box.pack(fill='x',padx=16);boxes.append(box)
        engine=tk.StringVar(value=self.cfg.get('engine','ffmpeg')); self.label(w,'Recording engine').pack(anchor='w',padx=16); ttk.Combobox(w,textvariable=engine,values=['ffmpeg','obs'],state='readonly').pack(fill='x',padx=16)
        password=tk.StringVar(value=getattr(self,'obs_password','')); self.label(w,'OBS WebSocket password (session only)').pack(anchor='w',padx=16); ttk.Entry(w,textvariable=password,show='*').pack(fill='x',padx=16)
        reconnect_color=tk.BooleanVar(value=self.cfg.get('reconnect_color',True) is not False)
        ttk.Checkbutton(w,text='Reconnect if picture loses color (FFmpeg only)',variable=reconnect_color).pack(anchor='w',padx=16,pady=(12,4))
        self.label(w,'Turn off for intentionally black-and-white tapes.',11,MUTED).pack(anchor='w',padx=16)
        status=tk.StringVar();self.label(w,'',11,MUTED,textvariable=status,wraplength=600).pack(padx=16,pady=10)
        def refresh():
            try:v,a=devices(self.exe)
            except Exception as e:status.set('Device scan failed: '+str(e));return
            for box,var,values in zip(boxes,(vs,aus),(v,a)):
                box.config(values=values)
                if var.get() not in values:var.set(values[0] if len(values)==1 else '')
            status.set(f'Found {len(v)} picture and {len(a)} sound devices. Select your capture card. Close OBS if devices are missing.')
        def close():w.destroy();self.restart_preview()
        def save():
            if engine.get()!='obs' and (not vs.get() or not aus.get()):status.set('Select both picture and sound sources before saving.');return
            self.obs_password=password.get();self.cfg.update(video=vs.get(),audio=aus.get(),engine=engine.get(),reconnect_color=reconnect_color.get());self.idle_color_monitor=None;self.savecfg();close()
        bar=tk.Frame(w,bg=PANEL);bar.pack(pady=8);ttk.Button(bar,text='Refresh devices',command=refresh).pack(side='left',padx=6);ttk.Button(bar,text='Save setup',command=save).pack(side='left',padx=6)
        def details():
            messagebox.showinfo('Capture diagnostics',self.preview_detail or 'No preview error has been recorded yet.',parent=w)
        ttk.Button(w,text='View capture error',command=details).pack(pady=5)
        w.protocol('WM_DELETE_WINDOW',close);refresh()
    def begin(self):
        obs=self.cfg.get('engine')=='obs'
        if not self.exe or (not obs and (not self.cfg.get('video') or not self.cfg.get('audio'))):self.setup();return
        if obs:
            from tkinter import simpledialog
            password=simpledialog.askstring('OBS connection','OBS WebSocket password:',show='*',initialvalue=getattr(self,'obs_password',''),parent=self)
            if password is None:return
            self.obs_password=password
        name=self.name.get().strip(); folder=Path(self.folder.get())
        if not name or re.search(r'[<>:"/\\|?*]',name) or name.endswith(('.', ' ')):messagebox.showerror('Recording name','Enter a simple recording name.');return
        out=folder/(name+'.mp4')
        try:
            folder.mkdir(parents=True,exist_ok=True)
            if out.exists():raise ValueError('That recording already exists. Choose another name.')
            if shutil.disk_usage(folder).free<2*1024**3:raise ValueError('Not enough free space. Choose another folder.')
            recovery=folder/'OLL Recovery';recovery.mkdir(exist_ok=True);raw=recovery/(uuid.uuid4().hex+'.mkv');self.savecfg()
            if not obs:
                raw.with_suffix('.recording.json').write_text(json.dumps({'name':name,'started':time.strftime('%Y-%m-%d %H:%M:%S')}),encoding='utf-8')
        except Exception as e:messagebox.showerror('Cannot start',str(e));return
        if not self.stop_preview():messagebox.showerror('Camera busy','Wait a moment and try again.');return
        self.blank_since=None;self.seen_picture=False;self.auto_cancelled=False;self.busy=True;self.recording=True;self.stop.clear();self.pauses=[];self.paused=None;self.started=time.monotonic();self.start.config(state='disabled');self.settings.config(state='disabled');self.recover_button.config(state='disabled');self.pause.config(state='normal');self.finish.config(state='normal');self.status.set('Waiting for picture…');source=source_name(self.cfg.get('video',''),self.cfg.get('audio',''));
        if obs:self.pause.config(state='disabled');self.status.set('Connecting to OBS…')
        def work():
            try:
                if obs:warnings=obs_record(self.exe,self.obs_password,out,self.stop,self.events)
                else:warnings=recover_recording(self.exe,source,raw,out,self.stop,self.events,self.pauses,self.started,self.cfg.get('reconnect_color',True) is not False)
                self.save_result(out,warnings)
            except Exception as e:self.events.put(('error',str(e)+'\nRecovery location: '+str(raw.parent)))
        threading.Thread(target=work,daemon=True).start()
    def save_result(self,out,warnings):
        if warnings:
            self.events.put(('review',str(out)+'\n\nSaved — please review the recording.\n'+'\n'.join(warnings)+'\nOriginal recordings are retained.'))
        else:self.events.put(('done',str(out)))
    def recover_saved(self):
        if self.busy:return
        if not self.exe:messagebox.showerror('Recovery','Install FFmpeg before recovering recordings.');return
        folder=Path(self.folder.get());recovery=folder/'OLL Recovery'
        selected=filedialog.askopenfilename(title='Choose an original recording segment',initialdir=str(recovery if recovery.is_dir() else folder),filetypes=[('Original recordings','*.mkv *.mp4 *.mov'),('All files','*.*')],parent=self)
        if not selected:return
        clips=recovery_segments(Path(selected))
        from tkinter import simpledialog
        suggested=self.name.get()
        match=re.fullmatch(r'([0-9a-f]{32})-\d{4,}\.mkv',Path(selected).name,re.I)
        if match:
            try:
                metadata=json.loads((Path(selected).parent/(match[1]+'.recording.json')).read_text(encoding='utf-8'))
                if isinstance(metadata.get('name'),str):suggested=metadata['name']
            except (OSError,ValueError):pass
        name=simpledialog.askstring('Recover recording',f'{len(clips)} segment(s) found. Enter the name for the recovered video. Blank screens and pauses will be retained.',initialvalue=suggested,parent=self)
        if name is None:return
        name=name.strip()
        if name.lower().endswith('.mp4'):name=name[:-4].rstrip()
        if not name or re.search(r'[<>:"/\\|?*]',name) or name.endswith(('.', ' ')):
            messagebox.showerror('Recording name','Enter a valid recording name.');return
        out=folder/(name+'.mp4')
        if out.exists():messagebox.showerror('Recording exists','Choose a different recording name.');return
        if not self.stop_preview():messagebox.showerror('Camera busy','Wait a moment, then try again.');return
        self.busy=True;self.recording=False;self.start.config(state='disabled');self.settings.config(state='disabled');self.recover_button.config(state='disabled');self.status.set('Recovering original recording…')
        def work():
            try:self.save_result(out,finalize_recording(self.exe,[(p,[]) for p in clips],out,self.events,untrimmed=True))
            except Exception as exc:self.events.put(('error',str(exc)+'\nOriginal recording kept in '+str(Path(selected).parent)))
        threading.Thread(target=work,daemon=True).start()
    def cancel_auto(self):
        self.auto_cancelled=True;self.blank_since=None;self.cancel_stop.config(state='disabled');self.status.set('Automatic stop disabled for this recording')
    def toggle(self):
        self.blank_since=None
        if self.paused is None:self.paused=time.monotonic()-self.started;self.pause.config(text='Resume');self.status.set('Paused — this section will be skipped')
        else:self.pauses.append((self.paused,time.monotonic()-self.started));self.paused=None;self.pause.config(text='Pause')
    def end(self):
        if self.paused is not None:self.toggle()
        self.recording=False;self.cancel_stop.config(state='disabled');self.stop.set();self.pause.config(state='disabled');self.finish.config(state='disabled');self.status.set('Finishing — please wait…')
    def poll(self):
        try:
            while True:
                k,v=self.events.get_nowait()
                if k=='preview_error':
                    generation,detail=v
                    if generation==self.preview_generation and not self.busy:
                        self.preview_detail=detail or 'No video frames received within 30 seconds. FFmpeg returned no error text.';self.status.set('Picture unavailable — Setup → View capture error');self.preview.config(image='',text='Waiting for picture — retrying…');self.after(3000,lambda g=generation: self.restart_preview() if g==self.preview_generation and not self.busy else None)
                if k=='idle_color_reconnect':
                    if v==self.preview_generation and not self.busy:
                        self.status.set('Color loss detected — reconnecting capture card…')
                        self.preview.config(image='',text='Restoring picture color…')
                        self.after(2000,lambda g=v:self.restart_preview() if g==self.preview_generation and not self.busy else None)
                if k=='idle_preview':
                    generation,data=v
                    if generation!=self.preview_generation or self.busy:continue
                    im=Image.frombytes('RGB',(480,270),data);im.thumbnail((max(1,self.preview.winfo_width()-4),max(1,self.preview.winfo_height()-4)));self.photo=ImageTk.PhotoImage(im);self.preview.config(image=self.photo,text='');self.status.set('Waiting for tape footage' if blue(np.asarray(Image.frombytes('RGB',(480,270),data))[:,60:420]) else 'Ready to digitize')
                if k=='obs_preview':
                    im=Image.frombytes('RGB',(480,270),v);im.thumbnail((max(1,self.preview.winfo_width()-4),max(1,self.preview.winfo_height()-4)));self.photo=ImageTk.PhotoImage(im);self.preview.config(image=self.photo,text='')
                if k=='preview':
                    data,blank,now,gap=v; im=Image.frombytes('RGB',(480,270),data); im.thumbnail((max(1,self.preview.winfo_width()-4),max(1,self.preview.winfo_height()-4)));self.photo=ImageTk.PhotoImage(im);self.preview.config(image=self.photo,text='')
                    if self.recording and self.paused is None:
                        if not blank:
                            self.seen_picture=True;self.blank_since=None;self.cancel_stop.config(state='disabled');self.status.set('Digitizing footage…')
                        elif self.seen_picture and not self.auto_cancelled:
                            if self.blank_since is None or gap>2:self.blank_since=now
                            remaining=max(0,AUTO_STOP_SECONDS-(now-self.blank_since))
                            self.cancel_stop.config(state='normal');self.status.set('Blue screen — auto-stop in '+time.strftime('%M:%S',time.gmtime(remaining)))
                            if remaining<=0:self.end()
                        else:self.status.set('Blue screen — still recording')
                elif k=='reconnecting':
                    self.blank_since=None;self.cancel_stop.config(state='disabled');self.status.set(v);self.preview.config(image='',text='Waiting for capture card…')
                elif k=='status':
                    if v.startswith('Picture delayed'):self.blank_since=None
                    self.status.set(v)
                elif k in ('done','review','error'):
                    self.busy=False;self.recording=False;self.start.config(state='normal');self.settings.config(state='normal');self.recover_button.config(state='normal');self.pause.config(state='disabled',text='Pause');self.finish.config(state='disabled');self.status.set('Saved successfully' if k=='done' else 'Saved — please review' if k=='review' else 'Recording needs attention');(messagebox.showinfo if k=='done' else messagebox.showwarning if k=='review' else messagebox.showerror)('Tape Digitizing',v)
                    if k in ('done','review'):self.name.set('')
                    self.idle_color_monitor=None;self.restart_preview()
        except queue.Empty:pass
        if self.busy and self.recording:self.clock.set('Elapsed: '+time.strftime('%H:%M:%S',time.gmtime(time.monotonic()-self.started)))
        self.after(33,self.poll)
    def close(self):
        if self.busy:messagebox.showinfo('Recording in progress','Finish and save the recording before closing.');return
        self.stop_preview();self.destroy()
