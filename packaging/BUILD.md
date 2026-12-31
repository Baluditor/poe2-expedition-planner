# Publish Expedition Planner

Players only need [the Windows installer](https://github.com/Baluditor/poe2-expedition-planner/releases/latest/download/Expedition-Planner-Setup.exe). Version 1.2 is the first version that can update itself.

## Ship a change

[Publish Expedition Planner](../.github/workflows/publish.yml) runs after a push to main. It can also run from the Actions page on main. The job checks the code and data before publishing. The repository needs GitHub Actions and write access to contents for the workflow token. No personal token goes into the app.

- **Recipes, icon templates or starting estimates**. Edit `expedition/recipes.json`, `expedition/features.json` or `expedition/defaults.json`. Leave `VERSION` unchanged. The job counts commits that touched these files to assign the catalog revision. To undo a data change, commit a revert on main. Keep the full Git history.
- **Program changes**. Increase the three-part number in [VERSION](../VERSION) in the same commit as the change. Update [the release notes](release.md) as needed. The job builds on 64-bit Windows, tests the packaged app, and publishes a tagged GitHub release. When the preceding release includes a full package, Velopack also builds a delta. Keep earlier releases available for users who skipped a version.
- **Recovery**. Rerun a failed job from Actions. If the release already exists, the job verifies its full package and refreshes the data branch without creating another release. To correct a published program, ship a higher version. Never replace an existing package under the same version number.

The `planner-updates` branch contains only `index.json` and `catalog-v1.json`. Both files change in one commit. A cache can serve different revisions briefly. A failed check leaves the previous data intact. Keep this schema available for existing clients if you add another format.

## How updates work

The installed planner checks the public GitHub feed in a separate process. It validates the data format and hashes, then replaces the cached copy atomically. It checks the release ID, version, file name, size and SHA-256 against the index. Reconstructed delta packages may have different ZIP compression, so it checks their file names, sizes and uncompressed SHA-256 hashes against the full release. It verifies the local package again on close or just before scheduling a requested restart. A download still in progress at shutdown can install on a later close.

These checks rely on HTTPS and control of the GitHub repository. The files are unsigned. Anyone who can publish code on main can distribute software to users. Restrict write access and review changes to the workflow and build scripts.

## Build locally

Use Windows x64, Python 3.12 with Tcl/Tk, PowerShell 7, Git, 7-Zip and the .NET 10 SDK. From a full checkout, run the following in PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r packaging\requirements-build.txt
$tools = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
.\packaging\prepare.ps1 -Destination $tools
.\.venv\Scripts\python.exe packaging\build.py --vpk "$tools\tools\vpk.exe" --ocr "$tools\ocr"
```

The build copies English Tesseract and its DLLs. It tests the packaged app with an empty profile and a restricted PATH, including OCR, a sample route, a PNG export and a video frame. If that check fails, see the latest Expedition-test-*.log file in the Windows temporary folder. Local builds go to **release**. Use a fresh output directory with `--output` for test packages.

To check the installed app on a clean Windows account, run the installer, close the planner and run the installed binary with `--self-test`. Use **Map menu → Check for updates** to check the live feed. The source checkout uses local JSON files and skips automatic updates.
