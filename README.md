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

Insert a disc, select Digitize a Disc, enter a name and press Start Digitizing. Multi-track audio CDs default to separate MP3 tracks inside a folder named after the disc. You can edit individual track names before ripping, or choose one combined audio file. A single track exports directly as one named MP3. Existing folders/files are never overwritten; a repeated name receives a numbered suffix. Wait until the operation finishes before ejecting the disc. The source disc is accessed read-only. Open saved files to find the output.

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
