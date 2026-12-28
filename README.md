# OLL Digitizing Suite

A simple tape and disc digitizing application for Our Legacy Lives. Designed for everyday operation with minimal technical settings.

## Features

- **Digitize a Tape:** live preview, picture and sound capture, pause/resume and manual Finish & Save (no automatic stopping).
- **Digitize a Disc:** DVD and video CD export to MP4, audio CD extraction to 320 kbps MP3, and copying data/photo discs. Kodak PCD files are preserved rather than converted.
- **Updates:** signed application releases delivered through GitHub, with notifications and installation deferred until the home screen.

Standalone compression and denoising are not included. **Process Videos** removes detected blank screens from existing recordings without modifying originals.

## Installation (administrator)

Download and extract the full installation ZIP supplied by your administrator into a writable local folder. Do not run from inside the ZIP. The `release.zip` attached to an automatic update is **not** a complete installer.

### Windows

1. Install [Python](https://www.python.org/downloads/windows/) 3.12 or 3.13 (64-bit recommended), including the Python launcher.
2. Run `Install tools.bat`. This installs Python dependencies, attempts to install FFmpeg using winget, and downloads the official HandBrakeCLI ZIP for your Windows architecture into `bin/` automatically.
3. If FFmpeg is not available, download the [Windows Essentials build](https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip). Copy `ffmpeg.exe` and `ffprobe.exe` into `bin/`.
4. If HandBrakeCLI setup fails, check your internet connection and rerun setup. A working local copy is reused. As a fallback, download the matching [HandBrakeCLI](https://handbrake.fr/downloads2.php) ZIP and place `HandBrakeCLI.exe` in `bin/`.
5. Double-click **OLL Digitizing Suite** on your desktop (or `Start.bat`).

No Cygwin, CDRTools or PyAV is required. The external executables are not bundled.

### macOS (Intel and Apple Silicon; compatibility preview)

1. Extract the full installation ZIP.
2. Double-click `Install tools.command`. It installs Homebrew if missing, Python 3.12, Tk, FFmpeg, HandBrake and Python dependencies. Internet access, a password and approval of developer tools may be required.
3. Double-click **OLL Digitizing Suite** on your desktop (or `Start.command`).

If a script cannot be executed, inspect it first and run it in Terminal using `bash` followed by its quoted path. Allow camera and microphone access in System Settings for the application/Terminal as appropriate. If HandBrakeCLI is unavailable after setup, install the matching CLI from the official HandBrake downloads page and make it available on PATH.

## Everyday operation

Open the desktop shortcut and choose one of the three large tiles. Setup creates a per-user Windows shortcut (`.lnk`) or macOS launcher (`.app`) with the original logo. Keep the installation folder in a permanent location; if moved, rerun setup to recreate the shortcut. Existing stations can run `create_shortcut.py` using their installed Python to add the shortcut without reinstalling dependencies. `logo.ico`, `logo.icns` and `create_shortcut.py` are setup assets and excluded from automatic application updates.

### Tapes

Connect the capture card and tape player. On first use, have an administrator select the picture and sound devices in Setup. Check the live preview, choose the destination/name if needed, play the tape and start recording. Use Finish & Save when done. Do not disconnect the equipment during recording. Blank screens never stop recording; press Finish & Save manually.

### Discs

Insert a disc, select Digitize a Disc, enter a name and press Start Digitizing. Multi-track audio CDs default to separate MP3 tracks inside a folder named after the disc. You can edit individual track names before ripping, or choose one combined audio file. A single track or merged recording exports as one named MP3 directly into the chosen destination. DVDs and data discs with multiple exportable files save in a named folder; single-file exports need no extra folder. Data discs automatically skip likely software and website clutter, with an Include all data-disc files option in Setup. Existing folders/files are never overwritten; a repeated name receives a numbered suffix. For DVDs, wait for the “DVD copied • remove it and insert the next” message before ejecting. The MP4 conversion continues in the background. For audio CDs and other data discs, wait for the entire operation to finish. The source disc is accessed read-only. Open saved files to find the output.

Default destination is `Videos/OLL Digitizing` on Windows and `Movies/OLL Digitizing` on Mac; tapes normally go in a `Tapes` subfolder.

## Central updates (administrator only)

Repository: https://github.com/ourlegacylives/oll-digitizing-suite

The updater checks the latest published GitHub Release, not commits or repository ZIP downloads. It checks at startup and every 30 minutes, or via Updates. A verified update is downloaded in the background; installation waits until Home and gives a ten-second notice. Offline stations check again later. There is no remote wake or device status dashboard.

### One-time enrollment

Install tools on the administrator computer. In the suite folder, run one of the following commands (choose the appropriate OS):

```powershell
py -3 publish.py init "$HOME/oll-private.key"
```

```bash
.venv/bin/python publish.py init ~/oll-private.key
```

This creates a private signing key outside the application and writes its public key to `update-config.json`. Back up the private key securely. Never upload it to GitHub or distribute it to stations. If you already initialized a key, reuse that key and its matching configuration; do not initialize again.

Distribute the full installation with the configured `update-config.json` to all eight stations. Always use the Start launcher. The unconfigured distribution does not download updates until a public key is configured.

### Publish an application update

Make and test changes on the administrator copy. Choose a new, increasing three-part version number (example: 2.0.3).

```powershell
py -3 publish.py release 2.0.3 "$HOME/oll-private.key" release-output
```

```bash
.venv/bin/python publish.py release 2.0.3 ~/oll-private.key release-output
```

On [GitHub Releases](https://github.com/ourlegacylives/oll-digitizing-suite/releases), create tag `v2.0.3`, attach both generated files (`release.zip` and `manifest.json`), and publish as latest. The tag must match the version used in the command. Never overwrite an existing release. Test on a spare station before deploying broadly.

### What automatic updates include

The publisher and updater enforce the same exact allowlist:

`suite.py`, `tape_digitizer.py`, `disc_ripper.py`, `native_cd.py`, `embedded.py`, `logo.png`, `updater.py`, `version.txt`.

All other files are excluded, including README files, documentation, installation scripts, launchers, requirements, administrator utilities, update configuration, signing keys, external binaries, recordings and local settings. Editing documentation on GitHub does not trigger an update. Do not publish a new application release solely for documentation changes. Changes to dependencies or launchers require separate administrator maintenance.

The launcher retains previous files and can roll back if the updated UI fails to start. This does not protect against every later runtime bug. For manual recovery, close the app, temporarily disable the feed in `update-config.json` and remove `.updates/active` to return to the original installed version.

## Troubleshooting

| Problem | Action |
| --- | --- |
| App will not open | Run the installation script again and read the error in the terminal. |
| FFmpeg or HandBrake missing | Verify the correct OS binaries are installed and available in `bin/` or PATH. |
| No tape picture or sound | Check cables, permissions and selected capture devices in Setup. |
| Disc cannot be read | Check the disc and drive; test with a known readable disc. |
| Update unavailable | Check internet, public key configuration and latest release assets. |

## Known limitations

Physical Windows CD extraction and audio byte order, Mac capture and disc hardware, and automatic restarts on physical stations have not been fully validated. Mac tape capture requests 30 fps; some devices may need a different mode. Mac audio CD extraction requires mounted AIFF tracks. Failed audio reads may retain incomplete files. Test representative media and verify recordings before using the suite for irreplaceable material.

### Admin Console setup
On each new installation, select Open Admin Console and enter your organization’s HTTPS website address. The address is stored in admin-console.json in the installation root, outside signed update payloads. Use Change address to edit it later. The console opens in the default browser.

### Blank-screen cleanup
Open Process Videos, choose a source folder and select Start processing. Optionally include subfolders (the output mirrors their paths inside Processed), or recheck previously scanned files. The batch progress and current-file progress advance as footage is scanned and exported. Stop batch cancels the active FFmpeg job and retains the originals. Unreadable files and stalled FFmpeg jobs are logged and skipped instead of presenting popups. Files with no detected blank screens stay in their original location. Processed MP4 outputs are checked for a readable video stream, audio when present, and expected duration before being finalized.

Processing and tape export remove extended near-black sections only when at least 10 seconds are also silent (below -45 dB), or when no audio track exists. Short black transitions and audible black sections are retained. Tape recording never stops based on blank-screen detection. Processing uses a new completion log so older files can be checked again; existing outputs are not overwritten.

## Client integration (local phase)
Deploy the matching Client Management update first. Open Admin Console uses the fixed production URL. Select client in Tape or Disc, sign in with existing staff credentials, choose a format and use the generated unique name. Select again for each recording. Manual naming remains available. Station setup is local, not an authorization mechanism. Admin stations can select an existing NAS root and optionally save directly to an existing mapped folder. Other stations save under Videos (Movies on Mac)/OLL Digitizing. No automatic transfer or cloud upload is implemented yet. Do not remove local files. Credentials are not saved; session cookies are held in memory.

## Experimental OBS recording engine
Install OBS Studio 28 or newer. In OBS configure a scene containing the capture card and its audio, verify picture and sound, set recording format to MKV and choose a local recording folder with sufficient space. Enable Tools > WebSocket Server Settings, port 4455, authentication enabled. Keep OBS running. Install the updated OLL dependencies (run Install tools or reinstall). In OLL Tape Setup choose obs, save, then Start Digitizing and enter the OBS WebSocket password. Finish & Save stops OBS and runs existing blank-screen cleanup to the selected OLL destination. Original OBS recordings remain in its recording folder. Do not start or stop recordings independently in OBS while OLL controls it. The OBS mode does not implement automatic tape stopping, pause, USB reset or capture-segment recovery; it retries the control connection only. Preview screenshots during recording are not proof of incoming capture frames. For direct capture, select ffmpeg in Setup and close OBS. Test on one station first.

## Validation
Run `python -m unittest discover -s tests -v` from the project folder to test disc-folder naming, collision/cancellation handling, FFmpeg progress timeout and synthetic blank-screen processing (FFmpeg and FFprobe must be installed for media tests). Tests and README are excluded from signed updates.

### Windows audio CD read recovery (v2.0.23)

A Windows I/O device error (WinError 1117) indicates the drive or read
operation could not complete. A dirty or damaged disc, a drive or USB
connection issue, or a drive that struggles with larger raw audio reads
may cause this. The native audio reader now retries smaller sector blocks
and finally individual sectors. It never inserts silence or silently
skips missing audio. Cancel remains available between read attempts;
a synchronous Windows drive call may take time to return.

If recovery fails in Separate tracks mode, the app attempts subsequent
tracks and keeps verified complete MP3s in the local recovery folder,
under Verified, with the selected names. No partial album is silently
published to the chosen output directory. Click Open output after an
error to inspect the recovery folder. A merged album stops on the first
unrecoverable track rather than publishing a truncated recording.

If a CD still fails, clean it from the center outward with a soft cloth,
reinsert it, and try a known-good disc. If multiple discs fail, try a
different optical drive or USB port/cable. For a single failing disc,
a different drive may recover more audio. The simulator tests verify
byte-for-byte recovery and permanent-failure detection, but a real
Windows optical drive must be used to validate hardware behavior.

### DVD title recovery and disc folders (v2.0.24)

- A DVD with more than one successfully verified title is exported as a
  folder named after the File name field, with Title 01.mp4, Title 02.mp4,
  etc. (actual title numbers are retained). Single-title DVDs and single
  video files use the entered name directly in the destination.
- Discs containing multiple exportable files are
  exported into one named folder. Data files keep their original names,
  extensions and (for multi-file exports) directory structure; supported video files are converted
  to MP4, keeping their original stems inside the folder. Audio files on
  data discs are copied as data, not combined as CD tracks. Actual audio
  CDs retain the separate-tracks or merged-MP3 workflow.
- Existing files/folders are never overwritten. If a same-named folder
  already exists, a numbered folder is created. If a destination copy
  fails or is cancelled, verified local copies remain available; partial
  destination output from that operation is rolled back when possible.
- DVD titles are checked using the MP4 video stream duration rather than
  only the container duration, plus chapter markers for modest inconsistent
  title metadata, and a decoded sample near the end. A substantial or
  unsupported mismatch remains an error. FFprobe must be available.
- DVD encoding uses the verified fastest available H.264 encoder
  (v2.0.30), with a software fallback. If software verification fails, the
  app tries HandBrake's alternate DVD reader at most once per title, after
  checking that it reports the same title. All scanning and retries run
  on the temporary local DVD copy.
- An unrecoverable DVD title no longer prevents attempting the other
  titles. If any title fails, the disc is not marked complete or exported
  into the final destination. Click Open output to inspect the recovery
  folder: Verified contains completed items, Attempts contains failed
  encodes and logs, and DVD recovery report.txt lists failed titles.
  Review before delivery. Physically unreadable DVDs or incorrect title
  metadata may still need manual intervention or a different optical drive.

The regression suite uses synthetic MP4 files and simulated DVD reader
failures. Actual HandBrake/Windows optical-drive behavior must be tested
on a ripping station.

### Tape save and recovery (v2.0.25)

Finish & Save checks each MKV capture segment for an actual decoded picture.
Empty, header-only or unreadable reconnect segments no longer block other
playable segments. If blue/black cleanup or trimmed encoding fails, the
app attempts to save the available video without those edits (including
paused sections). Where multiple recoverable clips exist, it normalizes
the formats and joins them. Output is checked for a playable video frame,
duration and audio when FFprobe is installed. Missing audio or unreadable
segments are reported; an empty or entirely unreadable capture is not
reported as successful. If joining fails, the individually encoded clips
and original recordings are retained for review.

A successful recovery with any warning displays **Saved — please review**.
Check the footage for missing sections, blank screens or audio issues
before delivery. The original MKV captures are kept in OLL Recovery.
The folder also holds recovery reports and, when a final save fails,
intermediate recoverable clips and diagnostics.

To recover a previously failed recording:

1. Open Tape Digitizing on the computer where it was captured.
2. Choose the original destination folder and click **Recover recording**.
3. Select one original MKV from OLL Recovery, using the file modification
   time to identify the failed tape. OLL automatically gathers other
   same-session UUID-numbered MKVs in order; it does not join files from
   different recordings. The new version also stores the recording name
   in a small JSON file for future recovery.
4. Choose the recovered MP4's filename. Manual recovery preserves all
   playable footage without blank-screen or pause removal. Existing
   recordings are never overwritten.

This is a salvage mechanism, not a guarantee that missing frames can be
reconstructed. If no original segment contains decodable video, the
tape needs to be captured again. Test on one capture station before
deploying to all stations. Synthetic FFmpeg tests exercise header-only
segments, cleanup failure, partial recovery, and multi-segment joining.

### Automatic color reconnect (v2.0.26)

Direct FFmpeg capture now monitors the actual picture for sustained loss of
color, both during idle preview and while digitizing. After eight seconds
of active, nearly monochrome picture, OLL closes the current FFmpeg
recording segment cleanly, releases the capture device, and reopens the
configured video and audio sources. Captured segments are retained and
joined by Finish & Save. This is a software reconnect, not a USB power
cycle or a guarantee that a faulty capture card will restore color.

Uniform blue, black, white and low-detail fields are ignored. The detector
allows one reconnect while the picture remains monochrome, waits for at
least five seconds of genuine color and a 30-second retry cooldown before
rearming, and caps color-triggered reconnects at three per recording
(or idle preview session). These safeguards prevent endless reconnects
on real black-and-white footage. Setup has a **Reconnect if picture loses
color (FFmpeg only)** checkbox, enabled by default; turn it off for
intentionally black-and-white tapes. OBS mode is unchanged.

A color reconnect may produce a brief gap while the card reopens.
The final save warns the operator to review the recording. No original
capture segments are deleted. Existing capture-stall recovery and tape
save recovery remain active. Tests simulate color loss, genuine monochrome,
blank screens, repeated retries, and graceful capture interruption; test
the feature on an actual capture station before rolling out to all PCs.


### Single-file exports and data-disc cleanup (v2.0.28)

- A single DVD title, video, or audio CD output (including a merged MP3)
  saves directly in the chosen destination using the entered name. A
  single non-video data file saves there under its original filename.
- Multiple exportable files are grouped inside one uniquely named disc
  folder, preserving data-disc filenames and subdirectories and keeping
  the individual DVD titles or chosen CD track names. The folder decision
  counts exported files, not the number of files found on the disc.
- Data-disc scanning normally keeps recognized photos, video, audio, and
  common standalone documents, such as PDF, Word, Excel, PowerPoint, and
  text files. It skips unsupported/ancillary formats (including PSD,
  HTML, DLL, EXE, CSS, and JavaScript), known system files, and obvious UI
  graphics inside companion HTML resource folders. Recognized personal
  media in those folders is otherwise retained.
- Filtering is a heuristic, not a guarantee of relevance. Setup >
  Include all data-disc files (advanced) disables the filter for unusual
  discs. It defaults to off when the disc digitizer opens. The scan and
  completed-export messages show the skipped count. When only filtered
  files remain, the app explains how to enable the override rather than
  reporting a successful export. The original disc is never modified.
- All existing read verification, recovery, unique naming, and cancellation
  safeguards remain in place. Open output opens the disc folder for grouped
  exports or the containing destination folder for a single file. Prior
  DVD/CD recovery, tape save recovery, and color reconnect are unchanged.


### DVD read-once workflow (v2.0.29)

- DVD jobs first copy the DVD-Video files into temporary local storage.
  The DVD drive is read sequentially; HandBrake title scans, encodes,
  alternate-reader retries, and live preview samples all use that local
  copy, rather than seeking or restarting the physical disc.
- The app waits for any pending drive detection before reading the DVD.
  Automatic pre-rip previews are disabled for DVDs; Setup still supports
  a manually requested preview. A preview during encoding samples the
  local DVD copy.
- DVD encodes previously used software H.264 (x264); v2.0.30 adds
  a benchmarked hardware option with software fallback. At most one
  alternate-reader retry per title is attempted, and an unsuccessful
  alternate-reader scan is not repeated for every title. Overall progress includes the copy phase and
  never resets backward on a local encode retry.
- A DVD job needs temporary free space sufficient for the DVD files
  plus the MP4 exports. The app checks the space needed for the copy
  before reading. Each copied file must match its original size;
  incomplete copies are not encoded. Physically unreadable DVDs may
  still require cleaning or another optical drive, and drive firmware
  can itself retry a damaged sector.
- Verified exports and recovery behavior remain unchanged. Incomplete
  copies, local DVD files, verified titles, and diagnostic logs remain
  in the recovery folder after a failed or cancelled job. Following a
  completely successful export the temporary copy is removed. Single
  exports still save directly, multiple outputs save in a disc folder.


### Background DVD queue and automatic acceleration (v2.0.30)

1. Insert a DVD, enter its name or select its client, and click Start
   Digitizing as usual. The app makes one temporary local copy.
2. When the message says **DVD copied — remove it and insert the next**,
   eject the original DVD. Its local copy is now queued to convert.
   Enter the next disc name and click Start Digitizing again.
3. The queue bar shows the current conversion, its progress, and the
   number of waiting jobs. Click **View queue** for each disc's status,
   output folder, or recovery information. Completed and failed
   conversions are recorded without interrupting the next disc with
   popups. Use Cancel job in the queue to stop a selected conversion;
   the disc copy remains available for recovery.

The queue runs a single encoder in the background while the foreground
drive reads another disc. Starting with v2.0.31, there is no fixed
DVD-count limit. Admission depends on available temporary storage,
with estimated output reserves for all pending DVD conversions and
a free-space buffer. On low storage, allow existing jobs to finish or
free space before copying another DVD. Each job keeps its original
name and destination, even if the next disc is for another client.

On the first DVD conversion of a session, the app checks HandBrake's
available H.264 encoders. It benchmarks supported Intel Quick Sync,
NVIDIA NVENC, AMD VCE, or Apple VideoToolbox encoders against CPU x264
using a short synthetic video, validates sample encodes, and chooses
hardware only if faster. If none is faster or supported, x264 remains
the default. If the selected hardware fails on a real title, x264 is
used for that title and subsequent jobs in the session. One alternate
reader attempt remains available after a software failure. All these
operations use local files, never a second physical DVD read. No
verification checks have been removed. Image quality is kept at a high
setting, but hardware and software outputs are not bit-identical.

The app prevents returning Home, closing normally, or starting an
automatic update while the queue has outstanding jobs. Failed or
cancelled jobs preserve their temporary DVD copy and a Queue job.json
record with the intended destination, name and state. Successful jobs
remove their temporary copies. A forcibly interrupted session does not
automatically resume; retained copies and job records can be recovered
manually. Hardware availability and speed depend on the station. The
automated tests simulate copying while encoding, encoder selection,
software fallback, per-disc destinations, cancellations and failures;
test one actual DVD station before wider deployment.


### Storage-based DVD queue and stall recovery (v2.0.31)

- The DVD queue has no fixed disc-count cap. Before reading each new
  DVD, the app estimates space for the raw DVD copy, all outstanding
  MP4 outputs, one additional temporary output for the largest DVD
  (the single encoding/publication worker), and a 1 GiB safety buffer.
  If the estimate exceeds currently free temporary space, the operator
  sees an explicit warning showing available, required and additional
  space. Copying does not start. The entered name and destination are
  retained, and existing conversions keep running. The estimate is
  intentionally conservative; compressed output size varies, and
  duplicated DVD titles or failed attempts can consume extra space.
- If storage becomes critically low during copying or encoding, the
  incomplete attempt is stopped safely. Final destination free space
  is checked against the actual verified MP4 bytes when a real copy is
  required (v2.0.32 can move same-volume files without recopying them).
  Failed outputs and local DVD copies remain available for recovery.
- Queue status distinguishes encoding (including actual title percentage
  and ETA when available), retrying, verification, saving and a possible
  stall. Overall progress can remain unchanged during a retry, but its
  title progress and retry label show what is happening.
- A local HandBrake encode with neither new media progress nor output
  file growth for five minutes is stopped and enters the existing bounded
  software/alternate-reader recovery workflow. An advance in encoded
  data resets the watchdog, so slow but advancing jobs continue. A notice
  appears after 60 seconds without progress; local DVD-title scans have
  a ten-minute total / five-minute inactivity limit, and DVD verification
  commands have a three-minute time limit. Unrecoverable jobs are marked
  Needs attention and the queue moves to the next disc, preserving local
  recovery files. Storage errors do not cause repeated encoder retries.
- This does not override a physically stalled optical-drive or network
  driver call. The existing read-once DVD workflow, hardware benchmark,
  verification, and per-disc naming behavior remain unchanged.


### Fast saving and eliminated redundant copies (v2.0.32)

- Once an MP4 or MP3 has been encoded and verified, the app uses an
  atomic, exclusive same-volume hard link where supported (such as
  local NTFS or APFS). The original file is not unlinked until the
  destination name has been created and verification/commit succeeds.
  This applies both to moving files into the internal Verified folder
  and to publishing the final file or disc folder. It avoids reading
  or writing the media bytes again; after commit it behaves like a
  same-volume file move.
- Multi-file exports remain transactional: verified source files stay
  available until the entire disc export commits. Cancelling or a
  transfer failure removes the destination entries created by that
  attempt when possible, without touching existing customer files.
  Filename collision handling and single-file versus multi-file
  folder behavior are unchanged.
- Cross-volume destinations, unsupported filesystems, and NAS shares
  fall back to exclusive, size-checked copying in 8 MiB chunks. Free
  space is checked for actual copies; a same-volume move does not
  need another full output file worth of space. The DVD queue reports
  byte-based saving progress for these transfers.
- Video quality settings, original DVD read-once copying, hardware
  encoder benchmarking, duration/stream verification, storage-based
  queue admission, stall recovery and cancelled-job recovery remain
  unchanged. The saving stage can be nearly instantaneous when no
  physical copy is required, but DVD reading and encoding still take
  their normal time. A different drive or NAS transfer is limited by
  real storage/network throughput.
