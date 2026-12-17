"""Build the offline Windows installer with the project's isolated Python interpreter."""
import argparse
import hashlib
import importlib.metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import pefile

from icon import make_icon


ROOT = Path(__file__).resolve().parents[1]
APP = "Expedition Planner"
VERSION = "1.0.0"
RELEASE = ROOT / "release"


def copy_ocr(source, target):
    """Copy the OCR executable, its DLL dependency tree and the English language file."""
    target.mkdir(parents=True, exist_ok=True)
    dlls = {p.name.lower(): p for p in source.glob("*.dll")}
    pending = [source / "tesseract.exe"]
    seen = set()
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        with pefile.PE(str(path), fast_load=True) as pe:
            if pe.FILE_HEADER.Machine != 0x8664:
                raise RuntimeError(f"Expected a 64-bit OCR binary at {path}")
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
            for item in pe.DIRECTORY_ENTRY_IMPORT:
                name = item.dll.decode("ascii").lower()
                if name in dlls:
                    pending.append(dlls[name])
                elif not name.startswith("api-ms-") and not (Path(os.environ["SystemRoot"]) / "System32" / name).is_file():
                    raise RuntimeError(f"Missing dependency {name} for {path.name}")
        shutil.copy2(path, target / path.name)
    (target / "tessdata").mkdir(exist_ok=True)
    shutil.copy2(source / "tessdata" / "eng.traineddata", target / "tessdata")


def copy_notices(tesseract, bundle):
    notices = bundle / "Licenses"
    notices.mkdir(exist_ok=True)
    python = Path(sys.base_prefix)
    for src, name in [(python / "LICENSE.txt", "Python.txt"),
                      (python / "tcl/tk8.6/license.terms", "Tk.txt"),
                      (tesseract / "doc/LICENSE", "Tesseract.txt"),
                      (tesseract / "doc/AUTHORS", "Tesseract authors.txt"),
                      (ROOT / "packaging/Third-party notices.txt", "Third-party notices.txt")]:
        shutil.copy2(src, notices / name)
    for name in ("opencv-python-headless", "mss", "pillow", "numpy", "pyinstaller"):
        package = importlib.metadata.distribution(name)
        for file in package.files:
            if ".dist-info" in str(file) and file.name.lower().startswith(("license", "copying")):
                dst = notices / name / Path(*file.parts[1:])
                dst.parent.mkdir(exist_ok=True, parents=True)
                shutil.copy2(package.locate_file(file), dst)


def compile_app(work, bundle):
    icon = work / "planner.ico"
    make_icon(icon)
    options = [
        sys.executable, "-m", "PyInstaller", "--name", APP, "--windowed", "--onedir",
        "--noconfirm", "--clean", "--noupx", "--log-level", "WARN",
        "--distpath", bundle.parent, "--workpath", work / "work", "--specpath", work,
        "--version-file", ROOT / "packaging/version.txt", "--icon", icon,
        "--add-data", f"{icon}:expedition",
    ]
    for name in ("recipes.json", "features.json", "example.json", "barren_atoll.json"):
        options += ["--add-data", f"{ROOT / 'expedition' / name}:expedition"]
    subprocess.run([*options, ROOT / "launcher.py"], cwd=ROOT, check=True)


def uninstall_manifest(bundle, path):
    # Only remove files we shipped. A user may have placed their own maps here.
    files = sorted(bundle.rglob("*"), reverse=True)
    with path.open("w", encoding="utf-8-sig") as out:
        for item in files:
            operation = "RMDir" if item.is_dir() else "Delete"
            name = str(item.relative_to(bundle)).replace("$", "$$")
            out.write(f'{operation} "$INSTDIR\\{name}"\n')


def check_app(bundle, work):
    environment = dict(os.environ)
    environment["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    environment["LOCALAPPDATA"] = str(work / "empty-profile")
    environment["TESSDATA_PREFIX"] = str(work / "absent-tessdata")
    for key in ("PYTHONHOME", "PYTHONPATH", "TCL_LIBRARY", "TK_LIBRARY"):
        environment.pop(key, None)
    subprocess.run([bundle / f"{APP}.exe", "--self-test"], env=environment, cwd=work,
                   timeout=90, check=True)


def make_setup(work, bundle, compiler):
    uninstall_manifest(bundle, work / "remove.nsh")
    RELEASE.mkdir(exist_ok=True)
    setup = RELEASE / f"Expedition-Planner-Setup-{VERSION}.exe"
    subprocess.run([
        compiler, "/V2", f"/DVERSION={VERSION}", f"/DWORK={work}", f"/DBUNDLE={bundle}",
        f"/DOUTPUT={setup}", ROOT / "packaging/setup.nsi",
    ], check=True, cwd=ROOT)
    with setup.open("rb") as binary:
        digest = hashlib.file_digest(binary, "sha256").hexdigest()
    setup.with_suffix(".exe.sha256").write_text(f"{digest}  {setup.name}\n", encoding="ascii")
    print(f"{setup}  {setup.stat().st_size/1_000_000:.1f} MB\nSHA256 {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ocr", type=Path, default=Path(r"C:\Program Files\Tesseract-OCR"))
    parser.add_argument("--makensis", default=shutil.which("makensis.exe"))
    args = parser.parse_args()
    if not args.makensis or not (args.ocr / "tessdata/eng.traineddata").is_file():
        parser.error("Provide the NSIS compiler with --makensis and the Tesseract folder with --ocr.")
    if sys.platform != "win32" or sys.maxsize < 2**32 or sys.version_info[:2] != (3, 12):
        parser.error("Use 64-bit Python 3.12 for Windows.")
    subprocess.run([sys.executable, "-m", "unittest", "-q", "test_expedition"], cwd=ROOT, check=True)
    with tempfile.TemporaryDirectory(prefix="ExpeditionBuild-") as directory:
        work = Path(directory)
        bundle = work / "dist" / APP
        compile_app(work, bundle)
        copy_ocr(args.ocr.resolve(), bundle / "_internal/expedition/ocr")
        copy_notices(args.ocr.resolve(), bundle)
        check_app(bundle, work)
        make_setup(work, bundle, args.makensis)
