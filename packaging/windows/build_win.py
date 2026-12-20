#!/usr/bin/env python3
"""Build the Windows installer: dist/GRIT-Film-Studio-windows-setup.exe (runs on a Windows machine, e.g. GitHub's).

The installer holds the studio's code, its own Python (with pywinpty for the AI sign-in) and a Start-menu shortcut.
Everything else (Node, ffmpeg, the video engine, voice tools, the AIs, Git Bash for Claude) is installed by the app
itself, from its Install button, into %USERPROFILE%\\.grit-film-studio, exactly as on the Mac.
It installs for the signed-in Windows account only (no admin), into %LOCALAPPDATA%\\Programs\\GRIT Film Studio.
Not code-signed yet, so Windows shows "Windows protected your PC" the first time: More info › Run anyway.

Version: from app.py, or FS_VERSION to build another one (the update test builds <version>.1).
"""
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUILD = os.path.join(ROOT, "build", "win")
DIST = os.environ.get("FS_OUT") or os.path.join(ROOT, "dist")
PY_URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/20241206/"
          "cpython-3.12.8%2B20241206-x86_64-pc-windows-msvc-install_only.tar.gz")


def app_version():
    return os.environ.get("FS_VERSION") or re.search(r'APP_VERSION = "([^"]+)"', open(os.path.join(ROOT, "app.py")).read()).group(1)


def prepare(version):
    """build/win: the studio's own Python (python/), the studio (studio/) and icon.ico. The website installer and the
    Microsoft Store package (build_msix.py) are both made from this folder."""
    shutil.rmtree(BUILD, ignore_errors=True)
    os.makedirs(BUILD)
    # 1. the studio's own Python, plus pywinpty (a real console for "claude auth login" / "codex login")
    arc = os.path.join(ROOT, "build", "python-win.tar.gz")
    if not os.path.exists(arc):
        urllib.request.urlretrieve(PY_URL, arc)
    with tarfile.open(arc) as t:
        t.extractall(BUILD)  # -> build/win/python
    py = os.path.join(BUILD, "python", "python.exe")
    subprocess.run([py, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-warn-script-location", "pywinpty"], check=True)
    for junk in ("Lib/test", "Lib/idlelib", "Lib/tkinter", "tcl", "Lib/turtledemo"):
        shutil.rmtree(os.path.join(BUILD, "python", junk), ignore_errors=True)
    # 2. the studio
    studio = os.path.join(BUILD, "studio")
    os.makedirs(studio)
    src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    src = re.sub(r'APP_VERSION = "[^"]+"', 'APP_VERSION = "%s"' % version, src, count=1)
    open(os.path.join(studio, "app.py"), "w", encoding="utf-8", newline="\n").write(src)
    shutil.copy2(os.path.join(ROOT, "engine_run.mjs"), studio)
    shutil.copy2(os.path.join(ROOT, "audio_in.py"), studio)
    shutil.copytree(os.path.join(ROOT, "sound"), os.path.join(studio, "sound"), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(os.path.join(ROOT, "ui"), os.path.join(studio, "ui"))
    # 3. the icon (the same one as the Mac app)
    sys.path.insert(0, os.path.join(ROOT, "packaging"))
    from build_app import icon
    png = os.path.join(ROOT, "build", "icon.png")
    icon(png)
    from PIL import Image
    Image.open(png).save(os.path.join(BUILD, "icon.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return png


def main():
    version = app_version()
    prepare(version)
    # 4. the installer (Inno Setup)
    iscc = shutil.which("iscc") or next((p for p in (r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe")
                                         if os.path.exists(p)), None)
    if not iscc:
        sys.exit("Inno Setup (ISCC.exe) isn't installed: choco install innosetup")
    os.makedirs(DIST, exist_ok=True)
    subprocess.run([iscc, "/Q", "/DAppVer=" + version, "/DSrc=" + BUILD, "/DOut=" + DIST,
                    os.path.join(ROOT, "packaging", "windows", "setup.iss")], check=True)
    out = os.path.join(DIST, "GRIT-Film-Studio-windows-setup.exe")
    print("built", out, os.path.getsize(out) // 1048576, "MB, version", version)


if __name__ == "__main__":
    main()
