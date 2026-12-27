#!/usr/bin/env python3
"""Build the Olafi K10 App catalogue and assemble the Studio Pages site."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

from check_k10_build import inspect_app

ROOT = Path(__file__).resolve().parents[1]
APPS = ROOT / "App/apps"
BUILD = ROOT / "build/Olafi"
DEFAULT = ["olafi_sms", "olafi_mdc", "olafi_sat", "fm", "siradio"]
LABELS = {"ft8link": "FT8 Link · USB 接收音频",
          "aprslog": "APRS Log · 后台接收与历史", "fmwatch": "FM Watch · 对讲优先",
          "olafi_sms": "Olafi 短信", "olafi_mdc": "MDC1200 信令 0.3",
          "olafi_passes": "过境表跟踪", "olafi_sat": "多星 TLE 与方位图", "fm": "BroadcastFM 调频广播",
          "kisstnc": "KISS TNC 1.3 · 收发频率与发射亚音",
          "aprsrx": "APRS RX 1.8 · 收包与位置", "geonav": "GeoNav 0.8 · 实时跟踪",
          "aprstx": "APRS TX 1.14 · 发射亚音与定时信标", "aprsedit": "APRS Edit 1.7 · 共享配置与按键提示",
          "pager_tx": "Pager TX 1.2 · 中文传呼发射", "pager_rx": "BB Pager RX 1.1 · 中文传呼接收",
          "siradio": "SW Radio 3.2 · Si4732 短波"}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def compile_app(folder):
    flavours = ("eu", "eu2", "eu3", "na", "na2") if folder.name == "tpmsrx" else ("",)
    info = []
    for flavour in flavours:
        cmd = ["bash", "build.sh"] + ([flavour] if flavour else [])
        env = dict(os.environ, APP_LANG="zh_CN", APP_TARGET="k10", APP_EXTRA_CFLAGS="-DAPP_K10")
        result = subprocess.run(cmd, cwd=folder, env=env, text=True, capture_output=True)
        if result.returncode:
            raise RuntimeError(f"{folder.name} {flavour}\n{result.stdout}\n{result.stderr}")
        out = folder / "build" if flavour else folder
        paths = list(out.glob("*.app"))
        if len(paths) != 1:
            raise RuntimeError(f"{folder.name}: Expected one App, found {paths}")
        path = paths[0]
        item = inspect_app(path, capabilities=0xfff9)
        data = path.read_bytes()
        key = f"tpms-{flavour}" if flavour else folder.name
        item["needsBeam"] = bool(struct.unpack_from("<I", data, 56)[0] & 0x10)
        item["id"] = key
        item["label"] = LABELS.get(key, item["name"])
        item["path"] = BUILD / "apps" / (key + ".app")
        item["path"].write_bytes(data)
        info.append(item)
    return info


def build_apps(workers):
    (BUILD / "apps").mkdir(exist_ok=True, parents=True)
    folders = sorted(script.parent for script in APPS.glob("*/build.sh"))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        result = [item for entries in executor.map(compile_app, folders) for item in entries]
    serializable = [{**item, "path": str(item["path"].relative_to(ROOT))} for item in result]
    (BUILD / "apps.json").write_text(json.dumps(serializable, ensure_ascii=False, indent=2) + "\n")
    print(f"{len(result)} K10 Pro Apps compiled and validated")
    return serializable


def check_brand(path, data):
    for name in ("F4HWN", "losehu", "F0HWN", "F0C", "TonTo", "Egzumer", "Base F4"):
        for encoding in ("ascii", "utf-16le"):
            if name.lower().encode(encoding) in data.lower():
                raise ValueError(f"{path.name} contains a legacy firmware identity: {name}")


def artifact(path, output):
    data = path.read_bytes()
    check_brand(path, data)
    target = output / path.name
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_bytes(data)
    return {"file": str(target.relative_to(output.parent)) if output.name == "apps" else path.name,
            "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def archive_release(source, site):
    """Pin one release by manifest digest; old tabs can still fetch its exact files."""
    raw = (source / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    digest = hashlib.sha256(raw).hexdigest()
    folder = site / "releases" / digest
    index = site / "releases.json"
    versions = json.loads(index.read_text()) if index.exists() else {}
    version = manifest["version"]
    previous = versions.get(version)
    if previous and previous != digest:
        older = json.loads((site / "releases" / previous / "manifest.json").read_bytes())
        def resources(build):
            return build["lcd"]["sha256"], {app["id"]: app["sha256"] for app in build["apps"]}
        if resources(older) != resources(manifest):
            raise ValueError(f"{version} already identifies a different resource set on the radio")

    items = [manifest["firmware"], manifest["lcd"], *manifest["apps"]]
    for item in items:
        name = Path(item["file"])
        if name.is_absolute() or ".." in name.parts:
            raise ValueError(f"Invalid artifact path: {name}")
        data = (source / name).read_bytes()
        if len(data) != item["bytes"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"Release checksum mismatch: {name}")
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (folder / "manifest.json").write_bytes(raw)
    bundle = manifest.get("bundle", "Olafi-K10-Pro-test.zip")
    with ZipFile(source / bundle) as zipped:
        if zipped.read("manifest.json") != raw:
            raise ValueError("Offline bundle has a different manifest")
        for item in items:
            if hashlib.sha256(zipped.read(item["file"])).hexdigest() != item["sha256"]:
                raise ValueError("Offline bundle checksum mismatch: " + item["file"])
    if not (folder / bundle).exists():
        shutil.copyfile(source / bundle, folder / bundle)
    if "bundle" in manifest:
        # Older open Studio tabs still use the original fixed download URL.
        shutil.copyfile(folder / bundle, folder / "Olafi-K10-Pro-test.zip")
    versions[version] = digest
    index.write_text(json.dumps(versions, indent=2, sort_keys=True) + "\n")


def package(output, screenshot):
    result = json.loads((BUILD / "apps.json").read_text())
    output.mkdir(exist_ok=True, parents=True)
    for path in (ROOT / "web").iterdir():
        if path.suffix in {".html", ".css", ".js", ".svg"}:
            shutil.copyfile(path, output / path.name)
    shutil.copyfile(screenshot, output / "olafi-screen.png")
    for name in ("olafi-categories.png", "olafi-beacon.png", "geo-five.png", "geo-fix.png", "geo-saved.png", "geo-live.png", "olafi-aprs-timer.png", "olafi-aprs-position.png",
                 "olafi-channel-last.png", "olafi-channel-ble.png", "olafi-name-rx.png", "olafi-name-tx.png", "olafi-receive.png", "olafi-transmit.png", "olafi-vfo-indicators.png", "olafi-position-menu.png", "olafi-gps-position.png", "olafi-gps-details.png", "olafi-ime-readings.png", "olafi-spectrum.png", "olafi-fm.png", "olafi-sw.png", "olafi-satellite.png"):
        shutil.copyfile(screenshot.parent / name, output / name)
    image = BUILD / "f4hwn.k10.bin"
    sp, reset = struct.unpack("<II", image.read_bytes()[:8])
    if not (0x20000000 < sp <= 0x20004000 and sp % 8 == 0 and reset & 1
            and 0x08002000 <= reset - 1 < 0x08002000 + image.stat().st_size <= 0x08020000):
        raise ValueError("Invalid K10 vector table or image size")
    labelled = BUILD / "Olafi-K10-Pro.bin"
    shutil.copyfile(image, labelled)
    manifest = {"target": "UV-K10 Pro GPS + SW", "version": "v1.3.13", "bundle": "Olafi-K10-Pro.zip",
                "configSchema": "Olafi-K10-Pro/3",
                "commit": git("rev-parse", "HEAD"), "firmware": artifact(labelled, output),
                "lcd": artifact(BUILD / "OlafiLCD.bin", output), "defaultApps": DEFAULT, "beam": True, "apps": []}
    for info in result:
        component = artifact(ROOT / info.pop("path"), output / "apps")
        if component["sha256"] != info["sha256"]:
            raise ValueError(f"App changed after verification: {info['id']}")
        manifest["apps"].append({**info, **component})
    # Preserve immutable Studio replacements for v1.3.5/6 (MDC) and
    # v1.3.8 (KISS). Only the exact standalone build may populate its path.
    pins = {
        "olafi_mdc": ("apps/olafi_mdc-v0.3/OlafiMDC.app",
                      "a349e5b9d7a4f6cfa3ce7d6d360cdf18c19c608f3e912ba394ea82d49c0bed08"),
        "kisstnc": ("apps/kisstnc-v1.3/KISSTNC.app",
                    "20a656c18db98755463cc8fcc8c0731e089cb766671ef41397ccbe9238c589f1"),
    }
    for item in manifest["apps"]:
        if item["id"] not in pins:
            continue
        path, digest = pins[item["id"]]
        pinned = output / path
        if pinned.exists():
            if hashlib.sha256(pinned.read_bytes()).hexdigest() != digest:
                raise ValueError(f"Standalone app checksum mismatch: {path}")
        elif item["sha256"] == digest:
            pinned.parent.mkdir(exist_ok=True)
            shutil.copyfile(output / item["file"], pinned)
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    (output / ".nojekyll").touch()
    with ZipFile(output / manifest["bundle"], "w", ZIP_DEFLATED) as zipfile:
        for name in (manifest["firmware"]["file"], manifest["lcd"]["file"], "manifest.json"):
            zipfile.write(output / name, name)
        for item in manifest["apps"]:
            zipfile.write(output / item["file"], item["file"])
        for name in ("field.html","field.css","field-core.js","ft8.js","field.js"):
            zipfile.write(ROOT / "web" / name, "studio/" + name)
        zipfile.write(ROOT / "docs/olafi.md", "刷机与验收.md")
        for name in ("LICENSE", "NOTICE"):
            zipfile.write(ROOT / name, name)
        zipfile.write(ROOT / "App/ui/fonts/losehu/NOTICE", "losehu-font-NOTICE.txt")
        for app in APPS.glob("*/UPSTREAM"):
            for name in ("UPSTREAM", "LICENSE", "NOTICE"):
                file = app.parent / name
                if file.is_file():
                    zipfile.write(file, f"attribution/{app.parent.name}/{name}")
    shutil.copyfile(output / manifest["bundle"], output / "Olafi-K10-Pro-test.zip")
    archive_release(output, output)
    print(output / manifest["bundle"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-apps", action="store_true")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--site", type=Path)
    parser.add_argument("--screenshot", type=Path)
    args = parser.parse_args()
    if args.build_apps:
        build_apps(args.jobs)
    if args.site:
        if not args.screenshot:
            parser.error("--site requires a rendered LCD screenshot")
        package(args.site.resolve(), args.screenshot)
