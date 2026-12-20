#!/usr/bin/env python3
"""Build "GRIT Film Studio.app" (a Mac app folder) and zip it into dist/.

The app holds the studio's code and a small launcher. Everything else (Node, ffmpeg, the video engine,
voice tools, Claude Code) is installed by the app itself, from its Install button, into ~/.grit-film-studio.
Runs anywhere (no Mac tools needed). Not signed yet: that comes with the Apple Developer ID.
"""
import os
import shutil
import stat
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
NAME = "GRIT Film Studio"
import re
VERSION = re.search(r'APP_VERSION = "([^"]+)"', open(os.path.join(ROOT, "app.py")).read()).group(1)

PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>{name}</string>
  <key>CFBundleDisplayName</key><string>{name}</string>
  <key>CFBundleIdentifier</key><string>io.grittech.filmstudio</string>
  <key>CFBundleExecutable</key><string>{name}</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>{version}</string>
  <key>CFBundleVersion</key><string>{version}</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
{uielement}  <key>NSHumanReadableCopyright</key><string>GRIT Technologies FZE LLC · grittech.io</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
"""


def icon(path):
    """The app icon: matte GRIT square with a lime film frame."""
    from PIL import Image, ImageDraw
    S = 1024
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((64, 64, S - 64, S - 64), radius=200, fill=(23, 28, 24, 255))
    d.rounded_rectangle((64, 64, S - 64, S - 64), radius=200, outline=(42, 49, 43, 255), width=8)
    lime, dark = (131, 169, 75, 255), (16, 18, 17, 255)
    d.rounded_rectangle((232, 292, 792, 732), radius=56, fill=lime)
    for i in range(5):  # film sprocket holes
        x = 282 + i * 108
        d.rounded_rectangle((x, 322, x + 56, 362), radius=10, fill=dark)
        d.rounded_rectangle((x, 662, x + 56, 702), radius=10, fill=dark)
    d.polygon([(450, 422), (450, 602), (604, 512)], fill=dark)  # play
    im.save(path, sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)])


def build():
    app = os.path.join(DIST, NAME + ".app")
    shutil.rmtree(app, ignore_errors=True)
    contents = os.path.join(app, "Contents")
    os.makedirs(os.path.join(contents, "MacOS"))
    res = os.path.join(contents, "Resources")
    studio = os.path.join(res, "studio")
    os.makedirs(studio)
    # NATIVE_BIN: the compiled native window (native/main.swift, built on a Mac by CI). Without it (e.g. on Linux)
    # the app falls back to the shell launcher that opens the studio in a Chrome app window.
    native = os.environ.get("NATIVE_BIN")
    with open(os.path.join(contents, "Info.plist"), "w") as f:
        f.write(PLIST.format(name=NAME, version=VERSION, uielement="" if native else "  <key>LSUIElement</key><true/>\n"))
    exe = os.path.join(contents, "MacOS", NAME)
    shutil.copy2(native or os.path.join(ROOT, "packaging", "launcher.sh"), exe)
    os.chmod(exe, 0o755)
    if native:
        shutil.copy2(os.path.join(ROOT, "packaging", "start.sh"), os.path.join(contents, "Resources", "start.sh"))
    shutil.copy2(os.path.join(ROOT, "app.py"), studio)
    shutil.copy2(os.path.join(ROOT, "engine_run.mjs"), studio)
    shutil.copy2(os.path.join(ROOT, "audio_in.py"), studio)
    shutil.copytree(os.path.join(ROOT, "sound"), os.path.join(studio, "sound"), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(os.path.join(ROOT, "ui"), os.path.join(studio, "ui"))
    shutil.copy2(os.path.join(ROOT, "README.md"), studio)
    icon(os.path.join(res, "AppIcon.icns"))

    if os.environ.get("NO_ZIP"):
        print(app)
        return
    out = os.path.join(DIST, "GRIT-Film-Studio-mac-%s.zip" % VERSION)
    if os.path.exists(out):
        os.remove(out)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for base, _, files in os.walk(app):
            for fn in files:
                full = os.path.join(base, fn)
                arc = os.path.relpath(full, DIST)
                info = zipfile.ZipInfo(arc)
                mode = os.stat(full).st_mode
                info.external_attr = (stat.S_IFREG | (0o755 if mode & 0o111 else 0o644)) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(full, "rb") as f:
                    z.writestr(info, f.read())
    print(out, os.path.getsize(out) // 1024, "KB")


if __name__ == "__main__":
    build()
