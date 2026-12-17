"""Publish a Windows release when VERSION advances and keep the data feed in sync."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from build import APP_ID, INSTALLER, RELEASE, VERSION, catalog_bytes
from expedition.catalog import CATALOG, encode, parse_catalog
from expedition.updates import content_digest, version


REPO = "Baluditor/poe2-expedition-planner"
BRANCH = "planner-updates"
TAG = "v" + VERSION


def run(*cmd):
    subprocess.run(cmd, check=True)


def git(*args, data=None):
    return subprocess.check_output(["git", *args], input=data).decode("utf-8").strip()


def checksum(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def latest():
    raw = subprocess.check_output(["gh", "api", f"repos/{REPO}/releases/latest"])
    release = json.loads(raw)
    return release["tag_name"], {item["name"]: item["digest"] for item in release["assets"]}


def download(tag, assets, name):
    if name not in assets:
        raise ValueError(f"{name} missing from release {tag}")
    run("gh", "release", "download", tag, "--pattern", name, "--dir", RELEASE)
    if "sha256:" + checksum(RELEASE / name) != assets[name]:
        raise ValueError(f"{name} failed release checksum verification")


def package_files():
    manifest = RELEASE / "releases.win.json"
    files = [RELEASE / INSTALLER, RELEASE / (INSTALLER + ".sha256"), manifest]
    assets = [a for a in json.loads(manifest.read_bytes())["Assets"] if a["Version"] == VERSION]
    if sum(a["Type"] == "Full" for a in assets) != 1:
        raise ValueError("Missing or duplicate full package")
    for item in assets:
        kind = item["Type"]
        name = f"{APP_ID}-{VERSION}-{kind.lower()}.nupkg"
        path = RELEASE / name
        if (kind not in ("Full", "Delta") or item["PackageId"] != APP_ID or item["FileName"] != name
                or item["SHA256"].lower() != checksum(path) or item["Size"] != path.stat().st_size):
            raise ValueError(f"Invalid release asset {name}")
        files.append(path)
    # The previous full package was only needed to build this release's delta.
    manifest.write_bytes(encode({"Assets": assets}))
    return files


def publish_release(tag, assets):
    old = tag.removeprefix("v")
    name = f"{APP_ID}-{old}-full.nupkg"
    if name in assets:
        download(tag, assets, name)
    elif version(old) >= (1, 2, 0):
        raise ValueError("Previous release is missing its full package")
    with tempfile.TemporaryDirectory() as temp:
        tools = Path(temp)
        run("pwsh", "-NoProfile", "-File", "packaging/prepare.ps1", "-Destination", tools)
        run(sys.executable, "packaging/build.py", "--vpk", tools / "tools/vpk.exe",
            "--ocr", tools / "ocr")
    files = package_files()
    run("gh", "release", "create", TAG, "--target", os.environ["GITHUB_SHA"], "--latest",
        "--title", f"Expedition Planner {VERSION} for Windows", "--notes-file",
        "packaging/release.md", *files)
    published, uploaded = latest()
    if published != TAG or any(uploaded.get(p.name) != "sha256:" + checksum(p) for p in files):
        raise ValueError("GitHub release verification failed")
    return uploaded


def publish_data(catalog, assets):
    name = f"{APP_ID}-{VERSION}-full.nupkg"
    path = RELEASE / name
    if not path.exists():
        download(TAG, assets, name)
    digest = checksum(path)
    if assets[name] != "sha256:" + digest:
        raise ValueError("Release asset changed unexpectedly")
    app = dict(id=APP_ID, version=VERSION, file=name, size=path.stat().st_size, type="Full",
               sha256=digest, contents=content_digest(path))
    data = dict(revision=parse_catalog(catalog)["revision"], sha256=hashlib.sha256(catalog).hexdigest())
    index = encode(dict(schema=1, channel="stable", catalog=data, app=app))
    publish_tree({CATALOG: catalog, "index.json": index})


def publish_tree(files):
    # Write exactly two blobs without modifying the checkout or translating newlines.
    lines = []
    for name, payload in files.items():
        sha = git("hash-object", "-w", "--stdin", data=payload)
        lines.append(f"100644 blob {sha}\t{name}\n")
    tree = git("mktree", data="".join(lines).encode())
    ref = f"refs/heads/{BRANCH}"
    remote = git("ls-remote", "--heads", "origin", ref)
    parents = []
    if remote:
        parent = remote.split()[0]
        if git("rev-parse", parent + "^{tree}") == tree:
            print("No changes to publish.")
            return
        previous = json.loads(git("show", parent + ":index.json"))
        current = json.loads(files["index.json"])
        if (version(previous["app"]["version"]) > version(VERSION)
                or previous["catalog"]["revision"] > current["catalog"]["revision"]
                or (previous["catalog"]["revision"] == current["catalog"]["revision"]
                    and previous["catalog"] != current["catalog"])):
            raise ValueError("Refusing to overwrite newer data or reuse a revision")
        parents = ["-p", parent]
    commit = git("-c", "user.name=github-actions[bot]", "-c",
                 "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                 "commit-tree", tree, *parents, "-m", f"Publish data for {TAG} from {git('rev-parse', 'HEAD')}")
    git("push", "origin", f"{commit}:{ref}")
    print(f"Published {BRANCH} at {commit}")


def main():
    if (os.environ.get("GITHUB_REPOSITORY") != REPO or os.environ.get("GITHUB_REF") != "refs/heads/main"
            or os.environ.get("GITHUB_SHA") != git("rev-parse", "HEAD")
            or git("rev-parse", "--is-shallow-repository") != "false"):
        raise ValueError("Publishing requires a complete main checkout in GitHub Actions")
    if git("ls-remote", "--heads", "origin", "refs/heads/main").split()[0] != os.environ["GITHUB_SHA"]:
        print("A newer commit is waiting. Skipping this run.")
        return
    catalog = catalog_bytes()
    tag, assets = latest()
    if version(tag.removeprefix("v")) > version(VERSION):
        raise ValueError("VERSION is behind the latest public release")
    if tag != TAG:
        assets = publish_release(tag, assets)
    else:
        run(sys.executable, "-m", "unittest", "-q", "test_expedition", "test_updates")
    publish_data(catalog, assets)


if __name__ == "__main__":
    main()
