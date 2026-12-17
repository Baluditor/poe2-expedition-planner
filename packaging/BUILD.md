# Build the Windows installer

Only maintainers need these tools. Players run the installer in [Releases](https://github.com/Baluditor/poe2-expedition-planner/releases/latest).

Use a Windows x64 machine with these build tools.

- Python 3.12 x64 from python.org with Tcl/Tk
- [NSIS](https://nsis.sourceforge.io/Download) 3.13 with Modern UI 2
- [Tesseract for Windows](https://github.com/UB-Mannheim/tesseract/wiki) 5.5.0.20241111 x64 with English data and the doc folder

Run in PowerShell from the checkout. Use a fresh virtual environment to keep unrelated packages out of the bundle.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r packaging\requirements-build.txt
.\.venv\Scripts\python.exe packaging\build.py --makensis "C:\Program Files (x86)\NSIS\makensis.exe" --ocr "C:\Program Files\Tesseract-OCR"
```

With a portable NSIS installation, set the NSISDIR environment variable to its extracted folder and pass its Bin\makensis.exe path.

The build runs the tests, freezes the app and copies Tesseract, the DLLs it imports, and English language data. It runs the packaged app with a restricted PATH, an empty price cache and an invalid system OCR data path. The built-in check opens the window offscreen, reads a sample reward and counter, calculates a route, exports a PNG and reads a video frame. If the check fails, see the most recent Expedition-test-*.log file in the Windows temporary folder.

The build creates the installer and its SHA-256 checksum in **release**. Distribute only the installer. To update the version, edit VERSION in build.py, the executable metadata in version.txt and the release filename in README.md.

## Check a release

Use a test account without a previous installation. Run setup with no arguments to confirm automatic launch, then close the app. Check both shortcuts and uninstall from Windows Settings. For unattended tests, setup and the uninstaller accept **/S**. Silent setup skips automatic launch.

```powershell
$exe = Join-Path $env:LOCALAPPDATA 'Programs\Expedition Planner\Expedition Planner.exe'
$test = Start-Process -FilePath $exe -ArgumentList '--self-test' -Wait -PassThru -WindowStyle Hidden
if ($test.ExitCode -ne 0) { throw 'Installed self-test failed' }
```

The installer writes only to the current account. The uninstaller removes the files in the build manifest, the two shortcuts and the uninstall entry. Saved maps and the separate local price cache remain in place.
