"""Fetch public release metadata and stage updates outside the UI process."""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

from .catalog import (ACTIVE, CATALOG, DATA, MAX_BYTES, ROOT, active_catalog, atomic_write,
                      encode, stage_catalog)


REPOSITORY = "https://github.com/Baluditor/poe2-expedition-planner"
FEED = "https://raw.githubusercontent.com/Baluditor/poe2-expedition-planner/planner-updates/"
APP_ID = "ExpeditionPlanner"
FROZEN = getattr(sys, "frozen", False)
VERSION = ((ROOT if FROZEN else ROOT.parent) / "VERSION").read_text("ascii").strip()
INSTALL = Path(sys.executable).parent.parent
ENABLED = FROZEN and (INSTALL / "Update.exe").is_file() and "--self-test" not in sys.argv
READY = "verified-update.json"
STATUS = "update-status.json"
INTERVAL = 6 * 3600


def version(text):
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", text):
        raise ValueError("Invalid release number.")
    return tuple(map(int, text.split(".")))


def fetch(name, limit):
    request = Request(FEED + name, headers={"User-Agent": "ExpeditionPlanner/" + VERSION})
    with urlopen(request, timeout=12) as response:
        if not response.geturl().startswith(FEED):
            raise ValueError("Unexpected update feed.")
        raw = response.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Oversized update.")
    return raw


def manager():
    import velopack
    engine = velopack.UpdateManager(velopack.GithubSource(REPOSITORY))
    if engine.get_app_id() != APP_ID or engine.get_current_version() != VERSION:
        raise ValueError("The installed application does not match the update channel.")
    return engine


def metadata(asset):
    return {"version": asset.Version, "file": asset.FileName, "sha256": asset.SHA256.lower(),
            "size": asset.Size, "id": asset.PackageId, "type": asset.Type}


def validate_package(info):
    release = info["version"]
    if (version(release) <= version(VERSION) or info["id"] != APP_ID or info["type"] != "Full"
            or info["file"] != f"{APP_ID}-{release}-full.nupkg"
            or not re.fullmatch("[0-9a-f]{64}", info["sha256"])
            or type(info["size"]) is not int or not 1 <= info["size"] <= 512*1024*1024):
        raise ValueError("Unsupported update package.")


def content_digest(path):
    """Hash the uncompressed files. Delta reconstruction can change ZIP metadata."""
    digest = hashlib.sha256()
    with zipfile.ZipFile(path) as archive:
        files = archive.infolist()
        if (len(files) > 16000 or len({f.filename for f in files}) != len(files)
                or sum(f.file_size for f in files) > 2 * 1024**3):
            raise ValueError("Invalid package contents.")
        for item in sorted(files, key=lambda x: x.filename):
            with archive.open(item) as source:
                digest.update(encode([item.filename, item.file_size,
                                      hashlib.file_digest(source, "sha256").hexdigest()]))
    return digest.hexdigest()


def verify_download(info, directory, allow_delta=False):
    validate_package(info)
    path = directory / info["file"]
    size = path.stat().st_size
    if not 1 <= size <= 512 * 1024**2:
        raise ValueError("Incomplete package.")
    with path.open("rb") as package:
        digest = hashlib.file_digest(package, "sha256").hexdigest()
    if digest == info["sha256"] and size == info["size"]:
        return info
    if allow_delta and info.get("contents") and content_digest(path) == info["contents"]:
        return dict(info, sha256=digest, size=size)
    raise ValueError("Package checksum mismatch.")


