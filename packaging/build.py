"""Build a self-contained Velopack installer plus the release feed and packages."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import re
import subprocess
import sys
import tempfile

import pefile

from icon import make_icon


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from expedition.catalog import create_catalog


APP = "Expedition Planner"
APP_ID = "ExpeditionPlanner"
VERSION = (ROOT / "VERSION").read_text("ascii").strip()
RELEASE = ROOT / "release"
INSTALLER = "Expedition-Planner-Setup.exe"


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
    for name in ("opencv-python-headless", "mss", "pillow", "numpy", "pyinstaller", "velopack"):
        package = importlib.metadata.distribution(name)
        for file in package.files:
            if ".dist-info" in str(file) and file.name.lower().startswith(("license", "copying")):
                dst = notices / name / Path(*file.parts[1:])
                dst.parent.mkdir(exist_ok=True, parents=True)
                shutil.copy2(package.locate_file(file), dst)


def catalog_bytes():
    files = ("expedition/features.json", "expedition/recipes.json", "expedition/defaults.json")
    revision = subprocess.check_output(["git", "rev-list", "--count", "HEAD", "--", *files], cwd=ROOT)
    return create_catalog(ROOT / "expedition", max(1, int(revision)))


def compile_app(work, bundle, version):
    icon = work / "planner.ico"
    make_icon(icon)
    (work / "VERSION").write_text(version, encoding="ascii")
    (work / "catalog-v1.json").write_bytes(catalog_bytes())
    template = (ROOT / "packaging/version.txt").read_text("utf-8")
    tup = tuple(map(int, version.split("."))) + (0,)
    (work / "version.txt").write_text(template.replace("VERSION_TUPLE", str(tup))
                                      .replace("VERSION_TEXT", version), encoding="utf-8")
    options = [
        sys.executable, "-m", "PyInstaller", "--name", APP, "--windowed", "--onedir",
        "--noconfirm", "--clean", "--noupx", "--log-level", "WARN",
        "--distpath", bundle.parent, "--workpath", work / "work", "--specpath", work,
        "--version-file", work / "version.txt", "--icon", icon,
        "--add-data", f"{work / 'catalog-v1.json'}:expedition",
        "--add-data", f"{work / 'VERSION'}:expedition",
        "--add-data", f"{icon}:expedition",
    ]
    for name in ("example.json", "barren_atoll.json"):
        options += ["--add-data", f"{ROOT / 'expedition' / name}:expedition"]
    subprocess.run([*options, ROOT / "launcher.py"], cwd=ROOT, check=True)


def check_app(bundle, work):
    environment = dict(os.environ)
    environment["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    environment["LOCALAPPDATA"] = str(work / "empty-profile")
    environment["TESSDATA_PREFIX"] = str(work / "absent-tessdata")
    for key in ("PYTHONHOME", "PYTHONPATH", "TCL_LIBRARY", "TK_LIBRARY"):
        environment.pop(key, None)
    subprocess.run([bundle / f"{APP}.exe", "--self-test"], env=environment, cwd=work,
                   timeout=90, check=True)


def make_setup(work, bundle, compiler, version, output):
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        compiler, "pack", "--packId", APP_ID, "--packVersion", version, "--packTitle", APP,
        "--packAuthors", "Baluditor", "--mainExe", f"{APP}.exe", "--packDir", bundle,
        "--icon", work / "planner.ico", "--runtime", "win-x64", "--noPortable", "--outputDir", output,
    ], check=True, cwd=ROOT)
    setup = output / INSTALLER
    (output / f"{APP_ID}-win-Setup.exe").replace(setup)
    with setup.open("rb") as binary:
        digest = hashlib.file_digest(binary, "sha256").hexdigest()
    setup.with_suffix(".exe.sha256").write_text(f"{digest}  {setup.name}\n", encoding="ascii")
    print(f"{setup}  {setup.stat().st_size/1_000_000:.1f} MB\nSHA256 {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ocr", type=Path, default=Path(r"C:\Program Files\Tesseract-OCR"))
    parser.add_argument("--vpk", default=shutil.which("vpk.exe"))
    parser.add_argument("--version", default=VERSION)
    parser.add_argument("--output", type=Path, default=RELEASE)
    args = parser.parse_args()
    if not args.vpk or not (args.ocr / "tessdata/eng.traineddata").is_file():
        parser.error("Provide the Velopack CLI with --vpk and Tesseract with --ocr.")
    if not re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", args.version):
        parser.error("Use a three-part release version.")
    if sys.platform != "win32" or sys.maxsize < 2**32 or sys.version_info[:2] != (3, 12):
        parser.error("Use 64-bit Python 3.12 for Windows.")
    subprocess.run([sys.executable, "-m", "unittest", "-q", "test_expedition", "test_updates"],
                   cwd=ROOT, check=True)
    with tempfile.TemporaryDirectory(prefix="ExpeditionBuild-") as directory:
        work = Path(directory)
        bundle = work / "dist" / APP
        compile_app(work, bundle, args.version)
        copy_ocr(args.ocr.resolve(), bundle / "_internal/expedition/ocr")
        copy_notices(args.ocr.resolve(), bundle)
        check_app(bundle, work)
        make_setup(work, bundle, args.vpk, args.version, args.output.resolve())
