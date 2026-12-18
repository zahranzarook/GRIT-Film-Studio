#!/usr/bin/env python3
"""Build the Microsoft Store package: dist/GRIT-Film-Studio-<version>.msix (runs on a Windows machine, e.g. GitHub's).

The same studio as the website installer (build_win.py's build/win: the studio's own Python, the studio, the icon),
packed as an MSIX with Microsoft's free Windows SDK tools (makepri, makeappx). The Store signs the package itself,
so nothing here needs a paid certificate. Inside the package the studio knows it came from the Store (app.py,
FROM_STORE): it never checks for or installs updates itself, the Store does. Everything the Install button sets up
(Node, ffmpeg, the engine, the AIs) still goes to %USERPROFILE%\\.grit-film-studio, as on the website version.

The package identity must match the app reserved in Partner Center (Product identity page):
  MSIX_NAME            Package/Identity/Name                 default GRITTechnologies.GRITFilmStudio (Partner Center, Store ID 9NNQJDFXWD3T)
  MSIX_PUBLISHER       Package/Identity/Publisher            default CN=8D454089-43B4-4933-BB7B-ED659440819C
  MSIX_PUBLISHER_NAME  Package/Properties/PublisherDisplayName
Without them it builds a test package (CN=GRIT Technologies) to try on a PC with SIGN_PFX (a self-signed certificate
whose subject is MSIX_PUBLISHER): the Store upload is the unsigned .msix.

Version: from app.py (or FS_VERSION); the Store wants four numbers with a 0 at the end, so 1.7.1 -> 1.7.1.0.
"""
import glob
import os
import shutil
import subprocess
import sys
from xml.sax.saxutils import escape, quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_win  # noqa: E402

ROOT, BUILD, DIST = build_win.ROOT, build_win.BUILD, build_win.DIST
PKG = os.path.join(ROOT, "build", "msix")
APP_ID = "GRITFilmStudio"
DESCRIPTION = "Paste a script or a topic, pick a video style, and AI writes the scenes, records the voice and renders a finished video."

# Started by the Store tile: python\pythonw.exe -m gritfs_launch. It finds the studio next to its own Python, so it
# doesn't depend on the folder Windows starts it in.
LAUNCHER = '''"""GRIT Film Studio, Microsoft Store tile: open the studio (the same as the website version's Start menu shortcut)."""
import os
import runpy
import sys

root = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))  # <package>\\python\\pythonw.exe -> <package>
app = os.path.join(root, "studio", "app.py")
os.chdir(root)
sys.argv = [app, "--launch"]
runpy.run_path(app, run_name="__main__")
'''

MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
         xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
         xmlns:uap10="http://schemas.microsoft.com/appx/manifest/uap/windows10/10"
         xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
         IgnorableNamespaces="uap uap10 rescap">
  <Identity Name={name} Publisher={publisher} Version={version} ProcessorArchitecture="x64" />
  <Properties>
    <DisplayName>GRIT Film Studio</DisplayName>
    <PublisherDisplayName>{publisher_name}</PublisherDisplayName>
    <Logo>assets\\StoreLogo.png</Logo>
    <Description>{description}</Description>
  </Properties>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0" MaxVersionTested="10.0.26100.0" />
  </Dependencies>
  <Resources>
    <Resource Language="en-us" />
  </Resources>
  <Applications>
    <Application Id="{app_id}" Executable="python\\pythonw.exe" EntryPoint="Windows.FullTrustApplication" uap10:Parameters="-m gritfs_launch">
      <uap:VisualElements DisplayName="GRIT Film Studio" Description={description_attr} BackgroundColor="transparent"
                          Square150x150Logo="assets\\Square150x150Logo.png" Square44x44Logo="assets\\Square44x44Logo.png">
        <uap:DefaultTile Wide310x150Logo="assets\\Wide310x150Logo.png" Square71x71Logo="assets\\SmallTile.png"
                         Square310x310Logo="assets\\LargeTile.png" ShortName="Film Studio" />
      </uap:VisualElements>
    </Application>
  </Applications>
  <Capabilities>
    <Capability Name="internetClient" />
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
</Package>
"""


def store_version(v):
    parts = [int(x) for x in v.split(".") if x.isdigit()][:3]
    parts += [0] * (3 - len(parts))
    return ".".join(str(x) for x in parts) + ".0"


def tiles(png, out):
    """Every tile and icon size Windows asks for, from the app icon. Plated tiles keep the icon at its natural size in
    the middle; the taskbar/Start list icons (targetsize, altform-unplated) fill their square."""
    from PIL import Image
    src = Image.open(png).convert("RGBA")
    os.makedirs(out, exist_ok=True)

    def put(name, w, h, fill=0.66):
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        side = int(min(w, h) * fill)
        icon = src.resize((side, side), Image.LANCZOS)
        im.paste(icon, ((w - side) // 2, (h - side) // 2), icon)
        im.save(os.path.join(out, name))

    for scale, f in ((100, 1), (125, 1.25), (150, 1.5), (200, 2), (400, 4)):
        put("Square150x150Logo.scale-%d.png" % scale, int(150 * f), int(150 * f))
        put("Wide310x150Logo.scale-%d.png" % scale, int(310 * f), int(150 * f))
        put("SmallTile.scale-%d.png" % scale, int(71 * f), int(71 * f))
        put("LargeTile.scale-%d.png" % scale, int(310 * f), int(310 * f))
        put("Square44x44Logo.scale-%d.png" % scale, int(44 * f), int(44 * f), 0.9)
        put("StoreLogo.scale-%d.png" % scale, int(50 * f), int(50 * f), 0.9)
    for size in (16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 256):
        put("Square44x44Logo.targetsize-%d.png" % size, size, size, 0.95)
        put("Square44x44Logo.targetsize-%d_altform-unplated.png" % size, size, size, 0.95)
        put("Square44x44Logo.targetsize-%d_altform-lightunplated.png" % size, size, size, 0.95)


def sdk_tool(name):
    """makeappx.exe / makepri.exe / signtool.exe from the newest Windows SDK on this PC (GitHub's Windows machines have it)."""
    found = shutil.which(name)
    if found:
        return found
    hits = sorted(glob.glob(r"C:\Program Files (x86)\Windows Kits\10\bin\10.*\x64\%s" % name))
    if not hits:
        sys.exit("%s not found: install the Windows 10/11 SDK" % name)
    return hits[-1]


def main():
    version = build_win.app_version()
    png = build_win.prepare(version)
    shutil.rmtree(PKG, ignore_errors=True)
    shutil.copytree(BUILD, PKG)
    # the Store tile's launcher, importable by the studio's own Python
    site = os.path.join(PKG, "python", "Lib", "site-packages")
    os.makedirs(site, exist_ok=True)
    open(os.path.join(site, "gritfs_launch.py"), "w", encoding="utf-8", newline="\n").write(LAUNCHER)
    for junk in glob.glob(os.path.join(PKG, "**", "__pycache__"), recursive=True):
        shutil.rmtree(junk, ignore_errors=True)
    # the manifest
    name = os.environ.get("MSIX_NAME") or "GRITTechnologies.GRITFilmStudio"
    publisher = os.environ.get("MSIX_PUBLISHER") or "CN=8D454089-43B4-4933-BB7B-ED659440819C"
    publisher_name = os.environ.get("MSIX_PUBLISHER_NAME") or "GRIT Technologies"
    manifest = MANIFEST.format(name=quoteattr(name), publisher=quoteattr(publisher), version=quoteattr(store_version(version)),
                               publisher_name=escape(publisher_name), description=escape(DESCRIPTION),
                               description_attr=quoteattr(DESCRIPTION), app_id=APP_ID)
    open(os.path.join(PKG, "AppxManifest.xml"), "w", encoding="utf-8").write(manifest)
    # tiles + resources.pri (indexed from a small folder holding only the manifest and the tiles, so the studio's
    # thousands of Python files don't end up in the resource index)
    pri = os.path.join(ROOT, "build", "msix-pri")
    shutil.rmtree(pri, ignore_errors=True)
    tiles(png, os.path.join(pri, "assets"))
    shutil.copy2(os.path.join(PKG, "AppxManifest.xml"), pri)
    makepri = sdk_tool("makepri.exe")
    cfg = os.path.join(ROOT, "build", "priconfig.xml")
    subprocess.run([makepri, "createconfig", "/cf", cfg, "/dq", "en-US", "/pv", "10.0.0", "/o"], check=True)
    subprocess.run([makepri, "new", "/pr", pri, "/cf", cfg, "/mn", os.path.join(pri, "AppxManifest.xml"),
                    "/of", os.path.join(PKG, "resources.pri"), "/o"], check=True)
    shutil.copytree(os.path.join(pri, "assets"), os.path.join(PKG, "assets"))
    # pack
    os.makedirs(DIST, exist_ok=True)
    out = os.path.join(DIST, "GRIT-Film-Studio-%s.msix" % version)
    subprocess.run([sdk_tool("makeappx.exe"), "pack", "/d", PKG, "/p", out, "/o"], check=True)
    print("built", out, os.path.getsize(out) // 1048576, "MB, version", store_version(version), "identity", name, publisher)
    # a signed copy to try on a PC (the Store upload stays the unsigned one above)
    pfx = os.environ.get("SIGN_PFX")
    if pfx:
        signed = out.replace(".msix", "-test-signed.msix")
        shutil.copy2(out, signed)
        subprocess.run([sdk_tool("signtool.exe"), "sign", "/fd", "SHA256", "/f", pfx, "/p", os.environ.get("SIGN_PFX_PASSWORD", ""), signed],
                       check=True)
        print("signed for testing:", signed)


if __name__ == "__main__":
    main()