def read_record(path):
    try:
        record = json.loads(path.read_bytes())
        return record if isinstance(record, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def matches(pending, info):
    # Velopack can reconstruct pending packages from their filename without a digest.
    return (pending is not None and pending.PackageId == APP_ID and pending.Version == info["version"]
            and pending.FileName == info["file"] and pending.Type == "Full")


def stage_app(info, engine, directory=DATA, packages=INSTALL / "packages"):
    """Match the release against the independent index on our publishing branch."""
    validate_package(info)
    pending = engine.get_update_pending_restart()
    if matches(pending, info):
        try:
            verified = verify_download(info, packages, allow_delta=True)
        except (ValueError, zipfile.BadZipFile, RuntimeError, EOFError):
            path = packages / info["file"]
            path.replace(path.with_suffix(".damaged"))
            pending = None
    if not matches(pending, info):
        update = engine.check_for_updates()
        if (not update or update.IsDowngrade
                or any(info.get(k) != v for k, v in metadata(update.TargetFullRelease).items())):
            raise ValueError("The release feed and package index disagree.")
        for delta in update.DeltasToTarget:
            if (delta.PackageId != APP_ID or delta.Type != "Delta"
                    or delta.FileName != f"{APP_ID}-{delta.Version}-delta.nupkg"
                    or not version(VERSION) < version(delta.Version) <= version(info["version"])):
                raise ValueError("Unsupported delta package.")
        engine.download_updates(update)
        verified = verify_download(info, packages, allow_delta=bool(update.DeltasToTarget))
    atomic_write(directory / READY, encode(verified))


def apply_on_close(directory=DATA, packages=INSTALL / "packages", get_engine=manager, *,
                   restart_version=None, restart_args=()):
    """Schedule a verified update. Only an explicit restart reopens the planner."""
    info = read_record(directory / READY)
    if not info or (restart_version is not None and info.get("version") != restart_version):
        return False
    try:
        verify_download(info, packages)
        engine = get_engine()
        pending = engine.get_update_pending_restart()
        if matches(pending, info):
            if restart_version is None:
                engine.wait_exit_then_apply_updates(pending, silent=True, restart=False)
            else:
                engine.wait_exit_then_apply_updates(pending, silent=True, restart=True,
                                                    restart_args=list(restart_args))
            return True
    except Exception:
        # A failed check must leave the current installation usable.
        pass
    return False


def check(directory=DATA, download=fetch, get_engine=manager, packages=INSTALL / "packages"):
    result = {"checked": int(time.time()), "app": VERSION, "catalog": ACTIVE["revision"],
              "data_ok": False, "app_ok": False}
    try:
        info = json.loads(download("index.json", 8192))
        if info["channel"] != "stable" or info["schema"] != 1:
            raise ValueError("Unsupported update channel.")
    except (OSError, TypeError, KeyError, ValueError, RecursionError):
        return result
    try:
        data = info["catalog"]
        if data["revision"] > ACTIVE["revision"]:
            raw = download(CATALOG, MAX_BYTES)
            if (hashlib.sha256(raw).hexdigest() != data["sha256"]
                    or json.loads(raw)["revision"] != data["revision"]):
                raise ValueError("The updated catalog is not available yet.")
            result["catalog"] = stage_catalog(raw, directory, ACTIVE)
        result["data_ok"] = True
    except (KeyError, OSError, TypeError, ValueError, RecursionError):
        pass
    try:
        package = info["app"]
        if version(package["version"]) > version(VERSION):
            stage_app(package, get_engine(), directory, packages)
            result["app"] = package["version"]
        result["app_ok"] = True
    except Exception:
        # Native updater errors and offline GitHub requests are retried on a later check.
        pass
    return result


def background_check():
    if ENABLED:
        atomic_write(DATA / STATUS, encode(check()))


def launch(*args):
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    return subprocess.Popen([sys.executable, *args], env=env, creationflags=subprocess.CREATE_NO_WINDOW)


class Updates:
    def __init__(self):
        self.status = read_record(DATA / STATUS) if ENABLED else {}
        self.worker = None
        self.last = self.status.get("checked", 0)
        if (type(self.last) is not int or self.last > time.time()
                or not self.status.get("app_ok") or not self.status.get("data_ok")):
            self.last = 0

    def start(self, manual=False):
        if not ENABLED or self.worker is not None:
            return
        if not manual and time.time() - self.last < INTERVAL:
            return
        self.last = int(time.time())
        try:
            # The native downloader can block. Keep screen capture and Tk responsive.
            self.worker = launch("--check-updates")
        except OSError:
            self.status = {}

    def poll(self):
        if self.worker is None or self.worker.poll() is None:
            return False
        self.status = read_record(DATA / STATUS) if self.worker.returncode == 0 else {}
        self.worker = None
        return True

    def new_version(self):
        if not ENABLED:
            return None
        ready = read_record(DATA / READY)
        try:
            validate_package(ready)
            if (INSTALL / "packages" / ready["file"]).stat().st_size != ready["size"]:
                return None
            return ready["version"]
        except (KeyError, ValueError, TypeError, OSError):
            return None

    def new_catalog(self):
        revision = self.status.get("catalog")
        return type(revision) is int and revision > ACTIVE["revision"]

    def has_update(self):
        return bool(self.new_version() or self.new_catalog())

    def restart(self, release, args):
        if not ENABLED or self.worker is not None:
            return False
        if release:
            return apply_on_close(restart_version=release, restart_args=args)
        if (self.new_catalog() and not self.new_version()
                and active_catalog(ACTIVE, DATA)["revision"] >= self.status["catalog"]):
            try:
                launch(*args)
                return True
            except OSError:
                pass
        return False

    def message(self):
        if not ENABLED:
            return "Automatic updates are available in the installed Windows app."
        if self.worker is not None:
            return "Checking for app and game data updates…"
        parts = []
        app = self.new_version()
        if app:
            parts.append(f"Version {app} is ready. Install now or close the planner to update later.")
        if self.new_catalog():
            parts.append("Restart the planner to load new game data.")
        if not (self.status.get("data_ok") and self.status.get("app_ok")):
            parts.append("Some updates are unavailable. The planner will retry automatically.")
        return " ".join(parts) or "The planner and game data are up to date."
