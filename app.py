#!/usr/bin/env python3
"""GRIT Film Studio: script in, styled film out.

A small local app for Zahran's Mac. Pick one of the explainer-video engine's styles, give a script (or a topic),
and Claude Code writes the film in code, checks every frame, and renders the MP4 with voice, sound and music.

Run:  python3 app.py            (opens http://127.0.0.1:8795)   ·   python3 app.py --launch  (what the Mac app runs)
The app installs everything else it needs into ~/.grit-film-studio/tools (Install button), then you connect Claude.
Standard library only; Python 3.9+.
"""
import base64
import datetime
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse, parse_qs

APP_VERSION = "1.9.8"
APP_DIR = os.path.dirname(os.path.abspath(__file__))
UI_DIR = os.path.join(APP_DIR, "ui")
HOME = os.path.expanduser(os.environ.get("FILM_STUDIO_HOME", "~/.grit-film-studio"))
ENGINE = os.path.join(HOME, "engine")
ENGINE_REPO = "https://github.com/doorlessai/explainer-video.git"
ENGINE_COMMIT = "87e202fa6ffae90bac864def87792cfb425f0c62"  # tested with this version
SETTINGS_FILE = os.path.join(HOME, "settings.json")
PORT = int(os.environ.get("FILM_STUDIO_PORT", "8795"))
KEYCHAIN_SERVICE = "GRIT Film Studio"
IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"
EXE = ".exe" if IS_WIN else ""


def _from_store():
    """True when this copy was installed from the Microsoft Store (it runs inside an MSIX package). The Store then
    delivers every update, so the studio never checks for or installs one itself. FILM_STUDIO_CHANNEL=store|web
    decides it in tests."""
    ch = os.environ.get("FILM_STUDIO_CHANNEL", "").strip().lower()
    if ch in ("store", "web"):
        return ch == "store"
    if not IS_WIN:
        return False
    try:
        import ctypes
        n = ctypes.c_uint32(0)
        # No package: APPMODEL_ERROR_NO_PACKAGE (15700). In a package, with no buffer: ERROR_INSUFFICIENT_BUFFER (122).
        return ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(n), None) != 15700
    except Exception:  # noqa: BLE001
        return False


FROM_STORE = _from_store()

# Text is UTF-8 everywhere. On Windows, Python would otherwise read files and the output of the programs it starts
# (the AI, node, ffmpeg) in the old Windows code page, and one emoji or curly quote ("'charmap' codec can't decode
# byte 0x90") would stop a video.
_utf8_popen_init = subprocess.Popen.__init__


def _utf8_popen(self, *a, **kw):
    if (kw.get("text") or kw.get("universal_newlines")) and not kw.get("encoding"):
        kw["encoding"] = "utf-8"
        kw.setdefault("errors", "replace")
    _utf8_popen_init(self, *a, **kw)


subprocess.Popen.__init__ = _utf8_popen
_builtin_open = open


def open(file, mode="r", *a, **kw):  # noqa: A001  (this module's text files are UTF-8)
    if "b" not in mode and "encoding" not in kw and len(a) < 2:
        kw["encoding"] = "utf-8"
        if "r" in mode and "+" not in mode:
            kw.setdefault("errors", "replace")
    return _builtin_open(file, mode, *a, **kw)


if IS_WIN:
    # On Windows the studio runs without a console (pythonw.exe). Each program it starts gets a console of its own that
    # is never shown, and everything that program starts (the engine's ffmpeg and Python) shares it, so no black
    # windows flash up during a render. A call that sets creationflags itself (the browser window, the updater) is left as is.
    _popen_init = subprocess.Popen.__init__

    def _quiet_popen(self, *a, **kw):
        kw.pop("start_new_session", None)
        if "creationflags" not in kw:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0  # SW_HIDE
            kw["creationflags"], kw["startupinfo"] = subprocess.CREATE_NEW_CONSOLE, si
        _popen_init(self, *a, **kw)
    subprocess.Popen.__init__ = _quiet_popen

GROUPS = {
    "01-product-launch": "Products & apps", "02-viral-shorts": "Viral shorts", "03-ai-tech": "AI & tech",
    "04-documentary": "True crime & investigations", "05-finance-maps": "Money, business & maps",
    "06-science-3d": "Science & how things work", "07-courses-books": "Mindset & books", "08-creative-brand": "Cinematic essays",
}
VOICES = [  # "kokoro:" voices are the studio's own (Kokoro, run on this computer, downloaded the first time one is used);
    # the others are edge-tts voices (Microsoft, need internet). sound/voice.py falls back from one kind to the other,
    # then to the computer's own voice.
    ("kokoro:af_heart", "Heart · US female · studio voice"), ("kokoro:af_bella", "Bella · US female · studio voice"),
    ("kokoro:am_michael", "Michael · US male · studio voice"), ("kokoro:am_fenrir", "Fenrir · US male, deep · studio voice"),
    ("kokoro:am_puck", "Puck · US male, upbeat · studio voice"), ("kokoro:bf_emma", "Emma · British female · studio voice"),
    ("kokoro:bm_george", "George · British male · studio voice"), ("kokoro:bm_fable", "Fable · British male, storyteller · studio voice"),
    ("en-US-ChristopherNeural", "Christopher · US, calm male"), ("en-US-AndrewNeural", "Andrew · US, warm male"),
    ("en-US-GuyNeural", "Guy · US, energetic male"), ("en-US-AriaNeural", "Aria · US, bright female"),
    ("en-US-JennyNeural", "Jenny · US, friendly female"), ("en-GB-RyanNeural", "Ryan · British male"),
    ("en-GB-SoniaNeural", "Sonia · British female"), ("en-AU-WilliamNeural", "William · Australian male"),
    ("en-IN-PrabhatNeural", "Prabhat · Indian male"), ("en-IN-NeerjaNeural", "Neerja · Indian female"),
]
DEFAULTS = {"library": os.path.expanduser("~/Videos/GRIT Film Studio" if IS_WIN else "~/Movies/GRIT Film Studio"), "connection": "subscription", "model": "",
            "voice": "en-US-ChristopherNeural", "aspect": "9:16", "seconds": 45,
            "ai": "", "ocModel": "opencode/big-pickle", "codexModel": ""}

# The AIs that can make films. Each must work on its own: write files, run the render, look at frames, fix problems.
AIS = [
    {"id": "claude", "name": "Claude", "badge": "Recommended",
     "line": "Best films. Your Claude Pro or Max plan, or an Anthropic API key. Claude's free plan doesn't include this."},
    {"id": "codex", "name": "ChatGPT (Codex)", "badge": "Free account works",
     "line": "Sign in with ChatGPT. Free accounts are included with small limits, so a long film may run out partway."},
    {"id": "opencode", "name": "OpenCode free models", "badge": "No account",
     "line": "Free open models, no sign-up. Quality varies and the free list changes. Free models may use your prompts for training."},
]


# ---------------------------------------------------------------- settings & storage
def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def settings():
    s = dict(DEFAULTS)
    s.update(load_json(SETTINGS_FILE, {}))
    return s


def projects_file():
    """The video list is the studio's own data (a fresh install starts with an empty list). Finished films are copied
    to the videos folder (Movies › GRIT Film Studio) and stay there."""
    return os.path.join(HOME, "projects.json")


LOCK = threading.Lock()


def projects():
    return load_json(projects_file(), [])


def save_project(p):
    with LOCK:
        allp = [x for x in projects() if x["id"] != p["id"]]
        allp.insert(0, p)
        save_json(projects_file(), allp)


def get_project(pid):
    return next((p for p in projects() if p["id"] == pid), None)


# ---------------------------------------------------------------- API key in the Mac Keychain (never in a file)
KEY_ENV = {"anthropic": "ANTHROPIC_API_KEY", "gemini": "GOOGLE_GENERATIVE_AI_API_KEY", "openrouter": "OPENROUTER_API_KEY"}


def _dpapi(data, encrypt):
    """Windows' own encryption for the signed-in Windows account (what Credential Manager uses)."""
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if encrypt else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):  # 0x1: no UI
        raise RuntimeError("Windows couldn't protect the key.")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


WIN_KEYS = os.path.join(HOME, "keys.json")


def key_get(account="anthropic"):
    if IS_WIN:
        v = load_json(WIN_KEYS, {}).get(account)
        try:
            return _dpapi(base64.b64decode(v), False).decode() if v else ""
        except Exception:  # noqa: BLE001
            return ""
    if not IS_MAC:
        return os.environ.get(KEY_ENV[account], "")
    r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account, "-w"],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def key_set(value, account="anthropic"):
    if IS_WIN:
        d = load_json(WIN_KEYS, {})
        d[account] = base64.b64encode(_dpapi(value.encode(), True)).decode()
        save_json(WIN_KEYS, d)
        return
    if not IS_MAC:
        raise RuntimeError("The Keychain is only on a Mac.")
    subprocess.run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", account, "-w", value],
                   check=True, capture_output=True)


def key_delete(account="anthropic"):
    if IS_WIN:
        d = load_json(WIN_KEYS, {})
        if d.pop(account, None) is not None:
            save_json(WIN_KEYS, d)
    if IS_MAC:
        subprocess.run(["security", "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account], capture_output=True)


# ---------------------------------------------------------------- styles
_STYLES = None


def styles():
    global _STYLES
    if _STYLES is None:
        out = []
        sdir = os.path.join(ENGINE, "styles")
        for sid in sorted(os.listdir(sdir)) if os.path.isdir(sdir) else []:
            d = load_json(os.path.join(sdir, sid, "style.json"), None)
            if not d:
                continue
            out.append({"id": sid, "name": d.get("titleEn", sid), "tagline": d.get("taglineEn", ""),
                        "group": d.get("station", ""), "groupName": GROUPS.get(d.get("station", ""), d.get("stationTitleEn", "")),
                        "order": d.get("order", 999), "palette": d.get("palette", [])[:6], "bestFor": d.get("bestForEn", []),
                        "aspects": d.get("supports", ["16:9", "9:16"]), "seconds": d.get("duration", 0),
                        "tech": d.get("tech", [])[:3]})
        out.sort(key=lambda x: x["order"])
        _STYLES = out
    return _STYLES


# ---------------------------------------------------------------- tools the app installs for itself
# Everything goes in ~/.grit-film-studio/tools, so nothing needs Homebrew, Terminal or admin rights.
TOOLS = os.path.join(HOME, "tools")
UPLOADS = os.path.join(HOME, "uploads")
AUDIO_TYPES = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".mp4", ".mov", ".m4v", ".webm")
BIN = os.path.join(TOOLS, "bin")
PYLIB = os.path.join(TOOLS, "pylib")
PKGS = os.path.join(TOOLS, "pkgs")
BROWSERS = os.path.join(TOOLS, "browsers")
NODE_VERSION = "22.12.0"
ENGINE_TARBALL = "https://codeload.github.com/doorlessai/explainer-video/tar.gz/" + ENGINE_COMMIT
LINKS = os.path.join(BIN, "links.json")  # Windows: no symlinks without admin rights, so a list of name -> program


def which(cmd):
    """Only the studio's own copy (~/.grit-film-studio/tools/bin). Programs already on the computer (its Node, Python,
    Chrome, Claude Code, Codex…) are never used, so nothing from outside the studio leaks in."""
    if IS_WIN:
        t = load_json(LINKS, {}).get(cmd)
        return t if t and os.path.exists(t) else None
    own = os.path.join(BIN, cmd)
    return own if os.path.exists(own) else None


# Windows: the studio runs under pythonw.exe (no console); tools get python.exe from the same folder.
PY_EXE = os.path.join(os.path.dirname(sys.executable), "python.exe") if IS_WIN else sys.executable
AI_HOME = os.path.join(HOME, "ai")  # the studio's own sign-ins, separate from any already on this computer
OUTSIDE_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY",
                "GOOGLE_GENERATIVE_AI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY")


def tool_env():
    """Environment for every tool the studio runs. Each AI only sees the sign-in or key given inside the studio:
    its own config folders under ~/.grit-film-studio/ai, and no API keys inherited from the computer."""
    env = dict(os.environ)
    for k in OUTSIDE_KEYS:
        env.pop(k, None)
    env["PYTHONUTF8"], env["PYTHONIOENCODING"] = "1", "utf-8"  # the studio's Python steps (voice, mix) speak UTF-8 too
    for name, var in (("claude", "CLAUDE_CONFIG_DIR"), ("codex", "CODEX_HOME")):
        d = os.path.join(AI_HOME, name)
        os.makedirs(d, exist_ok=True)
        env[var] = d
    for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"), ("XDG_STATE_HOME", "state")):  # OpenCode's folders
        d = os.path.join(AI_HOME, "opencode", sub)
        os.makedirs(d, exist_ok=True)
        env[var] = d
    env["PATH"] = os.pathsep.join([BIN] + [os.path.dirname(x) for x in (which("node"), which("ffmpeg")) if x] + [env.get("PATH", "/usr/bin:/bin")])
    env["PLAYWRIGHT_BROWSERS_PATH"] = BROWSERS
    ch = chrome_path()
    if ch:
        env["CHROME_PATH"] = ch
    if IS_WIN:
        env["EXPLAINER_PYTHON"] = PY_EXE  # the engine's audio and image scripts use the studio's Python…
        env["PYTHONPATH"] = PYLIB          # …with the packages Install put in tools/pylib
        env["PYTHONUTF8"] = "1"
        bash = os.path.join(TOOLS, "git", "bin", "bash.exe")
        if os.path.exists(bash):
            env["CLAUDE_CODE_GIT_BASH_PATH"] = bash  # Claude Code on Windows needs Git Bash
    return env


def run_ok(cmd, timeout=20, limit=200):
    """Runs a tool. The reply is cut to `limit` characters (for messages); pass limit=None to parse it (JSON)."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=tool_env())
        out = (r.stdout or r.stderr).strip()
        return r.returncode == 0, out if limit is None else out[:limit]
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:200]


def chrome_path():
    """The studio's own browser for rendering (downloaded by Install), never the Chrome on this computer.
    Asks the engine's Playwright where its browser is, so a change in its folder names can't break rendering."""
    return cached("chrome-path", 600, _chrome_path)


def _chrome_path():
    node = which("node")
    pw = os.path.join(ENGINE, "node_modules", "playwright-core")
    if not node or not os.path.isdir(pw):
        return None
    env = dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=BROWSERS)
    try:
        r = subprocess.run([node, "-e", "process.stdout.write(require(process.argv[1]).chromium.executablePath())", pw],
                           capture_output=True, text=True, timeout=30, env=env)
        p = r.stdout.strip()
    except Exception:  # noqa: BLE001
        return None
    return p if p and os.path.exists(p) else None


def tool(cmd):
    """The command line that starts one of the studio's tools. On Windows a tool that is a Node script runs through the
    studio's node.exe (never through a .cmd file, which would mangle long prompts)."""
    p = which(cmd)
    if not p:
        return [cmd]
    if IS_WIN and not p.lower().endswith(".exe"):
        return [which("node") or "node", p]
    return [p]


def link(target, name):
    os.makedirs(BIN, exist_ok=True)
    if IS_WIN:
        d = load_json(LINKS, {})
        d[name] = target
        save_json(LINKS, d)
        return
    dst = os.path.join(BIN, name)
    if os.path.lexists(dst):
        os.remove(dst)
    os.symlink(target, dst)


def download(url, dest):
    """curl ships with every Mac and uses the system's certificates."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.exists(url):  # tests can pass a local file
        shutil.copy2(url, dest)
        return
    curl = shutil.which("curl")
    if curl:
        subprocess.run([curl, "-fsSL", "--retry", "3", "-o", dest, url], check=True, capture_output=True, text=True, timeout=1800)
    else:
        import urllib.request
        urllib.request.urlretrieve(url, dest)


def untar(archive, dest, strip=1):
    import tarfile
    tmp = dest + ".part"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    with tarfile.open(archive) as t:
        for m in t.getmembers():
            parts = m.name.split("/")[strip:]
            if not parts or ".." in parts or m.name.startswith("/"):
                continue
            m.name = "/".join(parts)
            t.extract(m, tmp)
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(tmp, dest)


def unzip(archive, dest, strip=1):
    import zipfile
    tmp = dest + ".part"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    with zipfile.ZipFile(archive) as z:
        for m in z.infolist():
            parts = m.filename.replace("\\", "/").split("/")[strip:]
            if not parts or parts == [""] or ".." in parts:
                continue
            out = os.path.join(tmp, *parts)
            if m.is_dir():
                os.makedirs(out, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(m) as fi, open(out, "wb") as fo:
                shutil.copyfileobj(fi, fo)
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(tmp, dest)


CACHE = {}


def cached(key, ttl, fn):
    """Checks that start programs (node, python, claude…) are slow and heavy: run each at most once per ttl seconds."""
    hit = CACHE.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    CACHE[key] = (time.time(), val)
    return val


def bust():
    CACHE.clear()


def apple_silicon():
    if not IS_MAC:
        return False
    r = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True)
    return r.stdout.strip() == "1"


def node_ok():
    """Node 18+ built for this computer. An Intel Node on an Apple-silicon Mac runs through Rosetta and makes everything
    it installs (OpenCode, Codex…) Intel too, which is very slow, so the app installs its own instead."""
    node = which("node")
    if not node:
        return False, ""
    ok, out = run_ok([node, "-p", "process.version + ' ' + process.arch"])
    try:
        ver, arch = out.split()[:2]
        good = ok and int(ver.lstrip("v").split(".")[0]) >= 18
        if good and apple_silicon() and arch != "arm64":
            return False, out
        return good, out
    except ValueError:
        return False, out


def npm_cmd():
    npm = which("npm")
    if npm:
        return tool("npm")
    cli = os.path.join(TOOLS, "npm", "bin", "npm-cli.js")
    return [which("node"), cli] if os.path.exists(cli) else None


def py_wrapper():
    """`python3` for the engine's audio scripts: this app's Python plus the packages in tools/pylib."""
    if IS_WIN:
        return PY_EXE  # tool_env() gives it PYTHONPATH=tools/pylib and tells the engine to use it
    os.makedirs(BIN, exist_ok=True)
    w = os.path.join(BIN, "python3")
    body = '#!/bin/sh\nPYTHONPATH="%s${PYTHONPATH:+:$PYTHONPATH}" exec "%s" "$@"\n' % (PYLIB, sys.executable)
    if not os.path.exists(w) or open(w).read() != body:
        with open(w, "w") as f:
            f.write(body)
        os.chmod(w, 0o755)
    return w


def py_ok():
    return cached("py", 600, lambda: run_ok([py_wrapper(), "-c", "import numpy, scipy, edge_tts, PIL"], timeout=60)[0])


def claude_status():
    return cached("claude-auth", 3 if LOGIN.get("running") else 60, _claude_status)


def _claude_status():
    if not which("claude"):
        return {"installed": False, "loggedIn": False}
    # Whole reply: a signed-in status (email, organization, plan…) is longer than run_ok's usual 200-character cut,
    # and a cut reply isn't valid JSON, which made a successful sign-in look like "not signed in".
    ok, out = run_ok(tool("claude") + ["auth", "status", "--json"], timeout=20, limit=None)
    m = re.search(r"\{.*\}", out, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except ValueError:
        d = {}
    plan = str(d.get("subscriptionType") or d.get("plan") or "").strip()
    return {"installed": True, "loggedIn": bool(d.get("loggedIn")), "method": d.get("authMethod", ""),
            "email": d.get("email") or d.get("accountEmail") or "",
            "org": d.get("organizationName") or d.get("orgName") or "",
            "plan": (plan[:1].upper() + plan[1:] + " plan") if plan else ""}


STEPS = [("node", "Node.js"), ("ffmpeg", "ffmpeg (video tools)"), ("engine", "Video engine (132 styles)"),
         ("chrome", "Browser for rendering"), ("voice", "Voice & audio tools")]  # the AI is installed when you pick it


def step_ok(sid):
    return cached("step:" + sid, 600, lambda: _step_ok(sid))


def _step_ok(sid):
    if sid == "node":
        return node_ok()[0]
    if sid == "ffmpeg":
        return bool(which("ffmpeg") and which("ffprobe"))
    if sid == "engine":
        return os.path.exists(os.path.join(ENGINE, "core", "runtime", "stage.js")) and os.path.exists(os.path.join(ENGINE, "node_modules", "three"))
    if sid == "chrome":
        return bool(chrome_path())
    if sid == "voice":
        return py_ok()
    return False


SETUP = {"running": False, "steps": {}, "error": "", "done": False}


def setup_all():
    SETUP.update(running=True, error="", done=False, steps={k: "checking" for k, _ in STEPS})
    os.makedirs(TOOLS, exist_ok=True)
    bust()
    for sid, _ in STEPS:
        if step_ok(sid):
            SETUP["steps"][sid] = "done"
            continue
        SETUP["steps"][sid] = "installing"
        try:
            INSTALL[sid]()
            bust()
            if not step_ok(sid):
                raise RuntimeError("installed, but it doesn't start")
            SETUP["steps"][sid] = "done"
        except subprocess.CalledProcessError as e:
            SETUP["steps"][sid] = "failed"
            SETUP["error"] = "%s: %s" % (dict(STEPS)[sid], ((e.stderr or e.stdout or "") if isinstance(e.stderr, str) else str(e)).strip()[-400:] or str(e))
            break
        except Exception as e:  # noqa: BLE001
            SETUP["steps"][sid] = "failed"
            SETUP["error"] = "%s: %s" % (dict(STEPS)[sid], e)
            break
    global _STYLES
    _STYLES = None
    bust()
    SETUP.update(running=False, done=True)


def install_node():
    if IS_WIN:
        url = os.environ.get("FILM_STUDIO_NODE_ZIP") or "https://nodejs.org/dist/v{v}/node-v{v}-win-x64.zip".format(v=NODE_VERSION)
        arc = os.path.join(TOOLS, "node.zip")
        download(url, arc)
        unzip(arc, os.path.join(TOOLS, "node"))
        os.remove(arc)
        link(os.path.join(TOOLS, "node", "node.exe"), "node")
        link(os.path.join(TOOLS, "node", "node_modules", "npm", "bin", "npm-cli.js"), "npm")
        return
    arch = "arm64" if os.uname().machine in ("arm64", "aarch64") else "x64"
    plat = "darwin" if IS_MAC else "linux"
    url = os.environ.get("FILM_STUDIO_NODE_TGZ") or "https://nodejs.org/dist/v{v}/node-v{v}-{p}-{a}.tar.gz".format(v=NODE_VERSION, p=plat, a=arch)
    arc = os.path.join(TOOLS, "node.tgz")
    download(url, arc)
    untar(arc, os.path.join(TOOLS, "node"))
    os.remove(arc)
    link(os.path.join(TOOLS, "node", "bin", "node"), "node")
    npm = os.path.join(TOOLS, "node", "lib", "node_modules", "npm", "bin")
    if not os.path.exists(npm):  # a node build without npm (tests): fetch npm itself
        download("https://registry.npmjs.org/npm/-/npm-10.9.2.tgz", os.path.join(TOOLS, "npm.tgz"))
        untar(os.path.join(TOOLS, "npm.tgz"), os.path.join(TOOLS, "npm"))
        os.remove(os.path.join(TOOLS, "npm.tgz"))
        npm = os.path.join(TOOLS, "npm", "bin")
    import glob
    if apple_silicon() and glob.glob(os.path.join(PKGS, "node_modules", "*darwin-x64*")) + glob.glob(os.path.join(PKGS, "node_modules", "@*", "*darwin-x64*")):
        shutil.rmtree(PKGS, ignore_errors=True)  # Intel builds from an Intel Node: reinstalled natively on demand
        for name in ("claude", "codex", "opencode", "ffmpeg", "ffprobe"):
            lnk = os.path.join(BIN, name)
            if os.path.islink(lnk) and os.path.realpath(lnk).startswith(os.path.realpath(PKGS)):
                os.remove(lnk)
    for name in ("npm", "npx"):
        w = os.path.join(BIN, name)
        with open(w, "w") as f:
            f.write('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (os.path.join(BIN, "node"), os.path.join(npm, name + "-cli.js")))
        os.chmod(w, 0o755)


def npm_install(pkgs, cwd=None):
    os.makedirs(PKGS, exist_ok=True)
    args = npm_cmd() + ["install", "--no-audit", "--no-fund", "--loglevel=error"]
    if cwd is None:
        args += ["--prefix", PKGS] + pkgs
    subprocess.run(args, cwd=cwd or PKGS, check=True, capture_output=True, text=True, env=tool_env(), timeout=1800)


def install_ffmpeg():
    npm_install(["ffmpeg-static", "@ffprobe-installer/ffprobe"])
    nm = os.path.join(PKGS, "node_modules")
    link(os.path.join(nm, "ffmpeg-static", "ffmpeg" + EXE), "ffmpeg")
    import glob
    probe = glob.glob(os.path.join(nm, "@ffprobe-installer", "*", "ffprobe" + EXE))
    if not probe:
        raise RuntimeError("ffprobe didn't download")
    link(probe[0], "ffprobe")


def install_engine():
    src = os.environ.get("FILM_STUDIO_ENGINE_SRC")
    if src and os.path.isdir(src):  # tests: copy a local checkout
        shutil.rmtree(ENGINE, ignore_errors=True)
        shutil.copytree(src, ENGINE, ignore=shutil.ignore_patterns(".git", "node_modules", "studio"))
    else:
        arc = os.path.join(TOOLS, "engine.tgz")
        download(ENGINE_TARBALL, arc)
        untar(arc, ENGINE)
        os.remove(arc)
    npm_install(None, cwd=ENGINE)
    patch_engine()


# The engine's Easing has only some of the standard curves, and an AI often writes another common one
# (Easing.easeInOutQuad), which stops the whole film from rendering. Add the full standard set, and let any other
# easing name fall back to a smooth curve instead of breaking the scene.
EASING_MARK = "// GRIT Film Studio: full easing set"
EASING_PATCH = EASING_MARK + r"""
{
  const c = (t) => Math.min(1, Math.max(0, t));
  const outB = (x) => { const n = 7.5625, d = 2.75; if (x < 1 / d) return n * x * x; if (x < 2 / d) return n * (x -= 1.5 / d) * x + 0.75;
    if (x < 2.5 / d) return n * (x -= 2.25 / d) * x + 0.9375; return n * (x -= 2.625 / d) * x + 0.984375; };
  const base = {
    easeInSine: (t) => 1 - Math.cos((c(t) * Math.PI) / 2), easeOutSine: (t) => Math.sin((c(t) * Math.PI) / 2),
    easeInOutSine: (t) => -(Math.cos(Math.PI * c(t)) - 1) / 2,
    easeInQuad: (t) => c(t) ** 2, easeInOutQuad: (t) => { const x = c(t); return x < 0.5 ? 2 * x * x : 1 - (-2 * x + 2) ** 2 / 2; },
    easeInQuart: (t) => c(t) ** 4, easeInQuint: (t) => c(t) ** 5,
    easeInOutExpo: (t) => { const x = c(t); return x <= 0 ? 0 : x >= 1 ? 1 : x < 0.5 ? 2 ** (20 * x - 10) / 2 : (2 - 2 ** (-20 * x + 10)) / 2; },
    easeInCirc: (t) => 1 - Math.sqrt(1 - c(t) ** 2), easeOutCirc: (t) => Math.sqrt(1 - (c(t) - 1) ** 2),
    easeInOutCirc: (t) => { const x = c(t); return x < 0.5 ? (1 - Math.sqrt(1 - (2 * x) ** 2)) / 2 : (Math.sqrt(1 - (-2 * x + 2) ** 2) + 1) / 2; },
    easeInBack: (t, s = 1.70158) => { const x = c(t); return (s + 1) * x ** 3 - s * x * x; },
    easeInOutBack: (t, s = 1.70158) => { const x = c(t), k = s * 1.525; return x < 0.5 ? ((2 * x) ** 2 * ((k + 1) * 2 * x - k)) / 2
      : ((2 * x - 2) ** 2 * ((k + 1) * (x * 2 - 2) + k) + 2) / 2; },
    easeOutElastic: (t) => { const x = c(t); return x === 0 ? 0 : x === 1 ? 1 : 2 ** (-10 * x) * Math.sin((x * 10 - 0.75) * ((2 * Math.PI) / 3)) + 1; },
    easeOutBounce: (t) => outB(c(t)), easeInBounce: (t) => 1 - outB(1 - c(t)),
  };
  for (const [k, f] of Object.entries(base)) if (!(k in EasingBase)) EasingBase[k] = f;
  if (!EasingBase.easeInOut) EasingBase.easeInOut = EasingBase.easeInOutCubic;
  if (!EasingBase.easeOut) EasingBase.easeOut = EasingBase.easeOutCubic;
  if (!EasingBase.easeIn) EasingBase.easeIn = EasingBase.easeInCubic;
}
export const Easing = new Proxy(EasingBase, {
  get(o, k) {
    if (k in o || typeof k !== "string") return o[k];
    console.warn("Easing." + k + " doesn't exist; using a smooth curve instead");
    return /out/i.test(k) && !/inout/i.test(k) ? o.easeOutCubic : /^easein(?!out)/i.test(k) ? o.easeInCubic : o.easeInOutCubic;
  },
});
"""


def patch_engine():
    """Applied after installing the engine and before every job, so studios installed earlier get it too."""
    path = os.path.join(ENGINE, "core", "runtime", "motion.js")
    try:
        src = open(path, encoding="utf-8").read()
    except OSError:
        return
    if EASING_MARK in src or "export const Easing = {" not in src:
        return
    src = src.replace("export const Easing = {", "const EasingBase = {", 1)
    # add the patch straight after the Easing object closes
    i = src.index("const EasingBase = {")
    end = src.index("\n};", i) + 3
    src = src[:end] + "\n" + EASING_PATCH + src[end:]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(src)
    os.replace(tmp, path)


def install_chrome():
    cli = os.path.join(ENGINE, "node_modules", "playwright-core", "cli.js")
    subprocess.run([which("node"), cli, "install", "chromium"], check=True, capture_output=True, text=True, env=tool_env(), timeout=1800)


def install_voice():
    os.makedirs(PYLIB, exist_ok=True)
    r = subprocess.run([PY_EXE, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--target", PYLIB, "numpy", "scipy", "edge-tts", "pillow"],
                       capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout)[-400:])


INSTALL = {"node": install_node, "ffmpeg": install_ffmpeg, "engine": install_engine, "chrome": install_chrome,
           "voice": install_voice}


# ---------------------------------------------------------------- the AIs (each installed into the studio when you pick it)
AI_PKG = {"claude": ("@anthropic-ai/claude-code", "claude"), "codex": ("@openai/codex", "codex"), "opencode": ("opencode-ai", "opencode")}
AI_SETUP = {}  # ai id -> "installing" | "failed: …"


def install_ai(ai):
    pkg, binname = AI_PKG[ai]
    AI_SETUP[ai] = "installing"
    try:
        if IS_WIN and ai == "claude":
            install_git_bash()
        npm_install([pkg])
        if IS_WIN:
            pdir = os.path.join(PKGS, "node_modules", *pkg.split("/"))
            b = load_json(os.path.join(pdir, "package.json"), {}).get("bin")
            rel = b if isinstance(b, str) else (b or {}).get(binname)
            if not rel:
                raise RuntimeError("%s has no program to start" % pkg)
            link(os.path.normpath(os.path.join(pdir, rel)), binname)
        else:
            link(os.path.join(PKGS, "node_modules", ".bin", binname), binname)
        AI_SETUP.pop(ai, None)
        bust()
    except subprocess.CalledProcessError as e:
        AI_SETUP[ai] = "failed: " + ((e.stderr or "") if isinstance(e.stderr, str) else str(e)).strip()[-300:]
    except Exception as e:  # noqa: BLE001
        AI_SETUP[ai] = "failed: %s" % e


GIT_BASH_URL = "https://github.com/git-for-windows/git/releases/download/v2.56.1.windows.1/PortableGit-2.56.1-64-bit.7z.exe"


def install_git_bash():
    """Claude Code on Windows runs on Git Bash: a private copy of Git for Windows in the studio's folder (no admin)."""
    dest = os.path.join(TOOLS, "git")
    if os.path.exists(os.path.join(dest, "bin", "bash.exe")):
        return
    arc = os.path.join(TOOLS, "PortableGit.exe")
    download(os.environ.get("FILM_STUDIO_GIT_URL") or GIT_BASH_URL, arc)
    shutil.rmtree(dest, ignore_errors=True)
    subprocess.run([arc, "-o" + dest, "-y"], check=True, capture_output=True, timeout=1800)  # self-extracting, silent
    os.remove(arc)
    if not os.path.exists(os.path.join(dest, "bin", "bash.exe")):
        raise RuntimeError("Git Bash didn't unpack")


def codex_status():
    return cached("codex-auth", 3 if LOGIN.get("running") else 60, _codex_status)


def _codex_status():
    if not which("codex"):
        return {"installed": False, "loggedIn": False}
    ok, out = run_ok(tool("codex") + ["login", "status"])
    return {"installed": True, "loggedIn": ok and "not logged in" not in out.lower(), "detail": out}


OC_CONFIG = os.path.join(HOME, "opencode.json")


def oc_config():
    """OpenCode's permissions for film work: edit files, run only the engine's tools, nothing else."""
    # OpenCode applies the LAST matching rule, so the catch-all deny goes first and the allowed commands after it.
    allow = {"*": "deny"}
    allow.update({c: "allow" for c in ("ls *", "cat *", "head *", "grep *")})  # reading only: the studio runs the engine
    save_json(OC_CONFIG, {"$schema": "https://opencode.ai/config.json", "autoupdate": False,
                          "permission": {"edit": "allow", "bash": allow, "webfetch": "deny", "external_directory": "deny"}})
    return OC_CONFIG


def oc_models():
    return cached("oc-models", 900, _oc_models)


def _oc_models():
    if not which("opencode"):
        return []
    out = []
    for prov in ("opencode", "google", "openrouter"):
        if prov == "google" and not key_get("gemini"):
            continue
        if prov == "openrouter" and not key_get("openrouter"):
            continue
        try:
            r = subprocess.run(tool("opencode") + ["models", prov], capture_output=True, text=True, timeout=60, env=ai_env())
            txt = r.stdout
        except Exception:  # noqa: BLE001
            txt = ""
        for line in txt.splitlines():
            m = line.strip()
            if not m.startswith(prov + "/"):
                continue
            free = m.endswith("-free") or m.endswith(":free") or m == "opencode/big-pickle"
            if prov == "openrouter" and not free:
                continue
            if prov == "opencode" and not free:
                continue
            out.append({"id": m, "free": free or prov == "google", "provider": prov})
    return out


# ---------------------------------------------------------------- updates, inside the app (like GRIT AI Office)
# Every release publishes latest.json next to the app (version, what's new, the zip, its SHA-256 and size).
# The studio checks it every few hours, tells you once per version (a Mac notification and a bar in the window),
# and on "Update now" downloads the zip, checks it, puts the new version in place of this one and reopens it.
# Your sign-ins, keys, settings, history and videos stay: the app is replaced in the same folder.
UPDATE_URL = os.environ.get("FILM_STUDIO_UPDATE_URL") or \
    "https://github.com/zahranzarook/GRIT-Film-Studio/releases/latest/download/latest.json"
UPDATE = {"checked": 0, "latest": None, "error": ""}
UPD_INSTALL = {"state": "", "done": 0, "total": 0, "error": ""}  # state: downloading · installing · restarting · error
BUNDLE_ID = "io.grittech.filmstudio"


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:4])


def gemini_key_check(key):
    """Ask Google whether a Gemini key works (it lists the models the key may use). Returns "" when it works,
    "invalid" when Google turns it down, or another reason when Google couldn't be reached."""
    curl = _curl()
    if not curl:
        return ""  # no way to ask: keep the key, a video will tell
    try:
        r = subprocess.run([curl, "-s", "-m", "20", "-o", os.devnull, "-w", "%{http_code}", "-H", "x-goog-api-key: " + key,
                            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1"],
                           capture_output=True, text=True, timeout=30)
        code = (r.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return "Google couldn't be reached"
    if code == "200":
        return ""
    if code in ("400", "401", "403"):
        return "invalid"
    return "Google couldn't be reached (%s)" % (code or "no answer")


def best_gemini(ids):
    """The Gemini model to make videos with on a free key: the newest Flash (Pro's free daily limit is very small)."""
    def ver(m):
        g = re.search(r"gemini-(\d+(?:\.\d+)?)", m)
        return float(g.group(1)) if g else 0.0
    skip = ("lite", "tts", "image", "embed", "live", "audio", "thinking", "exp", "learnlm", "gemma")
    ok = [m for m in ids if "gemini" in m and not any(x in m.split("/")[-1] for x in skip)]
    flash = [m for m in ok if "flash" in m]
    pick = sorted(flash or ok, key=lambda m: ("preview" not in m, ver(m)))  # stable before preview, then newest
    return pick[-1] if pick else ""


def _curl():
    return "/usr/bin/curl" if os.path.exists("/usr/bin/curl") else shutil.which("curl")


def _download_ok(url):
    """Only the official release downloads, or a local test server when the update address was set for a test."""
    if url.startswith("https://github.com/zahranzarook/") or url.startswith("https://objects.githubusercontent.com/"):
        return True
    return bool(os.environ.get("FILM_STUDIO_UPDATE_URL")) and url.startswith(("http://127.0.0.1:", "https://"))


def check_updates(force=False):
    if FROM_STORE:  # the Microsoft Store updates this copy
        return UPDATE
    if not force and time.time() - UPDATE["checked"] < 6 * 3600:
        return UPDATE
    UPDATE["checked"] = time.time()
    curl = _curl()
    if not curl:
        UPDATE.update(error="Couldn't check for updates on this Mac.")
        return UPDATE
    try:
        r = subprocess.run([curl, "-fsSL", "--max-time", "15", "-A", "GRIT-Film-Studio/" + APP_VERSION, UPDATE_URL],
                           capture_output=True, text=True, timeout=25)
        if r.returncode:
            why = {6: "offline", 7: "offline", 28: "no answer in time", 22: "not found"}.get(r.returncode, "no answer")
            raise RuntimeError("%s; curl %d: %s" % (why, r.returncode, (r.stderr or "").strip()[:80]))
        d = json.loads(r.stdout[:200_000])
        if not (isinstance(d, dict) and d.get("version") and _download_ok(str(d.get("download") or ""))):
            raise RuntimeError("unreadable answer")
        UPDATE.update(latest=d, error="")
    except Exception as e:  # noqa: BLE001
        UPDATE.update(error="Couldn't check for updates (%s)." % (str(e)[:140] or "offline"))
    notify_update()
    return UPDATE


def update_available():
    d = UPDATE.get("latest")
    return d if d and vtuple(d.get("version")) > vtuple(APP_VERSION) else None


def notify_update():
    """Once per new version: a Mac notification, so it's seen even with the window in the background."""
    d = update_available()
    if not d or not IS_MAC:
        return
    if os.environ.get("FILM_STUDIO_BUNDLE"):
        # Opened from the Mac app: the app posts the notification itself. One sent from here (osascript) belongs to
        # Script Editor, so clicking it opened Script Editor instead of the studio.
        return
    s = load_json(SETTINGS_FILE, {})
    if s.get("notifiedVersion") == d["version"]:
        return
    s["notifiedVersion"] = d["version"]
    save_json(SETTINGS_FILE, s)
    msg = "Version %s is ready. Open GRIT Film Studio and click Update now." % d["version"]
    subprocess.Popen(["osascript", "-e", 'display notification "%s" with title "GRIT Film Studio update"' % msg.replace('"', "'")],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def app_bundle():
    """The .app this studio was opened from (start.sh says where), if it can be replaced in place.
    Windows: the folder the installer put the studio in (it holds the uninstaller)."""
    p = os.environ.get("FILM_STUDIO_BUNDLE") or ""
    if IS_WIN:
        return p if p and os.path.exists(os.path.join(p, "unins000.exe")) else ""
    if not (IS_MAC and p.endswith(".app") and os.path.isdir(os.path.join(p, "Contents"))):
        return ""
    return p


def cant_install_reason():
    p = app_bundle()
    if not p:
        return "This copy can't update itself. Download the new version below."
    if IS_WIN:
        return ""
    if "/AppTranslocation/" in p:
        return "Move GRIT Film Studio into Applications first (macOS runs it from a temporary place until then)."
    if not (os.access(p, os.W_OK) and os.access(os.path.dirname(p), os.W_OK)):
        return "This Mac account can't change the app in %s. Download the new version below." % os.path.dirname(p)
    return ""


def update_available_here():
    """The newest version, with the download for this kind of computer (latest.json lists Mac and Windows)."""
    d = update_available()
    if d and IS_WIN:
        w = d.get("windows") or {}
        return dict(d, **w) if _download_ok(str(w.get("download") or "")) else None
    return d


def update_state():
    if FROM_STORE:
        return {"current": APP_VERSION, "available": False, "store": True, "source": "Microsoft Store", "latest": "", "notes": "",
                "page": "", "canInstall": False, "why": "", "checked": 0, "error": "", "install": dict(UPD_INSTALL)}
    d = update_available_here()
    return {"current": APP_VERSION, "available": bool(d), "source": UPDATE_URL, "latest": (d or {}).get("version", ""),
            "notes": (d or {}).get("notes", ""), "page": (d or {}).get("page", ""),
            "canInstall": not cant_install_reason(), "why": cant_install_reason(),
            "checked": UPDATE["checked"], "error": UPDATE["error"], "install": dict(UPD_INSTALL)}


def install_update():
    if UPD_INSTALL["state"] in ("downloading", "installing", "restarting"):
        return
    if FROM_STORE:
        raise RuntimeError("The Microsoft Store updates GRIT Film Studio for you.")
    d = update_available_here()
    if not d:
        raise RuntimeError("You already have the newest version.")
    why = cant_install_reason()
    if why:
        raise RuntimeError(why)
    if any(j["status"] in ("queued", "working") for j in JOBS.values()):
        raise RuntimeError("A video is being made. Update when it's finished.")
    UPD_INSTALL.update(state="downloading", done=0, total=int(d.get("size") or 0), error="")
    threading.Thread(target=_install, args=(d,), daemon=True).start()


def _install(d):
    import hashlib
    import plistlib
    try:
        folder = os.path.join(HOME, "updates")
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        z = os.path.join(folder, "setup.exe" if IS_WIN else "update.zip")
        proc = subprocess.Popen([_curl(), "-fsSL", "--retry", "3", "-A", "GRIT-Film-Studio/" + APP_VERSION, "-o", z, d["download"]],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        while proc.poll() is None:
            UPD_INSTALL["done"] = os.path.getsize(z) if os.path.exists(z) else 0
            time.sleep(0.4)
        if proc.returncode:
            raise RuntimeError("the download didn't finish (check your internet connection)")
        UPD_INSTALL["done"] = os.path.getsize(z)
        h = hashlib.sha256()
        with open(z, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if not d.get("sha256") or h.hexdigest() != str(d["sha256"]).lower():
            raise RuntimeError("the download didn't match the published file, so it wasn't installed")
        UPD_INSTALL["state"] = "installing"
        if IS_WIN:
            # The new installer runs silently into the same folder: it first waits for this studio to stop (its
            # PrepareToInstall), replaces the files, then starts the studio again; the open window reloads itself.
            # Settings, sign-ins, tools and videos stay. Its log: updates\setup.log.
            print("update: running the installer for", d["version"], flush=True)
            UPD_INSTALL["state"] = "restarting"
            subprocess.Popen([z, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/LOG=" + os.path.join(folder, "setup.log")],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=0x00000200, cwd=folder)  # CREATE_NEW_PROCESS_GROUP
            threading.Timer(0.8, lambda: os._exit(0)).start()
            return
        new = os.path.join(folder, "new")
        r = subprocess.run(["ditto", "-x", "-k", z, new], capture_output=True, timeout=300)
        apps = [x for x in os.listdir(new) if x.endswith(".app")] if not r.returncode else []
        if not apps:
            raise RuntimeError("the download has no app inside")
        app = os.path.join(new, apps[0])
        info = plistlib.load(open(os.path.join(app, "Contents", "Info.plist"), "rb"))
        if info.get("CFBundleIdentifier") != BUNDLE_ID or info.get("CFBundleShortVersionString") != d["version"]:
            raise RuntimeError("the download isn't GRIT Film Studio %s" % d["version"])
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", app], capture_output=True, timeout=120)
        script = _swap_script(app_bundle(), app, d["version"])
        UPD_INSTALL["state"] = "restarting"
        threading.Timer(1.5, lambda: subprocess.Popen(["/bin/sh", script], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                      stderr=subprocess.DEVNULL, start_new_session=True, cwd=HOME)).start()
    except Exception as e:  # noqa: BLE001
        print("update failed:", repr(e), flush=True)
        UPD_INSTALL.update(state="error", error="Couldn't install the update: %s." % (str(e)[:160] or "unknown problem"))


def _swap_script(dest, new, version):
    """Runs on its own after the studio closes: quit the app, replace it in the same folder, open it again.
    Replacing the contents (not moving the folder) keeps it the same app to macOS and to the studio, so nothing is
    reset; the "updating" mark tells the new version this is an update, not a reinstall."""
    q = lambda x: "'" + x.replace("'", "'\\''") + "'"
    path = os.path.join(HOME, "updates", "swap.sh")
    with open(path, "w") as f:
        f.write("""#!/bin/sh
# GRIT Film Studio update to %(ver)s: close the app, put the new version in its place, open it again.
DEST=%(dest)s; NEW=%(new)s; DATA=%(data)s; LOG="$DATA/launcher.log"
echo "$(date) update: installing %(ver)s into $DEST" >>"$LOG"
touch "$DATA/updating"
curl -s -m 3 -X POST -H 'Content-Type: application/json' -d '{"force": true}' http://127.0.0.1:%(port)d/api/app/quit >/dev/null 2>&1
pkill -TERM -f "$DEST/Contents/MacOS/" >/dev/null 2>&1
n=0; while pgrep -f "$DEST/Contents/MacOS/" >/dev/null 2>&1 && [ $n -lt 30 ]; do sleep 0.3; n=$((n+1)); done
pkill -9 -f "$DEST/Contents/MacOS/" >/dev/null 2>&1
n=0; while curl -s -m 1 http://127.0.0.1:%(port)d/api/ping 2>/dev/null | grep -q grit-film-studio && [ $n -lt 40 ]; do sleep 0.3; n=$((n+1)); done
if rsync -a --delete "$NEW/" "$DEST/" >>"$LOG" 2>&1; then
  echo "$(date) update: replaced in place" >>"$LOG"
else
  OLD="$DEST.old"; rm -rf "$OLD"
  if mv "$DEST" "$OLD" && mv "$NEW" "$DEST"; then rm -rf "$OLD"; echo "$(date) update: swapped" >>"$LOG"
  else [ -d "$DEST" ] || mv "$OLD" "$DEST"; echo "$(date) update: FAILED, kept the old version" >>"$LOG"; rm -f "$DATA/updating"; fi
fi
rm -rf %(folder)s/new %(folder)s/update.zip
open "$DEST"
""" % {"ver": version, "dest": q(dest), "new": q(new), "data": q(HOME), "bid": BUNDLE_ID, "port": PORT,
       "folder": q(os.path.join(HOME, "updates"))})
    os.chmod(path, 0o755)
    return path


def keep_checking():
    """Look for a new version at start and every few hours while the studio is open."""
    time.sleep(5)
    while True:
        check_updates()
        time.sleep(3 * 3600 + 60)


# ---------------------------------------------------------------- unlock all styles ($9.99 once, no account)
# 10 styles are free for everyone. One payment through Ziina (pay.grittech.io/film/...) unlocks every style, and
# every new one, on this Mac. The payment server answers with a note signed by GRIT's Ed25519 key over
# "GRIT Film Studio unlock\n" + JSON {v, p, d (this Mac), o (order), i}; the app checks the signature itself,
# so the unlock works offline and can't be copied to another Mac. The device id is a hash of the Mac's
# hardware id, never the id itself. Reinstalling on the same Mac restores the unlock by itself.
FREE_STYLES = ("pricing-tier-magnet", "infographics-flat-motion", "ai-risk-creature-fable", "coldfusion-empire",
               "geo-puzzle-diagram", "science-scale-journeys", "illustrated-civilization-story", "sports-telestrator",
               "spatial-command-k", "day30-challenge-tracker")  # picked at random, the same for everyone
UNLOCK_PRICE = "$9.99"
PAY_URL = os.environ.get("FILM_STUDIO_PAY_URL", "https://pay.grittech.io").rstrip("/")
UNLOCK_KEY = os.environ.get("FILM_STUDIO_UNLOCK_KEY", "32247c0383a679f443c32f7b6f775a90c5055c62c23dc73ec7cd04b6688427d2")
UNLOCK_DOMAIN = b"GRIT Film Studio unlock\n"
UNLOCK_FILE = os.path.join(HOME, "unlock.json")
RECHECK_DAYS = 3  # a refunded order locks the extra styles again the next time the Mac is online
PAY = {"state": "", "order": "", "url": "", "error": "", "started": 0}  # state: waiting · done · error


# Ed25519 signature check (RFC 8032), pure Python so the app needs nothing extra.
_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _xrecover(y, sign):
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _I % _P
    if (x * x - x2) % _P:
        return None
    return _P - x if (x & 1) != sign else x


def _decode_point(b):
    if len(b) != 32:
        return None
    y = int.from_bytes(b, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    if y >= _P:
        return None
    x = _xrecover(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def _add(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    A, B = (y1 - x1) * (y2 - x2) % _P, (y1 + x1) * (y2 + x2) % _P
    C, Dd = t1 * 2 * _D * t2 % _P, z1 * 2 * z2 % _P
    E, F, G, H = B - A, Dd - C, Dd + C, B + A
    return (E * F % _P, G * H % _P, F * G % _P, E * H % _P)


def _mul(s, pt):
    q = (0, 1, 1, 0)
    while s:
        if s & 1:
            q = _add(q, pt)
        pt = _add(pt, pt)
        s >>= 1
    return q


def _same(a, b):
    return (a[0] * b[2] - b[0] * a[2]) % _P == 0 and (a[1] * b[2] - b[1] * a[2]) % _P == 0


_GY = 4 * pow(5, _P - 2, _P) % _P
_G = (_xrecover(_GY, 0), _GY, 1, _xrecover(_GY, 0) * _GY % _P)


def ed25519_ok(pub, msg, sig):
    try:
        A, R = _decode_point(pub), _decode_point(sig[:32])
        s = int.from_bytes(sig[32:64], "little")
        if A is None or R is None or len(sig) != 64 or s >= _L:
            return False
        h = int.from_bytes(hashlib.sha512(sig[:32] + pub + msg).digest(), "little") % _L
        return _same(_mul(s, _G), _add(R, _mul(h, A)))
    except Exception:  # noqa: BLE001
        return False


def _b64u(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


_DEVICE = {}


def device_id():
    """An anonymous id for this Mac: a hash of its hardware id (the hardware id itself never leaves the Mac)."""
    if "id" not in _DEVICE:
        raw = os.environ.get("FILM_STUDIO_DEVICE_SEED", "")
        if not raw and IS_WIN:
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                                    winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                    raw = winreg.QueryValueEx(k, "MachineGuid")[0]
            except OSError:
                raw = ""
        if not raw and IS_MAC:
            r = run_ok(["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], limit=None)
            m = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', r[1] if r else "")
            raw = m.group(1) if m else ""
        if not raw:  # no hardware id (not a Mac): a random id kept in the studio folder
            f = os.path.join(HOME, "device")
            try:
                raw = open(f).read().strip()
            except OSError:
                raw = uuid.uuid4().hex
                os.makedirs(HOME, exist_ok=True)
                open(f, "w").write(raw)
        _DEVICE["id"] = hashlib.sha256(("grit-film-studio:" + raw).encode()).hexdigest()
    return _DEVICE["id"]


def unlock_note_ok(note):
    """The order number if `note` is a real unlock for this Mac, else None."""
    try:
        body, sig = str(note).split(".")
        raw = _b64u(body)
        if not ed25519_ok(bytes.fromhex(UNLOCK_KEY), UNLOCK_DOMAIN + raw, _b64u(sig)):
            return None
        d = json.loads(raw)
        return d.get("o") or "?" if d.get("p") == "grit-film-studio" and d.get("d") == device_id() else None
    except Exception:  # noqa: BLE001
        return None


def unlocked():
    return bool(unlock_note_ok(load_json(UNLOCK_FILE, {}).get("note")))


def locked(style_id):
    return style_id not in FREE_STYLES and not unlocked()


def pay_call(path, body):
    curl = _curl()
    if not curl:
        raise RuntimeError("This Mac can't reach the payment page.")
    r = subprocess.run([curl, "-sS", "--max-time", "20", "-A", "GRIT-Film-Studio/" + APP_VERSION, "-H", "Content-Type: application/json",
                        "-X", "POST", "--data-binary", "@-", "-w", "\n%{http_code}", PAY_URL + path],
                       input=json.dumps(body), capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise RuntimeError("You seem to be offline. Check the internet and try again.")
    text, _, code = r.stdout.rpartition("\n")
    try:
        d = json.loads(text[:100_000])
    except ValueError:
        d = {}
    if not code.startswith("2"):
        raise RuntimeError(d.get("error") or "The payment server didn't answer. Try again in a minute.")
    return d


def take_answer(d):
    """Keep a signed unlock from the payment server; drop ours if the order was refunded. True when unlocked."""
    if d.get("status") == "paid" and unlock_note_ok(d.get("unlock")):
        save_json(UNLOCK_FILE, {"note": d["unlock"], "order": d.get("order", ""), "checked": time.time()})
        return True
    if d.get("status") == "refunded":
        try:
            os.remove(UNLOCK_FILE)
        except OSError:
            pass
    return False


def unlock_state():
    u = load_json(UNLOCK_FILE, {})
    order = unlock_note_ok(u.get("note"))
    return {"unlocked": bool(order), "order": order or "", "price": UNLOCK_PRICE, "free": list(FREE_STYLES),
            "pay": {k: PAY[k] for k in ("state", "order", "error")}}


def buy():
    """Open the Ziina payment page in the browser, then wait for the payment in the background."""
    d = pay_call("/film/checkout", {"device": device_id()})
    if d.get("paid"):
        take_answer(pay_call("/film/unlock", {"device": device_id()}))
        return
    url = d.get("url") or ""
    if not url.startswith("https://"):
        raise RuntimeError("The payment page could not open. Please try again in a minute.")
    PAY.update(state="waiting", order=d.get("order", ""), url=url, error="", started=time.time())
    open_link(url)
    threading.Thread(target=_wait_for_payment, daemon=True).start()


def _wait_for_payment():
    started = PAY["started"]
    while PAY["started"] == started and time.time() - started < 45 * 60:
        time.sleep(4)
        try:
            d = pay_call("/film/unlock", {"device": device_id()})
        except Exception:  # noqa: BLE001
            continue
        if take_answer(d):
            PAY.update(state="done", error="")
            return
        if d.get("status") in ("failed", "canceled"):
            PAY.update(state="error", error="The payment didn't go through, so nothing was charged. Press Unlock to try again.")
            return
    if PAY["started"] == started and PAY["state"] == "waiting":
        PAY.update(state="", error="")


def keep_unlock():
    """At start: restore a purchase made on this Mac before a reinstall. Every few days: notice refunds."""
    while True:
        u = load_json(UNLOCK_FILE, {})
        due = not unlocked() and not u.get("tried") or unlocked() and time.time() - u.get("checked", 0) > RECHECK_DAYS * 86400
        if due:
            try:
                d = pay_call("/film/unlock", {"device": device_id()})
                if not take_answer(d) and not unlocked() and d.get("status") != "refunded":
                    save_json(UNLOCK_FILE, {"tried": time.time()})
            except Exception:  # noqa: BLE001
                pass
        time.sleep(6 * 3600)


# ---------------------------------------------------------------- connecting (Claude or ChatGPT sign-in)
LOGIN = {"proc": None, "fd": None, "url": "", "running": False, "error": "", "ai": ""}


class WinLogin:
    """Windows: the sign-in runs in a real console (ConPTY, through pywinpty) so it behaves as in a terminal."""

    def __init__(self, cmd, env):
        from winpty import PtyProcess
        self.p = PtyProcess.spawn(cmd, env=env, dimensions=(40, 200))
        self.pid = self.p.pid

    def poll(self):
        return None if self.p.isalive() else (self.p.exitstatus or 0)

    def wait(self):
        while self.p.isalive():
            time.sleep(0.3)

    def read(self):
        try:
            return self.p.read(4096)
        except EOFError:
            return ""

    def write(self, text):
        self.p.write(text)

    def stop(self):
        try:
            self.p.terminate(force=True)
        except Exception:  # noqa: BLE001
            pass


def login_start(ai="claude"):
    login_stop()
    if not which("claude" if ai == "claude" else "codex"):
        raise RuntimeError("Install first: it isn't installed yet.")
    cmd = tool("claude") + ["auth", "login"] if ai == "claude" else tool("codex") + ["login"]
    if IS_WIN:
        proc, master = WinLogin(cmd, tool_env()), None
        read = proc.read
    else:
        import pty
        master, slave = pty.openpty()
        proc = subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave, env=tool_env(), start_new_session=True, close_fds=True)
        os.close(slave)

        def read():
            try:
                return os.read(master, 4096).decode("utf-8", "replace")
            except OSError:
                return ""
    LOGIN.update(proc=proc, fd=master, url="", running=True, error="", ai=ai)

    def reader():
        buf = ""
        while True:
            chunk = read()
            if not chunk:
                break
            buf = (buf + chunk)[-20000:]
            clean = re.sub(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\)", " ", buf)
            clean = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", clean)
            m = re.findall(r"https://\S+?(?=\s|$)", clean)
            if m and not LOGIN["url"]:
                LOGIN["url"] = m[0]
        proc.wait()
        # Forget the "not signed in" answers from while the sign-in was going, before saying it has finished,
        # so the next check reads the new sign-in instead of a minute-old answer.
        CACHE.pop("claude-auth", None)
        CACHE.pop("codex-auth", None)
        LOGIN["running"] = False
    threading.Thread(target=reader, daemon=True).start()


def login_code(code):
    if not LOGIN["running"] or (LOGIN["fd"] is None and not isinstance(LOGIN.get("proc"), WinLogin)):
        raise RuntimeError("Start the sign-in first.")
    if isinstance(LOGIN["proc"], WinLogin):
        LOGIN["proc"].write(code.strip() + "\r")
    else:
        os.write(LOGIN["fd"], (code.strip() + "\r").encode())


def kill_tree(proc, gentle=False):
    """Stop a program and everything it started (macOS: its process group; Windows: its process tree)."""
    if proc is None or proc.poll() is not None:
        return
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=30)
            return
        if gentle:
            os.killpg(proc.pid, signal.SIGINT)
            time.sleep(2)
            if proc.poll() is not None:
                return
        os.killpg(proc.pid, signal.SIGTERM)
    except (OSError, subprocess.SubprocessError):
        pass


def login_stop():
    p = LOGIN.get("proc")
    if isinstance(p, WinLogin):
        p.stop()
    elif p and p.poll() is None:
        kill_tree(p)
    if LOGIN.get("fd") is not None:
        try:
            os.close(LOGIN["fd"])
        except OSError:
            pass
    LOGIN.update(proc=None, fd=None, running=False)


def key_check(k):
    """Free check: list models with the key. Returns (ok, message)."""
    curl = shutil.which("curl")
    if not curl:
        return True, "Saved (couldn't test it on this computer)."
    r = subprocess.run([curl, "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "20", "-H", "@-",
                        "https://api.anthropic.com/v1/models"], input="x-api-key: %s\nanthropic-version: 2023-06-01\n" % k,
                       capture_output=True, text=True)
    code = r.stdout.strip()
    if code == "200":
        return True, "Key works."
    if code in ("401", "403"):
        return False, "Anthropic didn't accept that key. Check it in the Claude Console."
    return True, "Saved, but couldn't reach Anthropic to test it (code %s)." % (code or "none")


def ai_env():
    env = tool_env()
    for acct in ("gemini", "openrouter"):
        k = key_get(acct)
        if k:
            env[KEY_ENV[acct]] = k
    env["OPENCODE_CONFIG"] = OC_CONFIG
    return env


def connection():
    s = settings()
    ai = s.get("ai") or ""
    if not ai:
        return {"ai": "", "mode": "", "ok": False, "installed": False, "detail": "Pick an AI"}
    if ai == "claude" and not which("claude"):
        return {"ai": "claude", "mode": s["connection"], "ok": False, "installed": False, "detail": "Not installed yet"}
    if ai == "codex":
        st = codex_status()
        return {"ai": ai, "mode": "chatgpt", "ok": st["loggedIn"], "installed": st["installed"],
                "detail": "Signed in with ChatGPT" if st["loggedIn"] else ("Not signed in yet" if st["installed"] else "Not installed yet")}
    if ai == "opencode":
        inst = bool(which("opencode"))
        return {"ai": ai, "mode": "free", "ok": inst, "installed": inst, "model": s.get("ocModel"),
                "keys": {"gemini": bool(key_get("gemini")), "openrouter": bool(key_get("openrouter"))},
                "detail": ("Model: " + (s.get("ocModel") or "")) if inst else "Not installed yet"}
    if s["connection"] == "apikey":
        ok = bool(key_get())
        return {"ai": "claude", "mode": "apikey", "ok": ok, "detail": ("API key saved" if IS_WIN else "API key saved in your Keychain") if ok else "No API key saved yet"}
    st = claude_status()
    if st["loggedIn"] and LOGIN.get("running") and LOGIN.get("ai") == "claude":
        login_stop()  # signed in: the sign-in program has done its job even if it's still waiting in its terminal
    who = st.get("email") or ""
    org = st.get("org") or ""
    if who and who in org:
        org = ""  # a personal account's automatic "you@…'s Organization" only repeats the email
    extra = " · ".join(x for x in (st.get("plan"), org) if x)
    return {"ai": "claude", "mode": "subscription", "ok": st["loggedIn"], "installed": st["installed"],
            "email": st.get("email", ""), "org": st.get("org", ""), "plan": st.get("plan", ""),
            "detail": ("Signed in" + (" as " + who if who else "") + (" · " + extra if extra else "")) if st["loggedIn"]
            else ("Not signed in yet" if st["installed"] else "Install first")}


def check():
    items = [{"id": sid, "name": name, "ok": step_ok(sid)} for sid, name in STEPS]
    c = connection()
    items.append({"id": "connection", "name": "AI connection", "ok": c["ok"], "detail": c["detail"]})
    return items


# ---------------------------------------------------------------- usage (what Claude used, per run)
USAGE_FILE = os.path.join(HOME, "usage.jsonl")


def log_usage(p, job, result):
    u = result.get("usage") or {}
    s = settings()
    ai = job.get("ai") or s.get("ai") or ""
    row = {"at": now(), "project": p["id"], "title": p["title"], "kind": job["kind"], "ai": ai,
           "mode": s["connection"] if ai == "claude" else ("chatgpt" if ai == "codex" else "free"),
           "cost": round(float(result.get("total_cost_usd") or 0), 4), "input": int(u.get("input_tokens") or 0),
           "output": int(u.get("output_tokens") or 0), "cacheRead": int(u.get("cache_read_input_tokens") or 0),
           "cacheWrite": int(u.get("cache_creation_input_tokens") or 0), "turns": int(result.get("num_turns") or 0),
           "minutes": round((result.get("duration_ms") or 0) / 60000.0, 1), "models": sorted((result.get("modelUsage") or {}).keys()),
           "ok": not result.get("is_error") and os.path.exists(os.path.join(work_dir(p["id"]), "out", "film.mp4"))}
    os.makedirs(HOME, exist_ok=True)
    with open(USAGE_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def usage():
    rows = []
    try:
        with open(USAGE_FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    today, month = now()[:10], now()[:7]

    def total(rs):
        return {"runs": len(rs), "cost": round(sum(r["cost"] for r in rs), 2), "minutes": round(sum(r["minutes"] for r in rs), 1),
                "tokens": sum(r["input"] + r["output"] + r["cacheRead"] + r["cacheWrite"] for r in rs),
                "output": sum(r["output"] for r in rs)}
    return {"today": total([r for r in rows if r["at"].startswith(today)]), "month": total([r for r in rows if r["at"].startswith(month)]),
            "all": total(rows), "rows": list(reversed(rows))[:300], "mode": settings()["connection"], "ai": settings().get("ai") or ""}


# ---------------------------------------------------------------- jobs (one at a time)
JOBS = {}
QUEUE = []
QLOCK = threading.Condition()


def slug(s):
    s = re.sub(r"[^A-Za-z0-9 _-]", "", s or "").strip()
    return re.sub(r"\s+", " ", s)[:60] or "Untitled"


def work_dir(pid):
    return os.path.join(ENGINE, "studio", pid)


# The AI only writes files. The studio itself records the voice, checks every frame and renders the film, so any AI
# works (Claude, ChatGPT, free models) and no AI needs to run commands on the computer.
RULES = """RULES
- Work only in this folder: {work} (inside the engine at {engine}, so /core/runtime/... imports work).
- You cannot run commands and don't need to: GRIT Film Studio records the voice, checks every frame and renders the film.
- Only create or edit the files asked for. Don't touch anything outside {work}.
- Easing from /core/runtime/motion.js has: linear, easeIn/easeOut/easeInOut + Sine, Quad, Cubic, Quart, Quint, Expo,
  Circ or Back (e.g. Easing.easeOutCubic, Easing.easeInOutQuad). Use only these names, or write your own function.
"""

NARRATION_PROMPT = """You are writing the narration for a short explainer video.
Topic: {topic}
Creator's notes: {notes}
Write it to {work}/narration.txt as plain spoken English: about {words} words (about {seconds} seconds read aloud).
Open with a strong hook in the first sentence, keep it clear and true, and end with a memorable line.
Unless the creator's notes ask for another feel, write it like a viral Reel: short punchy sentences, no filler,
a reason to keep watching every few seconds.
Plain text only: no headings, no stage directions, no emojis, no quotation marks around it.
Don't invent facts, numbers or quotes; if unsure, keep claims general.
""" + RULES

SCENE_PROMPT = """You are building a finished explainer video scene with the explainer-video engine at {engine}.
{reading}

THE JOB
- Style: {style}. Read {engine}/styles/{style}/STYLE.md and study {engine}/styles/{style}/demo/index.html for its
  LOOK only: how things are built and drawn (3D or flat, geometry, materials, lighting, textures), palette, typography
  and caption treatment. If it builds 3D or layered 2.5D shots, yours are built that way too, never flat boxes and plain
  text on a background. Everything else in the style is just an example, not a rule: its story, sets, props, characters,
  shot order, edit table and timings. Reuse its helper code freely, but the content comes from THIS narration: build
  the people, places, objects and actions it names (MOTION RULE 6), in the style's look.
- Aspect: {aspect} ({orient}). Make every scene native to this aspect.
- Creator's brief (their own words; follow it): {notes}
{audio}
{pace}
- Deterministic: everything is a function of t (no Math.random, no Date.now). Draw headlines and labels with the stage's
  text helpers so the frame check can read them. Keep every word inside the safe area, never overlapping other text.

Write the scene to {work}/index.html (one file, same structure as the demo: it imports from /core/runtime/...).
Finish with a 2-3 line summary of the film.
""" + RULES

POLISH_LIMIT = 15 * 60  # the polishing pass is a bonus: past this, the first draft is used

REVIEW_PROMPT = """Director's pass on {work}/index.html. {sheet}Open it next to {engine}/styles/{style}/demo/index.html
and grade it honestly against this list.
{findings}
Then edit {work}/index.html to fix everything that falls short (improve it in place; never
replace it with a smaller or simpler version):
0. STORY: read the narration sentence by sentence next to your shot list. Every person, place, object, amount and
   action it names must be visible and moving at the moment it is said (three men: three animated figures; an
   airport: the airport; millions: piles of money). If a sentence has no picture of its own, or the film leans on the
   demo's props or on one set, BUILD the missing shots now. This matters more than anything below.
1. LOOK: a frame of yours has the style's look: the same way of drawing things (3D or layered depth, lights,
   materials, textures), palette, typography and caption treatment. The look only: the demo's story, sets, props and
   shot order are not something to copy.
2. CUTS: a new shot, angle or composition every 1.5-2.5 s unless the creator's brief asks otherwise. Count your shots.
3. MOTION: the camera never stops, every spoken word arrives with motion at its word time, entrances take 0.2-0.4 s.
4. FULL FRAME: layered foreground, middle and background in every shot; no empty boxes, blank bars or bare areas.
5. HOOK AND BREAKS: something striking within 1.5 s, and a pattern break every 5-7 s.
Keep the timing, the words and window.READY working. Finish with your shot count and one line per point.
""" + RULES

FIX_PROMPT = """GRIT Film Studio checked every frame of {work}/index.html ({aspect}) and found these problems:
{issues}
Fix all of them in {work}/index.html: move or resize text so nothing is clipped at the frame edges or overlaps other
text, and make sure no frame is blank or frozen. Keep the style, the story and the timing. Only edit index.html.
""" + RULES

RENDER_FIX_PROMPT = """GRIT Film Studio couldn't render {work}/index.html. The error was:
{error}
Fix the cause in {work}/index.html (for example a JavaScript error, a wrong import path, or window.READY never being
set like in the demo). Keep the style, the story and the timing. Only edit index.html.
""" + RULES

CHANGE_PROMPT = """The creator wants these changes to the video in {work}: {note}
Make only those changes. Edit {work}/index.html, and edit {work}/narration.txt only if the spoken words must change.
If you change the words, keep them plain spoken English (no headings or stage directions).
""" + RULES

CHANGE_OWN_AUDIO_PROMPT = """The creator wants these changes to the video in {work}: {note}
Make only those changes, in {work}/index.html. The soundtrack is the creator's own audio and can't change: keep the stage
duration and keep the film timed to it (the timings are in {work}/out/captions.json: spoken lines, beats and accents;
they count from the start of the audio, which plays from 0.25 s into the film, so add 0.25 s to each).
Don't edit narration.txt.
""" + RULES

RETIME_PROMPT = """The narration changed and GRIT Film Studio recorded the new voice: it is {duration:.1f} seconds long.
Update {work}/index.html so the stage duration is {stage:.1f} seconds and the scenes follow these spoken lines (seconds):
{cues}
Keep the style and keep the cuts on the spoken words.
{pace}
Only edit index.html.
""" + RULES


# How a film is cut and how things move. The creator's brief decides; the style is the look, not a set of timing rules.
# Films made before 1.8 keep the calm pace they were made with when the creator asks for changes.
PACING = """- PACING AND MOTION: the creator's brief decides, not the engine or the style.
  - If the brief says how it should be cut or move (for example "a cut every second", "slow and calm", "hold on the logo
    for 5 seconds", "fast zoom-ins", "no text"), do exactly that. It overrides every rule below and every pacing, beat,
    act-count or timing rule in SKILL.md, STYLE.md and the demo.
  - The style sets the LOOK only: palette, materials, typography, textures, how things are drawn. Its timings, number of
    acts and calm demo pacing are examples, not rules. Do the motion below in the style's own visual language (paper
    pieces slide and flip, 3D objects orbit and fly in, a minimal style uses huge bold type and hard shapes).
  - Unless the brief says otherwise, follow these MOTION RULES. They make every style feel like today's best Reels:
    1. HOOK: the first 1.5 seconds open mid-action on the most striking visual of the film. No title card, no slow fade-in.
    2. CUTS: a new shot every 1.5-2.5 seconds, each landing on a spoken word (or on a beat). Every cut changes the picture,
       not only the text: vary wide, close-up, detail, full-screen graphic, split screen. Use hard cuts, whip-pans,
       zoom-throughs and mask wipes (drawCutTransition with a window of about 0.1 s), never slow cross-fades.
    3. FULL FRAME: every shot fills the whole frame, edge to edge. The main subject covers at least half of it. Build
       depth with layers (background texture or scene, midground subject, foreground particles, light or shapes), so no
       part of the frame is ever an empty flat background with one small thing in it.
    4. NEVER STILL: every 1-2 seconds something new happens on screen: an object flies in, something is built or
       assembled, a character moves or acts, a thing transforms, breaks or lights up. The camera always moves too
       (push-in, drift, parallax; computeBeatCamera with punch-ins on the cuts). Nothing sits still for more than half
       a second.
    5. EVERY WORD MOVES: on-screen words appear exactly when they are spoken, using the per-word times (see below), 1 to
       4 words at a time, big. Each word enters with motion (pop with spring(), slide, scale, type-on, mask reveal) in
       0.15-0.3 s. Key words (numbers, names, results, verbs) get extra: accent colour, larger size, a shake or bounce,
       an underline or highlight that draws on.
    6. SHOW WHAT'S SAID (the most important rule): the picture tells the story sentence by sentence. Before any code,
       write a SHOT LIST as a comment at the top of index.html: for every sentence of the narration, its time and
       exactly what the viewer sees. Everything the words name is built and shown at the moment it is said:
       - people: "three men walked in" shows three figures walking in, posed and animated (legs stride, arms swing,
         heads turn, they jump, climb, run, duck), not a static figure or an icon;
       - places: "inside the airport" cuts to the airport interior (floor, gates, signs, crowd), built in the style;
       - things and amounts: "millions of dollars" shows money piling up, stacks, bags, a counter rolling up;
       - actions and events: whatever happens is seen happening (a door bursts open, a truck drives off, a vault spins);
       - anything described: "a strange object in space" shows that object, designed from the words, not a stock
         astronaut or planet. Invent and build what the narration describes, even when the style never drew it.
       The demo's props (its building, car, figure, objects) are only examples of HOW to build in this style. Never
       reuse them unless the narration mentions them, and never let one set or one prop carry the whole film: each
       new place or event in the story is a new set. A long film needs just as many shots: a 100-second film has
       40-60 of them, so never cycle a few layouts; the studio watches the film and sends back one that repeats. Numbers, dates and names get a big kinetic graphic as well. (A
       tech topic: cut between the device, full-screen close-ups of its interface, data graphics, diagrams and big
       kinetic type, never one laptop shot for long.)
    7. PATTERN BREAKS: every 5-7 seconds a bigger moment: a zoom punch, flash, colour flip, scale jump, split screen or
       a shot that breaks the layout.
    8. SPEED: elements enter in 0.2-0.4 s with Easing.easeOutExpo, easeOutQuint, easeOutBack or spring(); no fade longer
       than 0.5 s.
    9. ENDING: finish on a strong, clean final frame (the payoff or key line), held about 1 second.
    10. READABLE: text over a screen, photo or busy picture always gets a solid or dark backing (a pill, a card, a
        shadow band) or a strong outline, so it reads at a glance on a phone. Never light text on a light picture.
    11. NO EMPTY MOMENTS: even between words and during transitions the frame is full; the next shot's picture is
        already there when its first word appears, and no placeholder or blank box is ever left on screen.
  - Whatever the pace, every headline stays on screen long enough to read, and words never overlap or leave the frame."""
LEGACY_PACING = "- Plan 4-8 acts, a new visual idea every 3.5-5 seconds, and a strong first 3 seconds."


def pacing(p):
    return PACING if p.get("pace") == "brief" else LEGACY_PACING


def voice_rate(p):
    return "+10%" if p.get("pace") == "brief" else "+0%"  # a little quicker, like Reels voiceovers


def times(xs, limit):
    """A list of times for a prompt, thinned evenly to at most `limit` numbers."""
    xs = list(xs or [])
    if len(xs) > limit:
        step = len(xs) / float(limit)
        xs = [xs[int(i * step)] for i in range(limit)]
    return ", ".join("%.2f" % (float(x) + AUDIO_START) for x in xs) or "none found"


WORD_TIMES = ("- Per-word times are in %s under \"words\" (text, start, end). They count from the start of the audio, which "
              "plays from 0.25 s into the film, so add 0.25 s once (a word at 0.04 in the file is at 0.29 in the film; the times "
              "in the table above already include it). Read that file and copy the times you need into the scene as a "
              "constant (don't load files while the film plays). Time every on-screen word to them.")


def audio_brief(p, cap, stage_s):
    """The part of the scene prompt that says what the film is timed to."""
    dur = float(cap.get("duration") or p["seconds"])
    stage_s = max(stage_s, dur + AUDIO_START + 0.5)
    if not p.get("audio"):
        return ("- The voice is already recorded: it is %.1f seconds long. Set the stage duration to %.1f seconds.\n"
                "- Time the scenes and on-screen words to the voice. These are the spoken lines with their start and end "
                "times in the film (seconds):\n%s\n%s") % (dur, stage_s, cue_lines(cap), WORD_TIMES % os.path.join(work_dir(p["id"]), "out", "captions.json"))
    beats = cap.get("beats") or []
    rows = ["- The soundtrack is the creator's OWN AUDIO (%s), already final: %.1f seconds. Set the stage duration to %.1f seconds."
            % (p["audio"].get("name") or "their file", dur, stage_s),
            "  Build the film around it. Don't write narration, don't set EXPLAINER_META.narration, and add no sound effects "
            "(EXPLAINER_META.events empty) unless the brief asks for them."]
    if cap.get("speech"):
        rows.append("- The words in it, with start and end times in the film (seconds). Time the scenes and on-screen words to them:\n" + cue_lines(cap))
        rows.append(WORD_TIMES % os.path.join(work_dir(p["id"]), "out", "captions.json"))
    else:
        text = (p.get("script") or p.get("topic") or "").strip()
        rows.append("- The audio is music with no spoken words. The film's on-screen words and story come from the creator: "
                    + (text[:3000] if text else "the brief above (keep words few and big)."))
    if beats:
        rows.append("- Music: about %s BPM. Beat times in the film (seconds): %s" % (cap.get("bpm") or "?", times(beats, 160)))
        rows.append("  Strongest hits (drops, big drums): %s" % times(cap.get("accents"), 40))
        rows.append("  Put cuts, punch-ins and text pops ON these beats (unless the brief says otherwise): pick beats that give "
                    "the brief's rhythm (default: every 2-3 seconds), and the biggest moments on the strongest hits.")
    elif not cap.get("speech"):
        rows.append("- No steady beat was found: cut on the changes you'd expect in it, at the brief's rhythm (default every 2-3 seconds).")
    return "\n".join(rows)


def claude_cmd(prompt, p, resume=None):
    s = settings()
    tools = ",".join(["Read", "Edit", "Write", "Glob", "Grep"])  # files only: the studio runs the engine itself
    cmd = tool("claude") + ["-p", prompt, "--output-format", "stream-json", "--verbose", "--include-partial-messages",
           "--permission-mode", "acceptEdits", "--allowedTools", tools]
    env = tool_env()
    if s["connection"] == "apikey":
        k = key_get()
        if not k:
            raise RuntimeError("API key mode is on, but no key is saved. Add it in Settings.")
        env["ANTHROPIC_API_KEY"] = k
        cmd.append("--bare")
    if s.get("model"):
        cmd += ["--model", s["model"]]
    if resume:
        cmd += ["--resume", resume]
    return cmd, env


READING_QUICK = """Read {engine}/skills/explainer-video/SKILL.md, Step 3 only (how to author the scene). Skip everything else in it and
its references: the style is chosen, the rules below replace the playbook, and GRIT Film Studio does the voice, mixing,
QA and render itself. Work fast: read only what you need, then write the whole scene in one go."""
READING_DIRECTOR = """Read {engine}/skills/explainer-video/SKILL.md (Step 3 is how to author the scene), then
{engine}/skills/explainer-video/references/director-playbook.md and retention-hooks.md. Skip the style catalog (the
style is chosen) and the voice, mixing, QA and render steps (GRIT Film Studio does those itself).

THIS IS DIRECTOR MODE: the creator chose the best film over speed. Take the time to make every shot excellent:
- STORY ARC: a hook in the first second, rising stakes, a clear turn, a payoff and a strong final frame. Each beat of
  the narration is a scene with its own set, light and camera.
- CHARACTERS: build people as articulated rigs (head, torso, upper and lower arms, legs with knees), keep each one
  recognisable all film long (same colours and build), and animate them with real cycles: walking, running, reaching,
  jumping, turning their heads, reacting. Secondary motion too (a coat swings, a bag bounces).
- SETS AND LIGHT: every location is its own built set with depth (foreground, midground, background). Light tells the
  mood: warm day, cold night, red alarm, a spotlight on the key object. Add texture and small details (signs, props,
  dust, sparks, reflections).
- CAMERA: vary lenses and sizes (wide establishing, medium, close-up, extreme detail), and move with intent (dolly in,
  orbit, crane up, tracking alongside a moving subject). Use match cuts and whip-pans to link shots.
- SOUND CUES: list sound effects in the stage's events like the demo does ({t, sfx}) on every cut, impact, reveal and
  number: whoosh, pop, stamp, chime, riser, sub_drop, click, data_tick, marker, shutter.
- TYPE: kinetic captions on every word, plus a big title card or number slam at each key beat.
- CHECK YOURSELF: before you finish, go through your shot list against the narration once more and build anything
  still missing."""


def director_mode(p):
    """Director mode: the best film, taking up to about an hour. Quick mode (the default): a strong film in 15-20 minutes."""
    return (p or {}).get("quality") == "director"


def other_cmd(ai, prompt, resume=None, model=None, effort=None):
    s = settings()
    env = ai_env()
    if ai == "codex":
        codex = tool("codex")
        opts = ["--json", "--skip-git-repo-check", "-c", 'sandbox_mode="workspace-write"', "-c",
                'model_reasoning_effort="%s"' % (effort or s.get("codexEffort") or "medium")]
        if s.get("codexModel"):
            opts += ["-m", s["codexModel"]]
        cmd = codex + ["exec", "resume"] + opts + [resume, prompt] if resume else codex + ["exec"] + opts + [prompt]
        return cmd, env
    oc_config()
    cmd = tool("opencode") + ["run", "--format", "json", "--dir", ENGINE, "-m", model or s.get("ocModel") or "opencode/big-pickle"]
    if resume:
        cmd += ["--session", resume]
    return cmd + [prompt], env


def cmd_label(cmdline):
    return ("Checking every frame for problems" if "readcheck" in cmdline else
            "Rendering the film" if "build-film" in cmdline else
            "Recording the voice" if "tts_align" in cmdline else
            "Looking at frames" if "ffmpeg" in cmdline and "frames" in cmdline else cmdline[:90])


class Acc(object):
    """What a run reported, in one shape for every AI (the Claude result's shape)."""
    def __init__(self):
        self.session, self.cost, self.turns, self.error, self.text, self.result = None, 0.0, 0, "", "", None
        self.tok = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        self.start = time.time()
        self.writing, self.written, self.said = None, 0, 0.0

    def final(self):
        return {"session_id": self.session, "total_cost_usd": round(self.cost, 4), "usage": self.tok, "num_turns": self.turns,
                "duration_ms": int((time.time() - self.start) * 1000), "is_error": bool(self.error), "result": self.error or self.text}


WRITE_NOTE_EVERY = 60  # seconds between "Still writing" lines


def writing_progress(ev, acc):
    """Claude's live output (--include-partial-messages): while it writes a file, which can take many minutes for a
    long film, a line every minute with how much it has written so far."""
    e = ev.get("event") or {}
    if e.get("type") == "content_block_start":
        b = e.get("content_block") or {}
        acc.writing = b.get("name") if b.get("type") == "tool_use" else None
        acc.written, acc.said = 0, time.time()
    elif e.get("type") == "content_block_delta" and acc.writing in ("Write", "Edit"):
        acc.written += len((e.get("delta") or {}).get("partial_json") or "")
        if time.time() - acc.said >= WRITE_NOTE_EVERY:
            acc.said = time.time()
            return [("tool", "Still writing the scenes: %d KB so far" % (acc.written // 1024))]
    return []


def parse_event(ai, ev, acc):
    """Feed lines from one JSON event; also fills acc (session, usage, errors)."""
    if ai == "claude":
        if ev.get("type") == "stream_event":
            return writing_progress(ev, acc)
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            acc.session = ev.get("session_id")
        if ev.get("type") == "result":
            u = ev.get("usage") or {}
            acc.cost += float(ev.get("total_cost_usd") or 0)
            acc.turns += int(ev.get("num_turns") or 0)
            for k in acc.tok:
                acc.tok[k] += int(u.get(k) or 0)
            acc.session = ev.get("session_id") or acc.session
            acc.text = (ev.get("result") or "").strip() or acc.text
            if ev.get("is_error"):
                acc.error = acc.text or "The AI stopped with an error."
        return [("say" if k == "done" else k, t) for k, t in (friendly(ev) or [])]  # a turn's summary isn't the end of the job
    lines = []
    t = ev.get("type", "")
    if ai == "codex":
        item = ev.get("item") or {}
        it = item.get("type")
        if t == "thread.started":
            acc.session = ev.get("thread_id") or acc.session
        elif t == "item.started" and it == "command_execution":
            lines.append(("tool", cmd_label(item.get("command") or "")))
        elif t == "item.completed" and it == "agent_message" and (item.get("text") or "").strip():
            acc.text = item["text"].strip()
            lines.append(("say", acc.text[:400]))
        elif t == "item.completed" and it == "file_change":
            for ch in item.get("changes") or []:
                lines.append(("tool", "Writing " + os.path.basename(ch.get("path", ""))))
        elif t == "turn.completed":
            u = ev.get("usage") or {}
            acc.turns += 1
            acc.tok["input_tokens"] += int(u.get("input_tokens") or 0) - int(u.get("cached_input_tokens") or 0)
            acc.tok["cache_read_input_tokens"] += int(u.get("cached_input_tokens") or 0)
            acc.tok["output_tokens"] += int(u.get("output_tokens") or 0)
        elif t in ("turn.failed", "error"):
            msg = ((ev.get("error") or {}).get("message") if isinstance(ev.get("error"), dict) else None) or ev.get("message") or "ChatGPT stopped with an error."
            if t == "error" and msg.strip().upper().startswith("WARNING"):
                lines.append(("tool", msg[:200]))  # Codex reports warnings as error events; they aren't fatal
            else:
                acc.error = msg
                lines.append(("error", msg[:400]))
        return lines
    # opencode
    acc.session = ev.get("sessionID") or acc.session
    part = ev.get("part") or {}
    if t == "text" and (part.get("text") or "").strip():
        acc.text = part["text"].strip()
        lines.append(("say", acc.text[:400]))
    elif t == "tool_use":
        tool, inp = part.get("tool", ""), (part.get("state") or {}).get("input") or {}
        if tool == "bash":
            lines.append(("tool", cmd_label(inp.get("command") or "")))
        elif tool in ("edit", "write"):
            lines.append(("tool", ("Writing " if tool == "write" else "Editing ") + os.path.basename(inp.get("filePath") or inp.get("path") or "")))
        elif tool == "read":
            lines.append(("tool", "Reading " + os.path.basename(inp.get("filePath") or "")))
        else:
            lines.append(("tool", tool))
    elif t == "step_finish":
        tk = part.get("tokens") or {}
        cache = tk.get("cache") or {}
        acc.turns += 1
        acc.cost += float(part.get("cost") or 0)
        acc.tok["input_tokens"] += int(tk.get("input") or 0)
        acc.tok["output_tokens"] += int(tk.get("output") or 0) + int(tk.get("reasoning") or 0)
        acc.tok["cache_read_input_tokens"] += int(cache.get("read") or 0)
        acc.tok["cache_creation_input_tokens"] += int(cache.get("write") or 0)
    elif t == "error":
        e = ev.get("error") or {}
        acc.error = ((e.get("data") or {}).get("message") if isinstance(e, dict) else None) or (e.get("name") if isinstance(e, dict) else str(e)) or "The model stopped with an error."
        lines.append(("error", acc.error[:400]))
    return lines


def friendly(ev):
    """One short line for the progress feed from a stream-json event, or None."""
    t = ev.get("type")
    if t == "assistant":
        lines = []
        for c in (ev.get("message") or {}).get("content", []):
            if c.get("type") == "text" and c.get("text", "").strip():
                lines.append(("say", c["text"].strip()[:400]))
            elif c.get("type") == "tool_use":
                name, inp = c.get("name"), c.get("input") or {}
                if name == "Read":
                    lines.append(("tool", "Reading " + os.path.basename(inp.get("file_path", ""))))
                elif name in ("Write", "Edit"):
                    lines.append(("tool", ("Writing " if name == "Write" else "Editing ") + os.path.basename(inp.get("file_path", ""))))
                elif name == "Bash":
                    lines.append(("tool", cmd_label(inp.get("command", ""))))
                elif name in ("Glob", "Grep"):
                    lines.append(("tool", "Searching the engine"))
                else:
                    lines.append(("tool", name))
        return lines
    if t == "result":
        return [("done", (ev.get("result") or "")[:600])]
    return None


# Steps a run goes through, for the status section (each run lists only its own steps).
STEP_LABELS = {"queued": "Waiting to start", "start": "Starting the AI", "audio": "Listening to your audio", "narration": "Writing the narration",
               "voice": "Recording the voice", "scenes": "Designing the scenes", "change": "Making your changes",
               "check": "Checking every frame", "render": "Rendering the film"}


def stage(job, key, text=None):
    """Move the run to a step: shown in the status section and in the log."""
    job["stage"] = key
    job.setdefault("marks", []).append((key, time.time()))  # for the time each step took (step_times)
    job.setdefault("hit", [])
    if key not in job["hit"]:
        job["hit"].append(key)
    job["log"].append(("tool", text or STEP_LABELS[key]))


# An AI that sends nothing at all for this long (not a word, not a byte of a file) is stuck: it is stopped and asked
# again once. Claude streams as it writes, so a long scene being written is not silence; ChatGPT (Codex) and OpenCode
# only report a file once it's written, so they get twice as long.
AI_STALL = 15 * 60


SAVE_SCENE_PROMPT = """You haven't saved the scene yet: {work}/index.html doesn't exist. Save it now with your file-writing
tool, as ONE complete HTML file at exactly that path (the same structure as the style's demo, importing from /core/runtime/...).
If the whole film is too long to write in one go, first write a complete shorter version (fewer shots, shared helper
functions, loops instead of repeated code) so the file exists and works, then add the remaining shots with edits.
""" + RULES


def find_stray_scene(work, since):
    """A scene the AI saved in the wrong place during this turn (a relative path, the engine folder, another name)."""
    found = []
    for root, dirs, files in os.walk(ENGINE):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "styles", "core", "docs", "skills")]
        rel = os.path.relpath(root, ENGINE)
        if rel.count(os.sep) > 2:
            dirs[:] = []
        for n in files:
            if n.endswith(".html"):
                fp = os.path.join(root, n)
                try:
                    if os.path.getmtime(fp) >= since - 1 and os.path.getsize(fp) > 2000:
                        found.append(fp)
                except OSError:
                    pass
    # prefer files in this video's folder, then index.html anywhere, then the newest
    found.sort(key=lambda fp: (not fp.startswith(work + os.sep), os.path.basename(fp) != "index.html", -os.path.getmtime(fp)))
    return found[0] if found else None


def scene_file_missing(job, p, work, acc, since, aname, scene_prompt=None):
    """The AI ended its turn without saving {work}/index.html (common with free models). Rescue it, or ask once more."""
    target = os.path.join(work, "index.html")
    stray = find_stray_scene(work, since)
    if stray:
        shutil.move(stray, target)
        job["log"].append(("tool", "The scene was saved in the wrong place; moved it into this video's folder"))
        return ""
    job["log"].append(("tool", "%s didn't save the scene, so it was asked again" % aname))
    t = time.time()
    err = ai_turn(job, p, SAVE_SCENE_PROMPT.format(work=work, engine=ENGINE), acc, resume=bool(p.get("session")))
    if err:
        return err
    if os.path.exists(target):
        return ""
    stray = find_stray_scene(work, t)
    if stray:
        shutil.move(stray, target)
        return ""
    while scene_prompt:
        old = job.get("ocModel") or settings().get("ocModel")
        m = next_free_model(job)
        if not m:
            break
        job["log"].append(("tool", "The free model %s didn't save the scene, so %s makes it" % (model_name(old), model_name(m))))
        t = time.time()
        err = ai_turn(job, p, scene_prompt, acc, resume=False)
        if os.path.exists(target):
            return ""
        stray = find_stray_scene(work, t)
        if stray:
            shutil.move(stray, target)
            return ""
        if err:
            return err
    return ("%s didn't write the scene file, even when asked again. Free models sometimes can't write a whole film: "
            "try again, pick another model in Settings › AI, or use Claude." % aname)


OC_ROTATE_MAX = 4  # free models that worked but broke (no file, went quiet) before giving up; turned-away ones are free
OC_FIRST_EVENT = 180  # OpenCode says something within seconds when a model works; silence this long means it's stuck
OC_LOG = os.path.join(AI_HOME, "opencode", "data", "opencode", "log", "opencode.log")
OC_STREAM_ERR = re.compile(r'level=ERROR .*message="stream error".*?modelID=(\S+).*?error\.error="([^"]*)')


def oc_friendly(model, err):
    """OpenCode's gateway error for a free model, in plain words."""
    low = err.lower()
    if "free usage limit" in low or "usage limit" in low:
        return "%s has reached its free limit for now" % model_name(model)
    if "unavailable" in low or "overloaded" in low:
        return "%s is unavailable right now" % model_name(model)
    if "rate limit" in low or "429" in low or "too many requests" in low:
        return "%s is busy (rate limit)" % model_name(model)
    return "%s: %s" % (model_name(model), err.replace("AI_APICallError: ", "")[:160])


def oc_log_errors(offset, model, session=None):
    """New stream errors for this model in OpenCode's log since offset. OpenCode prints nothing when a free model is
    limited or unavailable (it keeps retrying), so its log is the only place that says so. Returns (new offset, error)."""
    try:
        with open(OC_LOG, "rb") as f:
            f.seek(0, 2)
            end = f.tell()
            if end < offset:  # the log was rotated
                offset = 0
            f.seek(offset)
            data = f.read(end - offset).decode("utf-8", "replace")
    except OSError:
        return offset, ""
    cut = data.rfind("\n") + 1  # only whole lines
    for line in data[:cut].splitlines():
        m = OC_STREAM_ERR.search(line)
        if not m or m.group(1) != model_name(model):
            continue
        if session and "session.id=" in line and ("session.id=" + session) not in line:
            continue
        return offset + len(data[:cut].encode("utf-8")), oc_friendly(model, m.group(2))
    return offset + len(data[:cut].encode("utf-8")), ""


def model_name(m):
    return (m or "").split("/")[-1]


def quick_fail(err):
    """A free model the gateway turned away (limit, unavailable, no answer): costs seconds, so it doesn't use up a turn."""
    return any(w in (err or "") for w in ("free limit for now", "unavailable right now", "busy (rate limit)"))


def next_free_model(job, quick=False):
    """OpenCode (free): the next free model to hand the work to when one breaks (errors, a rate limit, goes silent or
    doesn't save its file). OpenCode's own free models first, then free-key models (Gemini, OpenRouter)."""
    if job.get("ai") != "opencode":
        return None
    tried = job.setdefault("oc_tried", [job.get("ocModel") or settings().get("ocModel") or "opencode/big-pickle"])
    if not quick:
        job["oc_slow"] = job.get("oc_slow", 0) + 1
    if job.get("oc_slow", 0) >= OC_ROTATE_MAX:
        return None
    try:
        free = [m["id"] for m in oc_models() if m.get("free")]
    except Exception:  # noqa: BLE001
        free = []
    free.sort(key=lambda m: 0 if m.startswith("google/") else 1 if m.startswith("opencode/") else 2)  # Gemini (your key) first
    for m in free:
        if m not in tried:
            tried.append(m)
            job["ocModel"] = m
            return m
    return None


def ai_turn(job, p, prompt, acc, resume=True, retry=True, rotate=True):
    """One AI turn. With the free models, a model that breaks hands the same work to the next free model."""
    err = one_ai_turn(job, p, prompt, acc, resume, retry)
    while rotate and err and err != "Stopped." and not job.get("cancelled"):
        old = job.get("ocModel") or settings().get("ocModel")
        m = next_free_model(job, quick_fail(err))
        if not m:
            break
        job["log"].append(("tool", "The free model %s had a problem (%s), so %s takes over" % (model_name(old), err[:140], model_name(m))))
        err = one_ai_turn(job, p, prompt, acc, resume=False, retry=True)
    if err and job.get("ai") == "opencode" and "free limit" in err:
        return ("OpenCode's free models have reached their limit for now (%s). Try again later, add a free Google AI Studio "
                "key in Settings › AI, or use Claude or ChatGPT." % err)
    return err


def one_ai_turn(job, p, prompt, acc, resume=True, retry=True):
    """One AI turn (writes files only). Streams its progress into the feed. Returns an error text, or ''."""
    ai = job["ai"]
    aname = next((a["name"] for a in AIS if a["id"] == ai), ai)
    sess = p.get("session") if resume else None
    try:
        cmd, env = claude_cmd(prompt, p, sess) if ai == "claude" else other_cmd(ai, prompt, sess, job.get("ocModel"), "high" if director_mode(p) else None)
    except RuntimeError as e:
        return str(e)
    try:
        proc = subprocess.Popen(cmd, cwd=ENGINE, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, bufsize=1, start_new_session=True)
    except OSError as e:
        return "Couldn't start %s: %s" % (aname, e)
    job["proc"] = proc
    acc.error = ""
    started = job["beat"] = time.time()
    stalled, broke, heard = [], [], []
    limit = AI_STALL if ai == "claude" else 2 * AI_STALL
    model = (job.get("ocModel") or settings().get("ocModel") or "opencode/big-pickle") if ai == "opencode" else ""
    try:
        log_at = os.path.getsize(OC_LOG) if model else 0
    except OSError:
        log_at = 0

    def watch():  # stop the AI if it goes completely quiet, or (free models) the moment its model fails
        nonlocal log_at
        while proc.poll() is None:
            if time.time() - job.get("beat", 0) > limit:
                stalled.append(True)
                kill_tree(proc)
                return
            if job.get("turn_deadline") and time.time() > job["turn_deadline"]:
                broke.append("%s took too long" % aname)
                kill_tree(proc)
                return
            if model:
                log_at, bad = oc_log_errors(log_at, model, acc.session or None)
                if not bad and not heard and time.time() - started > OC_FIRST_EVENT:
                    bad = "%s didn't answer for %d minutes" % (model_name(model), OC_FIRST_EVENT // 60)
                if bad:
                    broke.append(bad)
                    kill_tree(proc)
                    return
            time.sleep(2 if model else 5)
    threading.Thread(target=watch, daemon=True).start()
    for line in proc.stdout:
        job["beat"] = time.time()  # any output is activity, even a part of a file being written
        heard.append(True)
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        for item in parse_event(ai, ev, acc):
            job["log"].append(item)
            del job["log"][:-300]
        if acc.session and acc.session != p.get("session"):
            p["session"] = acc.session
            save_project(p)
    proc.wait()
    err = "\n".join(l for l in (proc.stderr.read() or "").splitlines()
                    if l.strip() and not l.startswith("Reading additional input from stdin")).strip()[-600:]
    if job.get("cancelled"):
        return "Stopped."
    if broke:
        return broke[0]
    if stalled:
        if retry:
            job["log"].append(("tool", "The AI sent nothing for %d minutes, so it was restarted" % (limit // 60)))
            return one_ai_turn(job, p, prompt, acc, resume=resume, retry=False)
        return "%s stopped responding twice. Try again, or pick another model in Settings." % aname
    if "Not logged in" in err and ai == "codex":
        return "ChatGPT isn't signed in. Open Settings › AI and sign in with ChatGPT."
    if acc.error:
        return oc_friendly(model, acc.error) if model else acc.error  # the free gateway's errors in plain words
    if proc.returncode not in (0, None) and not acc.turns and not acc.text:
        return err or "%s stopped without an answer." % aname
    return ""


def run_tool(job, args, timeout=3600):
    """Run one of the studio's own steps (voice, check, render). Returns (ok, parsed JSON or {}, error text)."""
    env = tool_env()
    env["ENGINE_ROOT"] = ENGINE
    try:
        proc = subprocess.Popen(args, cwd=ENGINE, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, start_new_session=True)
    except OSError as e:
        return False, {}, str(e)
    job["proc"] = proc
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        return False, {}, "It took too long and was stopped."
    data = {}
    for line in reversed((out or "").strip().splitlines()):
        try:
            data = json.loads(line)
            break
        except ValueError:
            continue
    ok = proc.returncode == 0
    return ok, data, (data.get("error") or err or "").strip()[-1500:]


KOKORO_DIR = os.path.join(TOOLS, "kokoro")
KOKORO_FILES = {name: "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/" + name
                for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin")}
KOKORO_LOCK = threading.Lock()


def kokoro_ready():
    return all(os.path.exists(os.path.join(KOKORO_DIR, n)) for n in KOKORO_FILES) and \
        run_ok([py_wrapper(), "-c", "import kokoro_onnx"], timeout=120)[0]


def install_kokoro(job):
    """The studio voice (Kokoro-82M, Apache-2.0, through ONNX Runtime): about 350 MB, once. Returns "" or why not."""
    with KOKORO_LOCK:
        if kokoro_ready():
            return ""
        if not run_ok([py_wrapper(), "-c", "import sys; sys.exit(sys.version_info < (3, 10))"], timeout=60)[0]:
            return "it needs Python 3.10 or later"
        job["log"].append(("tool", "Installing the studio voice (first time only, about 350 MB)"))
        r = subprocess.run([PY_EXE, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--target", PYLIB, "kokoro-onnx"],
                           capture_output=True, text=True, timeout=1800)
        if r.returncode != 0:
            return "its packages didn't install: " + (r.stderr or r.stdout or "")[-200:]
        try:
            for name, url in KOKORO_FILES.items():
                dest = os.path.join(KOKORO_DIR, name)
                if not os.path.exists(dest):
                    download(url, dest + ".part")
                    os.replace(dest + ".part", dest)
        except Exception as e:
            return "the voice model didn't download (%s)" % str(e)[-200:]
        return "" if kokoro_ready() else "it didn't start after installing"


def record_voice(job, p, work):
    stage(job, "voice")
    if p["voice"].startswith("kokoro:"):
        why = install_kokoro(job)
        if why:
            job["log"].append(("tool", "The studio voice couldn't be installed (%s), so an online voice is used" % why))
    cmd = [py_wrapper(), os.path.join(APP_DIR, "sound", "voice.py"), "--script-file",
           os.path.join(work, "narration.txt"), "--voice", p["voice"], "--rate", voice_rate(p), "--models", KOKORO_DIR,
           "--out-wav", os.path.join(work, "out", "voice.wav"),
           "--out-json", os.path.join(work, "out", "captions.json"), "--out-srt", os.path.join(work, "out", "captions.srt")]
    ok, data, err = run_tool(job, cmd)
    if not ok and not p["voice"].startswith("kokoro:") and not kokoro_ready():
        # the online voice couldn't be reached (no internet, a firewall): the studio voice is the backup, so install it and try again
        why = install_kokoro(job)
        if not why:
            job["log"].append(("tool", "The online voice couldn't be reached, so the studio voice is used"))
            ok, data, err = run_tool(job, cmd)
    if not ok:
        return None, "Couldn't record the voice: " + err
    chosen = "kokoro" if p["voice"].startswith("kokoro:") else "edge-tts"
    if data.get("engine") == "system":
        job["log"].append(("tool", "The chosen voice couldn't be used (no internet?), so the computer's own voice was used"))
    elif data.get("engine") and data.get("engine") != chosen:
        job["log"].append(("tool", "The chosen voice couldn't be used, so a similar %s voice was used" % ("online" if data["engine"] == "edge-tts" else "studio")))
    cap = load_json(os.path.join(work, "out", "captions.json"), {})
    p["voice_hash"] = text_hash(os.path.join(work, "narration.txt"))
    return cap, ""


def own_audio(job, p, work):
    """The creator's own audio: convert it, find the beats and transcribe any words (instead of recording a voice)."""
    stage(job, "audio")
    src = os.path.join(work, "out", p["audio"]["file"])
    if not os.path.exists(src):
        return None, "Your audio file is missing. Make the video again with the file."
    if not run_ok([py_wrapper(), "-c", "import faster_whisper"], timeout=120)[0]:
        job["log"].append(("tool", "Installing speech recognition to read the words in your audio (first time only)"))
        r = subprocess.run([PY_EXE, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--target", PYLIB, "faster-whisper"],
                           capture_output=True, text=True, timeout=1800)
        if r.returncode != 0:
            job["log"].append(("tool", "Speech recognition couldn't be installed, so the film follows the beats and your text"))
    ok, data, err = run_tool(job, [py_wrapper(), os.path.join(APP_DIR, "audio_in.py"), src, os.path.join(work, "out"),
                                   "--hint", (p.get("script") or "")[:800], "--models", os.path.join(TOOLS, "whisper")])
    if not ok:
        return None, "Couldn't use your audio: " + err
    if data.get("note"):
        job["log"].append(("tool", data["note"]))
    cap = load_json(os.path.join(work, "out", "captions.json"), {})
    job["log"].append(("tool", "Your audio: %.0f seconds, %s%s" % (
        cap.get("duration") or 0, "words found" if cap.get("speech") else "music (no words)",
        ", about %s BPM" % cap["bpm"] if cap.get("bpm") else "")))
    words = " ".join(c.get("text", "") for c in cap.get("cues") or []).strip()
    with open(os.path.join(work, "narration.txt"), "w", encoding="utf-8") as fh:
        fh.write((words or (p.get("script") or "").strip()) + "\n")
    p["voice_hash"] = text_hash(os.path.join(work, "narration.txt"))
    return cap, ""


# The engine's mixer starts the voice (or the creator's audio) this far into the film, so every time from the audio
# is moved by it before the AI sees it: cuts and captions then land on what is heard.
AUDIO_START = 0.25


def cue_lines(cap):
    cues = cap.get("cues") or []
    rows = ["  %.2f-%.2f  %s" % (float(c.get("start", 0)) + AUDIO_START, float(c.get("end", 0)) + AUDIO_START, (c.get("text") or "").strip())
            for c in cues[:80]]
    return "\n".join(rows) or "  (no timings: spread the scenes evenly)"


def text_hash(path):
    import hashlib
    try:
        with open(path, "rb") as f:
            return hashlib.sha1(f.read().strip()).hexdigest()
    except OSError:
        return ""


def improve_scene(job, p, work, acc, prompt, label, what, limit=None):
    """An optional AI pass over a scene that already works. If it fails, takes too long, guts the file or breaks the
    scene, the scene as it was is put back, so the film still gets made."""
    job["log"].append(("tool", label))
    scene_f = os.path.join(work, "index.html")
    keep = open(scene_f, encoding="utf-8").read()
    job["turn_deadline"] = time.time() + (limit or POLISH_LIMIT)
    try:
        rev = ai_turn(job, p, prompt, acc, retry=False, rotate=False)
    finally:
        job.pop("turn_deadline", None)
    if job.get("cancelled"):
        return False
    if rev or not os.path.exists(scene_f) or os.path.getsize(scene_f) < len(keep.encode("utf-8")) * 0.6 \
            or not scene_opens(job, p, scene_f):
        with open(scene_f, "w", encoding="utf-8") as fh:
            fh.write(keep)
        job["log"].append(("tool", "%s didn't work out, so the version before it is used" % what))
        return False
    return True


def uses_three(path):
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return False
    return 'from "three"' in text or "from 'three'" in text or "three.module" in text


def film_variety(job, p, html, sheet=None):
    """Look at the film one frame a second (like a viewer skimming it) and say what's wrong, in words the AI can act
    on; with sheet, also save those frames as one contact-sheet picture there. Returns (problems, stats)."""
    out = os.path.join(os.path.dirname(html), "out", "_frames")
    shutil.rmtree(out, ignore_errors=True)
    node = which("node") or "node"
    ok, data, err = run_tool(job, [node, os.path.join(APP_DIR, "engine_run.mjs"), "frames", html, p["aspect"], out, "1"], timeout=900)
    times = data.get("times") or []
    if sheet and ok and times:
        cols = 10 if p["aspect"] == "9:16" else 6
        tw = 1080 // cols
        th = tw * 16 // 9 if p["aspect"] == "9:16" else (tw if p["aspect"] == "1:1" else tw * 9 // 16)
        subprocess.run([which("ffmpeg") or "ffmpeg", "-v", "error", "-y", "-i", os.path.join(out, "f%04d.jpg"), "-vf",
                        "scale=%d:%d,tile=%dx%d:padding=4:color=white" % (tw, th, cols, (len(times) + cols - 1) // cols),
                        "-frames:v", "1", "-q:v", "4", sheet], capture_output=True, timeout=300)
    if not ok or len(times) < 8:
        shutil.rmtree(out, ignore_errors=True)
        return [], {}
    w, h = 18, 32
    try:
        raw = subprocess.run([which("ffmpeg") or "ffmpeg", "-v", "error", "-i", os.path.join(out, "f%04d.jpg"), "-vf",
                              "scale=%d:%d,format=gray" % (w, h), "-f", "rawvideo", "-"], capture_output=True, timeout=300).stdout
    except (OSError, subprocess.SubprocessError):
        raw = b""
    shutil.rmtree(out, ignore_errors=True)
    n = w * h
    frames = [raw[i * n:(i + 1) * n] for i in range(len(raw) // n)]
    if len(frames) < 8:
        return [], {}
    times = times[:len(frames)]

    def diff(a, b):
        return sum(abs(x - y) for x, y in zip(a, b)) / float(n)
    groups, same_as = [], []  # each frame: which earlier "picture" it looks like
    for f in frames:
        hit = next((i for i, g in enumerate(groups) if diff(f, g) < VARIETY_SAME), None)
        if hit is None:
            groups.append(f)
            hit = len(groups) - 1
        same_as.append(hit)
    steps = sorted(diff(frames[i], frames[i + 1]) for i in range(len(frames) - 1))
    ratio, change = len(groups) / float(len(frames)), steps[len(steps) // 2]
    stats = {"pictures": len(groups), "samples": len(frames), "ratio": round(ratio, 2), "change": round(change, 1)}
    problems = []
    if ratio < VARIETY_MIN_RATIO:
        repeats, seen = [], {}
        for t, g in zip(times, same_as):
            if g in seen and t - seen[g] > 4:
                repeats.append("%.0fs looks like %.0fs" % (t, seen[g]))
            seen.setdefault(g, t)
        problems.append("Only %d different pictures in %d seconds: the same few layouts repeat (%s). Every sentence needs "
                        "its own new shot, built for what it says." % (len(groups), round(times[-1]), "; ".join(repeats[:12])))
    if change < VARIETY_MIN_CHANGE:
        problems.append("From one second to the next the picture barely changes (it looks static). Something new must "
                        "arrive, be built, move or transform every 1-2 seconds, with real cuts to new shots.")
    return problems, stats


VARIETY_SAME = 12        # two frames this close (mean grey difference, 0-255) are the same picture
VARIETY_MIN_RATIO = 0.45  # good films: 0.75-1.0 different pictures per sampled second; a few looping layouts: ~0.2
VARIETY_MIN_CHANGE = 18   # good films change 35-55 between seconds; a static one ~10

DIRECTOR_LIMIT = 10 * 60  # the one pass after the first draft; past this, the draft is used
FIX_LIMIT = 6 * 60  # a quick text fix after it


def director_pass(job, p, work, acc, second=False):
    """After the first draft, the studio checks the film itself (every frame's text, 3D or flat, how often the picture
    changes, a contact sheet of the whole film) and hands ALL of it to the AI in one director's pass. One pass, not
    several in a row, keeps a video at 15-20 minutes."""
    html = os.path.join(work, "index.html")
    job["log"].append(("tool", "Watching the film and checking every frame"))
    node = which("node") or "node"
    ok, data, cerr = run_tool(job, [node, os.path.join(APP_DIR, "engine_run.mjs"), "check", html, p["aspect"]], timeout=900)
    if job.get("cancelled"):
        return
    findings, look = [], ""
    opened = bool(data.get("passed") or data.get("issues")) and not data.get("error")
    if not opened:
        findings.append("The scene doesn't load or never sets window.READY (%s). Fix this first."
                        % (data.get("error") or cerr or "no details")[:500])
    else:
        demo = os.path.join(ENGINE, "styles", p["style"], "demo", "index.html")
        if uses_three(demo) and not uses_three(html):
            findings.append("The style is built in 3D (three.js: geometry, lights, materials, a moving camera) but this "
                            "film is drawn flat in 2D. Rebuild the shots in 3D the way the style's demo does.")
        sheet = os.path.join(work, "out", "look.jpg")
        problems, stats = film_variety(job, p, html, sheet)
        findings += problems
        if stats:
            job["log"].append(("tool", "Watched the film: %d different pictures in %d seconds" % (stats["pictures"], stats["samples"])))
        if os.path.exists(sheet):
            look = ("FIRST LOOK AT YOUR FILM: open the image %s. It shows one frame per second, left to right, top to "
                    "bottom (from 0.5 s, then 1.5 s, 2.5 s...). Judge it with your eyes, like a viewer: does every sentence "
                    "get its own picture of what it says, does the picture keep changing, is anything flat, empty, "
                    "repeated, cropped or hard to read? " % sheet)
        issues = data.get("issues") or []
        if issues:
            findings.append("The frame check found text problems: " + "; ".join(str(i)[:200] for i in issues[:12]) +
                            ". Move or resize text so nothing is clipped at the edges or overlaps other text.")
    found = ("THE STUDIO'S OWN CHECKS FOUND (fix all of these):\n" + "\n".join("- " + f for f in findings)) if findings \
        else "The studio's own checks found nothing wrong; make it better still."
    if job.get("cancelled"):
        return
    improve_scene(job, p, work, acc, REVIEW_PROMPT.format(work=work, engine=ENGINE, style=p["style"], sheet=look, findings=found),
                  ("Second director's pass: " if second else "Director's pass: ") + ("fixing everything the studio found" if findings else "polishing the film"),
                  "The director's pass", limit=DIRECTOR_LIMIT * (2 if director_mode(p) else 1))


def scene_opens(job, p, html):
    """Does the scene still load and become ready? (A quick look with the frame check after the polishing pass.)"""
    node = which("node") or "node"
    ok, data, err = run_tool(job, [node, os.path.join(APP_DIR, "engine_run.mjs"), "check", html, p["aspect"]], timeout=900)
    return bool(data.get("passed") or data.get("issues")) and not data.get("error")  # it went through the frames


def check_and_render(job, p, work, acc):
    """Frame check (up to 3 fix rounds), then render (one fix round on a render error). Returns an error text, or ''."""
    html = os.path.join(work, "index.html")
    runner = os.path.join(APP_DIR, "engine_run.mjs")
    node = which("node") or "node"
    last_good = None  # the scene as it was when it last loaded and went through the frames
    rounds = 4 if director_mode(p) else 2  # the director's pass already fixed what the check found
    for rnd in range(rounds):
        stage(job, "check", "Checking every frame for problems")
        ok, data, err = run_tool(job, [node, runner, "check", html, p["aspect"]], timeout=900)
        if job.get("cancelled"):
            return "Stopped."
        if data.get("passed"):
            job["log"].append(("tool", "Every frame passed the check"))
            break
        opened = bool(data.get("issues")) and not data.get("error")
        if not opened and last_good is not None:
            # the AI's fix broke a scene that worked: put the working one back and render that
            with open(html, "w", encoding="utf-8") as fh:
                fh.write(last_good)
            job["log"].append(("tool", "The fix broke the scene, so the version before it is used"))
            break
        if opened:
            last_good = open(html, encoding="utf-8").read()
        issues = data.get("issues") or ([err] if err else ["The check couldn't open the scene."])
        if rnd == rounds - 1:
            job["log"].append(("tool", "Some frames still have small problems; rendering anyway"))
            break
        job["log"].append(("tool", "Found %d problem%s; asking the AI to fix %s" % (len(issues), "" if len(issues) == 1 else "s", "it" if len(issues) == 1 else "them")))
        job.setdefault("marks", []).append(("fix", time.time()))  # timed apart from the check itself
        job["turn_deadline"] = time.time() + FIX_LIMIT * (2 if director_mode(p) else 1)
        try:
            e = ai_turn(job, p, FIX_PROMPT.format(work=work, engine=ENGINE, aspect=p["aspect"],
                                                  issues="\n".join("- " + str(i)[:300] for i in issues[:20])), acc)
        finally:
            job.pop("turn_deadline", None)
        if job.get("cancelled"):
            return "Stopped."
        if e and last_good is not None:  # the fix didn't finish: render the scene as it was
            with open(html, "w", encoding="utf-8") as fh:
                fh.write(last_good)
            job["log"].append(("tool", "The fix didn't finish, so the scene as it was is rendered"))
            break
        if e:
            return e
    out_mp4, poster, voice = (os.path.join(work, "out", n) for n in ("film.mp4", "poster.webp", "voice.wav"))
    for attempt in range(2):
        stage(job, "render", "Rendering the film (this is the longest step)")
        ok, data, err = run_tool(job, [node, runner, "film", html, p["aspect"], out_mp4, poster, voice if os.path.exists(voice) else "-", p["voice"]] + (["none"] if p.get("audio") else []))
        if job.get("cancelled"):
            return "Stopped."
        if ok and os.path.exists(out_mp4):
            return ""
        if attempt == 0:
            job["log"].append(("tool", "The render hit a problem; asking the AI to fix it"))
            e = ai_turn(job, p, RENDER_FIX_PROMPT.format(work=work, engine=ENGINE, error=(err or "unknown error")[:1200]), acc)
            if e:
                return e
    return "The film couldn't be rendered: " + (err or "unknown error")[:500]


def run_job(job):
    patch_engine()
    p = get_project(job["project"])
    work = work_dir(p["id"])
    os.makedirs(os.path.join(work, "out"), exist_ok=True)
    ai = p.get("ai") or settings().get("ai") or ""
    job["ai"] = ai
    aname = next((a["name"] for a in AIS if a["id"] == ai), ai)
    film = os.path.join(work, "out", "film.mp4")
    if job["kind"] == "change" and os.path.exists(film):  # keep the previous version
        n = len(p.get("versions", [])) + 1
        shutil.copy2(film, os.path.join(work, "out", "film-v%d.mp4" % n))
        p.setdefault("versions", []).append({"n": n, "note": p.get("last_note", "first version"), "at": p.get("updated")})
        job["kept"] = n
    p["status"], p["updated"] = "working", now()
    if job["kind"] == "change":
        p["last_note"] = job["note"]
    save_project(p)
    acc = Acc()
    kind = job["kind"]
    if kind == "change" and not os.path.exists(os.path.join(work, "index.html")):
        # continuing a video that stopped before its scenes were written: pick up from there
        kind = "make"
        if os.path.exists(os.path.join(work, "narration.txt")) and not (p.get("script") or "").strip():
            p["script"] = open(os.path.join(work, "narration.txt"), encoding="utf-8").read()
        if job.get("note"):
            p["notes"] = ((p.get("notes") or "") + " " + job["note"]).strip()
    orient = "vertical 1080x1920" if p["aspect"] == "9:16" else "horizontal 1920x1080"
    notes = p.get("notes") or "none"
    if kind == "make" and p.get("audio"):
        job["plan"] = ["audio", "scenes", "check", "render"]
    elif kind == "make":
        job["plan"] = ([] if (p.get("script") or "").strip() else ["narration"]) + ["voice", "scenes", "check", "render"]
    elif p.get("audio"):
        job["plan"] = ["change", "check", "render"]  # their own audio stays as it is
    else:
        job["plan"] = ["change", "voice", "check", "render"]  # the voice is re-recorded only if the words changed
    job["plan"] = ["start"] + job["plan"]
    stage(job, "start", "Starting %s…" % aname)
    err = ""
    try:
        narr = os.path.join(work, "narration.txt")
        if kind == "make":
            # 1. the words
            if p.get("audio"):
                pass  # the creator's own audio has the words (or is music)
            elif (p.get("script") or "").strip():
                with open(narr, "w", encoding="utf-8") as f:
                    f.write(p["script"].strip() + "\n")
            else:
                stage(job, "narration")
                err = ai_turn(job, p, NARRATION_PROMPT.format(topic=p.get("topic", ""), notes=notes, words=int(p["seconds"] * 2.7),
                                                              seconds=p["seconds"], work=work, engine=ENGINE), acc, resume=False)
                while not err and not os.path.exists(narr):
                    old = job.get("ocModel") or settings().get("ocModel")
                    m = next_free_model(job)
                    if not m:
                        err = "%s didn't write the narration." % aname
                        break
                    job["log"].append(("tool", "The free model %s didn't save the narration, so %s writes it" % (model_name(old), model_name(m))))
                    err = ai_turn(job, p, NARRATION_PROMPT.format(topic=p.get("topic", ""), notes=notes, words=int(p["seconds"] * 2.7),
                                                                  seconds=p["seconds"], work=work, engine=ENGINE), acc, resume=False)
            # 2. the voice (the studio records it, so timing is real), or the creator's own audio
            cap = None
            if not err:
                cap, err = own_audio(job, p, work) if p.get("audio") else record_voice(job, p, work)
            # 3. the scenes
            if not err:
                stage(job, "scenes")
                dur = float(cap.get("duration") or p["seconds"])
                t_scene = time.time()
                sp = SCENE_PROMPT.format(engine=ENGINE, style=p["style"], aspect=p["aspect"], orient=orient,
                                         reading=(READING_DIRECTOR if director_mode(p) else READING_QUICK).format(engine=ENGINE),
                                         audio=audio_brief(p, cap, dur + 1.0), notes=notes, work=work, pace=pacing(p))
                err = ai_turn(job, p, sp, acc, resume=bool(p.get("session")))
                if not err and not os.path.exists(os.path.join(work, "index.html")):
                    err = scene_file_missing(job, p, work, acc, t_scene, aname, sp)
                if not err and not job.get("cancelled"):
                    director_pass(job, p, work, acc)
                if not err and director_mode(p) and not job.get("cancelled"):
                    director_pass(job, p, work, acc, second=True)  # director mode: look again and refine once more
        else:
            before = text_hash(narr)
            stage(job, "change", "Making your changes: " + job["note"][:160])
            err = ai_turn(job, p, (CHANGE_OWN_AUDIO_PROMPT if p.get("audio") else CHANGE_PROMPT).format(work=work, engine=ENGINE, note=job["note"]), acc)
            if not err and not p.get("audio") and text_hash(narr) != (p.get("voice_hash") or before):
                job["log"].append(("tool", "The words changed, so the voice is recorded again"))
                cap, err = record_voice(job, p, work)
                if not err:
                    dur = float(cap.get("duration") or p["seconds"])
                    err = ai_turn(job, p, RETIME_PROMPT.format(work=work, engine=ENGINE, duration=dur, stage=dur + 1.0, cues=cue_lines(cap), pace=pacing(p)), acc)
        # 4. check every frame, fix, render
        if not err:
            err = check_and_render(job, p, work, acc)
    except Exception as e:  # noqa: BLE001
        err = "Something went wrong: %s" % e
    if job.get("cancelled"):
        finish(job, p, False, "Stopped.")
        return
    result = acc.final()
    result["is_error"] = bool(err)
    log_usage(p, job, result)
    if result.get("total_cost_usd"):
        p["cost"] = round(float(p.get("cost") or 0) + float(result["total_cost_usd"]), 2)
    ok = not err and os.path.exists(film)
    if not ok and job.get("kept"):  # the change didn't work: the previous film stays the current one
        p["versions"] = [v for v in p.get("versions", []) if v["n"] != job["kept"]]
        kept = os.path.join(work, "out", "film-v%d.mp4" % job["kept"])
        if os.path.exists(kept):
            shutil.copy2(kept, film)
            os.remove(kept)
    if ok:
        dest = os.path.join(settings()["library"], "%s %s" % (p["created"][:10], slug(p["title"])))
        os.makedirs(dest, exist_ok=True)
        name = slug(p["title"]) + (" v%d" % (len(p.get("versions", [])) + 1) if p.get("versions") else "") + ".mp4"
        shutil.copy2(film, os.path.join(dest, name))
        if os.path.exists(narr):
            shutil.copy2(narr, os.path.join(dest, "narration.txt"))
        p["folder"], p["file"] = dest, name
        p["summary"] = (acc.text or "")[:600]
    finish(job, p, ok, "" if ok else (err or "The video couldn't be finished. See the progress log.")[:600])


def step_times(job):
    """How long each step took, e.g. {"scenes": 540, "check": 310, "render": 250} (seconds; repeated steps added up)."""
    marks, out = job.get("marks") or [], {}
    for (k, t), nxt in zip(marks, marks[1:] + [(None, time.time())]):
        out[k] = out.get(k, 0) + int(nxt[1] - t)
    return out


def finish(job, p, ok, error):
    times = step_times(job)
    if times:  # in the feed and saved with the video, so slow steps can be found
        p.setdefault("timings", []).append({"kind": job.get("kind"), "ai": job.get("ai"), "seconds": p.get("seconds"), "steps": times})
        del p["timings"][:-10]
        job["log"].append(("tool", "Time per step: " + ", ".join("%s %d:%02d" % ("fixing frame problems" if k == "fix" else STEP_LABELS.get(k, k).lower(), v // 60, v % 60)
                                                              for k, v in times.items())))
    p["status"] = "ready" if ok else ("stopped" if job.get("cancelled") else "failed")
    p["error"] = error
    p["updated"] = now()
    save_project(p)
    job["status"] = p["status"]
    job["log"].append(("done" if ok else "error", "Your video is ready." if ok else error))


def worker():
    while True:
        with QLOCK:
            while not QUEUE:
                QLOCK.wait()
            job = QUEUE.pop(0)
        job["status"] = "working"
        try:
            run_job(job)
        except Exception as e:  # noqa: BLE001
            job["status"] = "failed"
            job["log"].append(("error", "Something went wrong: %s" % e))
            p = get_project(job["project"])
            if p:
                p["status"], p["error"] = "failed", str(e)
                save_project(p)


def job_status(j):
    """What the status section shows: the steps, where the run is, and when anything last happened."""
    now_t = time.time()
    if j.get("_n") != len(j["log"]):  # a new log line is activity
        j["_n"], j["_t"] = len(j["log"]), now_t
    last = max(j.get("_t") or j["started"], j.get("beat") or 0)  # the AI's live output counts too
    try:  # so is the AI or the render writing files in the video's folder (an AI can think quietly for minutes)
        work = work_dir(j["project"])
        for base, dirs, files in os.walk(work):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for f in files:
                last = max(last, os.path.getmtime(os.path.join(base, f)))
    except OSError:
        pass
    cur, plan, hit = j.get("stage") or "queued", j.get("plan") or [], j.get("hit") or []
    steps = []
    for k in plan:
        if j["status"] == "ready":
            st = "done" if k in hit else "skipped"
        elif k == cur:
            st = "now" if j["status"] in ("working", "queued") else "failed"
        elif k in hit:
            st = "done"
        elif cur in plan and plan.index(k) < plan.index(cur):
            st = "skipped"
        else:
            st = "todo"
        steps.append({"key": k, "label": STEP_LABELS.get(k, k), "state": st})
    return {"status": j["status"], "kind": j["kind"], "note": j.get("note", ""), "stage": cur,
            "stageLabel": STEP_LABELS.get(cur, cur), "steps": steps, "seconds": int(now_t - j["started"]),
            "idle": max(0, int(now_t - last)), "position": QUEUE.index(j) + 1 if j in QUEUE else 0}


def enqueue(project_id, kind, note=""):
    job = {"id": uuid.uuid4().hex[:10], "project": project_id, "kind": kind, "note": note, "status": "queued",
           "log": [], "started": time.time()}
    JOBS[job["id"]] = job
    with QLOCK:
        QUEUE.append(job)
        QLOCK.notify()
    return job


def cancel(job):
    job["cancelled"] = True
    kill_tree(job.get("proc"), gentle=True)
    with QLOCK:
        if job in QUEUE:
            QUEUE.remove(job)
            job["status"] = "stopped"


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- HTTP
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
         ".json": "application/json", ".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml",
         ".mp4": "video/mp4", ".wav": "audio/wav", ".mp3": "audio/mpeg", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def file(self, path):
        real = os.path.realpath(path)
        if not os.path.isfile(real):
            return self.send(404, {"error": "not found"})
        size = os.path.getsize(real)
        ctype = TYPES.get(os.path.splitext(real)[1].lower(), "application/octet-stream")
        rng = self.headers.get("Range")
        with open(real, "rb") as f:
            if rng and real.endswith(".mp4"):
                m = re.match(r"bytes=(\d+)-(\d*)", rng)
                start = int(m.group(1)) if m else 0
                end = int(m.group(2)) if m and m.group(2) else size - 1
                f.seek(start)
                data = f.read(end - start + 1)
                self.send_response(206)
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            else:
                data = f.read()
                self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    def local_only(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        origin = self.headers.get("Origin") or ""
        if host not in ("127.0.0.1", "localhost") or (origin and not re.match(r"^http://(127\.0\.0\.1|localhost):%d$" % PORT, origin)):
            self.send(403, {"error": "local only"})
            return False
        return True

    def upload_audio(self):
        """The creator's own audio (or a video to take the audio from), sent as the raw request body."""
        n = int(self.headers.get("Content-Length") or 0)
        name = os.path.basename(parse_qs(urlparse(self.path).query).get("name", ["audio"])[0])[:120]
        ext = os.path.splitext(name)[1].lower()
        if ext not in AUDIO_TYPES:
            return self.send(400, {"error": "Use an audio file (MP3, WAV, M4A, AAC, FLAC, OGG) or a video (MP4, MOV)."})
        if not 0 < n <= 500_000_000:
            return self.send(400, {"error": "The file is empty or bigger than 500 MB."})
        os.makedirs(UPLOADS, exist_ok=True)
        for old in os.listdir(UPLOADS):  # uploads that never became a video
            if time.time() - os.path.getmtime(os.path.join(UPLOADS, old)) > 86400:
                os.remove(os.path.join(UPLOADS, old))
        token = uuid.uuid4().hex[:12] + ext
        dest = os.path.join(UPLOADS, token)
        with open(dest, "wb") as fh:
            left = n
            while left > 0:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                fh.write(chunk)
                left -= len(chunk)
        dur = 0.0
        probe = which("ffprobe")
        if probe:
            r = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", dest],
                               capture_output=True, text=True, timeout=60)
            try:
                dur = float(r.stdout.strip())
            except ValueError:
                os.remove(dest)
                return self.send(400, {"error": "This file has no audio the studio can read."})
        if dur > 600:
            os.remove(dest)
            return self.send(400, {"error": "Use audio up to 10 minutes long."})
        return self.send(200, {"file": token, "name": name, "duration": round(dur, 1)})

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2_000_000:
            return {}
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def do_GET(self):
        if not self.local_only():
            return
        if not self.path.startswith(("/api/ping", "/api/busy")):  # "are you there?" checks don't keep it alive
            SEEN["at"] = time.time()
        u = urlparse(self.path)
        path = unquote(u.path)
        if path in ("/", "/studio", "/studio/"):
            return self.file(os.path.join(UI_DIR, "index.html"))
        if path.startswith("/studio/"):
            return self.file(os.path.join(UI_DIR, os.path.normpath(path[len("/studio/"):]).lstrip("./")))
        if path == "/api/state":
            s = settings()
            return self.send(200, {"settings": {k: s[k] for k in DEFAULTS}, "voices": VOICES, "groups": GROUPS,
                                   "engine": os.path.exists(os.path.join(ENGINE, "styles")), "hasKey": bool(key_get()) if s["connection"] == "apikey" else False})
        if path == "/api/styles":
            free = unlocked()
            return self.send(200, [dict(x, locked=not free and x["id"] not in FREE_STYLES) for x in styles()])
        if path == "/api/unlock":
            return self.send(200, unlock_state())
        if path == "/api/check":
            return self.send(200, {"items": check(), "setup": {"running": SETUP["running"], "done": SETUP["done"], "error": SETUP["error"],
                                   "steps": [{"id": k, "name": n, "state": SETUP["steps"].get(k) or ("done" if step_ok(k) else "todo")} for k, n in STEPS]}})
        if path == "/api/ping":
            return self.send(200, {"app": "grit-film-studio", "version": APP_VERSION, "store": FROM_STORE})
        if path == "/api/busy":
            return self.send(200, {"busy": bool(busy()),
                                   "making": any(j["status"] in ("queued", "working") for j in JOBS.values())})
        if path == "/api/connect":
            running = LOGIN["running"]  # read first: if it finishes meanwhile, the page checks once more
            c = connection()
            c.update(loginRunning=running and LOGIN["running"] or (running and not c.get("ok")),
                     loginUrl=LOGIN["url"], loginError=LOGIN["error"])
            return self.send(200, c)
        if path == "/api/update":
            if parse_qs(u.query).get("force"):
                check_updates(force=True)
            return self.send(200, update_state())
        if path == "/api/usage":
            return self.send(200, usage())
        if path == "/api/ais":
            cur = settings().get("ai") or ""
            out = []
            for a in AIS:
                inst = bool(which(AI_PKG[a["id"]][1]))
                out.append(dict(a, selected=a["id"] == cur, installed=inst, installing=AI_SETUP.get(a["id"]) == "installing",
                                problem=(AI_SETUP.get(a["id"]) or "")[8:] if (AI_SETUP.get(a["id"]) or "").startswith("failed") else ""))
            return self.send(200, out)
        if path == "/api/ai/models":
            return self.send(200, {"models": oc_models(), "current": settings().get("ocModel")})
        if path == "/api/app":
            return self.send(200, {"mac": IS_MAC, "version": APP_VERSION})
        if path == "/api/projects":
            out = []
            for p in projects():
                live = next((j for j in JOBS.values() if j["project"] == p["id"] and j["status"] in ("queued", "working")), None)
                out.append(dict(p, job=live["id"] if live else None, jobKind=live["kind"] if live else "",
                                kept=(live or {}).get("kept") or 0))
            return self.send(200, out)
        m = re.match(r"^/api/jobs/(\w+)$", path)
        if m:
            j = JOBS.get(m.group(1))
            if not j:
                return self.send(404, {"error": "no such job"})
            since = int(parse_qs(u.query).get("since", ["0"])[0])
            return self.send(200, dict(job_status(j), log=j["log"][since:], next=len(j["log"])))
        m = re.match(r"^/api/projects/(\w+)/film$", path)
        if m:
            p = get_project(m.group(1))
            v = parse_qs(u.query).get("v", [""])[0]
            f = os.path.join(work_dir(m.group(1)), "out", "film-v%s.mp4" % v if v else "film.mp4")
            return self.file(f) if p else self.send(404, {"error": "not found"})
        m = re.match(r"^/api/projects/(\w+)/poster$", path)
        if m:
            return self.file(os.path.join(work_dir(m.group(1)), "out", "poster.webp"))
        # the engine's own files (styles, runtime, cards, demos) so live previews work
        for prefix in ("/core/", "/styles/", "/node_modules/", "/docs/"):
            if path.startswith(prefix):
                target = os.path.realpath(os.path.join(ENGINE, path.lstrip("/")))
                if target.startswith(os.path.realpath(ENGINE) + os.sep):
                    return self.file(target)
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        if not self.local_only():
            return
        SEEN["at"] = time.time()
        if self.path.startswith(("/api/key", "/api/freekey", "/api/connect", "/api/ai/")):
            bust()
        path = urlparse(self.path).path
        if path == "/api/audio":
            return self.upload_audio()
        b = self.body()
        if path == "/api/settings":
            s = load_json(SETTINGS_FILE, {})
            for k in DEFAULTS:
                if k in b:
                    s[k] = b[k]
            if b.get("library"):
                s["library"] = os.path.expanduser(b["library"])
            save_json(SETTINGS_FILE, s)
            return self.send(200, {"ok": True})
        if path == "/api/ai/select":
            ai = b.get("ai")
            if ai not in {a["id"] for a in AIS}:
                return self.send(400, {"error": "Unknown AI."})
            s = load_json(SETTINGS_FILE, {})
            s["ai"] = ai
            save_json(SETTINGS_FILE, s)
            if ai in AI_PKG and not which(AI_PKG[ai][1]) and AI_SETUP.get(ai) != "installing":
                if not step_ok("node") or not npm_cmd():
                    return self.send(400, {"error": "Press Install first (it sets up Node.js, which this needs)."})
                threading.Thread(target=install_ai, args=(ai,), daemon=True).start()
            return self.send(200, {"ok": True})
        if path == "/api/ai/model":
            s = load_json(SETTINGS_FILE, {})
            for k in ("ocModel", "codexModel"):
                if k in b:
                    s[k] = (b.get(k) or "").strip()[:120]
            save_json(SETTINGS_FILE, s)
            return self.send(200, {"ok": True})
        if path == "/api/freekey":  # free provider keys for OpenCode: Google AI Studio (Gemini) or OpenRouter
            acct = b.get("account")
            if acct not in ("gemini", "openrouter"):
                return self.send(400, {"error": "Unknown key type."})
            if b.get("delete"):
                key_delete(acct)
                return self.send(200, {"ok": True})
            k = (b.get("key") or "").strip()
            if acct == "gemini" and not k.startswith("AIza"):
                return self.send(400, {"error": "Google AI Studio keys start with AIza."})
            if acct == "openrouter" and not k.startswith("sk-or-"):
                return self.send(400, {"error": "OpenRouter keys start with sk-or-."})
            if acct == "gemini" and gemini_key_check(k) == "invalid":
                return self.send(400, {"error": "Google says this key doesn't work. Copy it again from Google AI Studio (it starts with AIza)."})
            try:
                key_set(k, acct)
            except Exception as e:  # noqa: BLE001
                return self.send(500, {"error": str(e)})
            CACHE.pop("oc-models", None)  # list the models the new key opens up
            out = {"ok": True}
            if acct == "gemini" and b.get("use"):  # one click: from now on the free videos use Gemini
                s = load_json(SETTINGS_FILE, {})
                m = best_gemini([x["id"] for x in oc_models() if x.get("provider") == "google"])
                s["ai"] = "opencode"
                if m:
                    s["ocModel"] = m
                save_json(SETTINGS_FILE, s)
                bust()
                out["model"] = m
            return self.send(200, out)
        if path == "/api/key":
            if b.get("delete"):
                key_delete()
                return self.send(200, {"ok": True})
            k = (b.get("key") or "").strip()
            if not k.startswith("sk-ant-"):
                return self.send(400, {"error": "That doesn't look like an Anthropic API key (they start with sk-ant-)."})
            good, msg = key_check(k)
            if not good:
                return self.send(400, {"error": msg})
            try:
                key_set(k)
            except Exception as e:  # noqa: BLE001
                return self.send(500, {"error": str(e)})
            s = load_json(SETTINGS_FILE, {})
            s["connection"] = "apikey"
            save_json(SETTINGS_FILE, s)
            return self.send(200, {"ok": True, "message": msg})
        if path == "/api/connect/login":
            ai = "codex" if b.get("ai") == "codex" else "claude"
            try:
                login_start(ai)
            except Exception as e:  # noqa: BLE001
                return self.send(400, {"error": str(e)})
            if ai == "claude":
                s = load_json(SETTINGS_FILE, {})
                s["connection"] = "subscription"
                save_json(SETTINGS_FILE, s)
            return self.send(200, {"ok": True})
        if path == "/api/connect/code":
            try:
                login_code(b.get("code") or "")
            except Exception as e:  # noqa: BLE001
                return self.send(400, {"error": str(e)})
            return self.send(200, {"ok": True})
        if path == "/api/connect/logout":
            if settings().get("ai") == "codex":
                if which("codex"):
                    run_ok(tool("codex") + ["logout"])
            elif settings().get("ai") == "claude" and which("claude"):
                run_ok(tool("claude") + ["auth", "logout"])
            CACHE.pop("claude-auth", None)
            CACHE.pop("codex-auth", None)
            return self.send(200, {"ok": True})
        if path == "/api/open":  # links open in the normal browser; only these sites
            url = b.get("url") or ""
            host = urlparse(url).hostname or ""
            allowed = ("grittech.io", "claude.ai", "anthropic.com", "claude.com", "openai.com", "chatgpt.com",
                       "aistudio.google.com", "openrouter.ai", "opencode.ai", "github.com")
            if not url.startswith("https://") or not any(host == h or host.endswith("." + h) for h in allowed):
                return self.send(400, {"error": "That link isn't allowed."})
            open_link(url)
            return self.send(200, {"ok": True})
        if path == "/api/update/install":
            try:
                install_update()
            except Exception as e:  # noqa: BLE001
                return self.send(400, {"error": str(e)})
            return self.send(200, update_state())
        if path == "/api/app/beat":
            return self.send(200, {"ok": True})
        if path == "/api/app/quit":
            if any(j["status"] in ("queued", "working") for j in JOBS.values()) and not b.get("force"):
                return self.send(409, {"error": "busy"})
            self.send(200, {"ok": True})
            threading.Timer(0.3, lambda: os._exit(0)).start()
            return
        if path == "/api/setup":
            if not SETUP["running"]:
                threading.Thread(target=setup_all, daemon=True).start()
            return self.send(200, {"ok": True})
        if path == "/api/unlock/buy":
            try:
                buy()
            except Exception as e:  # noqa: BLE001
                return self.send(400, {"error": str(e)})
            return self.send(200, unlock_state())
        if path == "/api/make":
            style = b.get("style", "")
            if style not in {x["id"] for x in styles()}:
                return self.send(400, {"error": "Pick a style first."})
            if locked(style):
                return self.send(402, {"error": "This style comes with the full set. Unlock all styles for %s once to use it." % UNLOCK_PRICE, "code": "locked"})
            script, topic = (b.get("script") or "").strip(), (b.get("topic") or "").strip()
            audio = b.get("audio") or {}
            up = os.path.join(UPLOADS, audio.get("file") or "")
            if audio and not (re.match(r"^[0-9a-f]{12}\.[a-z0-9]{2,5}$", audio.get("file") or "") and os.path.exists(up)):
                return self.send(400, {"error": "Your audio file is gone. Choose it again."})
            if not script and not topic and not audio:
                return self.send(400, {"error": "Add a script, a topic or your own audio."})
            if not connection()["ok"]:
                return self.send(400, {"error": "Pick and connect an AI first (Settings › AI)."})
            s = settings()
            p = {"id": uuid.uuid4().hex[:10], "style": style,
                 "title": slug(b.get("title") or topic or script[:40] or os.path.splitext(audio.get("name") or "")[0] or "My video"),
                 "aspect": b.get("aspect") if b.get("aspect") in ("9:16", "16:9") else s["aspect"],
                 "voice": b.get("voice") if b.get("voice") in dict(VOICES) else s["voice"],
                 "seconds": max(15, min(600, int(b.get("seconds") or s["seconds"]))), "script": script[:20000], "topic": topic[:2000],
                 "pace": "brief", "quality": "director" if b.get("quality") == "director" else "quick",
                 "notes": (b.get("notes") or "")[:4000], "created": now(), "updated": now(), "status": "queued", "versions": [],
                 "ai": s.get("ai")}
            if audio:
                p["audio"] = {"file": "own-audio" + os.path.splitext(up)[1], "name": (audio.get("name") or "")[:120]}
                os.makedirs(os.path.join(work_dir(p["id"]), "out"), exist_ok=True)
                shutil.move(up, os.path.join(work_dir(p["id"]), "out", p["audio"]["file"]))
            save_project(p)
            job = enqueue(p["id"], "make")
            return self.send(200, {"project": p["id"], "job": job["id"]})
        m = re.match(r"^/api/projects/(\w+)/(change|cancel|open|delete)$", path)
        if m:
            pid, action = m.groups()
            p = get_project(pid)
            if not p:
                return self.send(404, {"error": "not found"})
            if action == "change":
                note = (b.get("note") or "").strip()
                if not note:
                    return self.send(400, {"error": "Say what to change."})
                if not p.get("session"):
                    return self.send(400, {"error": "This video has no AI session to continue."})
                job = enqueue(pid, "change", note[:3000])
                return self.send(200, {"job": job["id"]})
            if action == "cancel":
                for j in JOBS.values():
                    if j["project"] == pid and j["status"] in ("queued", "working"):
                        cancel(j)
                return self.send(200, {"ok": True})
            if action == "open":
                if p.get("folder") and (IS_MAC or IS_WIN):
                    open_link(p["folder"])
                return self.send(200, {"ok": True})
            if action == "delete":  # removes it from the list; the files stay in the library folder
                if not b.get("confirm"):
                    return self.send(400, {"error": "confirm"})
                with LOCK:
                    save_json(projects_file(), [x for x in projects() if x["id"] != pid])
                return self.send(200, {"ok": True})
        return self.send(404, {"error": "not found"})


# Older versions could start the studio at login (a LaunchAgent). That kept a studio running after the app was
# deleted, so it's gone: the studio runs only while the app is open (or finishing a video). Any old one is removed.
OLD_LOGIN_ITEM = os.path.expanduser("~/Library/LaunchAgents/io.grittech.filmstudio.plist")


def open_link(target):
    """A web page in the normal browser, or a folder in Finder / File Explorer."""
    if IS_MAC:
        subprocess.Popen(["open", target])
    elif IS_WIN:
        os.startfile(target)  # noqa: S606
    else:
        webbrowser.open(target)


def remove_old_login_item():
    if IS_MAC and os.path.exists(OLD_LOGIN_ITEM):
        subprocess.run(["launchctl", "unload", OLD_LOGIN_ITEM], capture_output=True)
        try:
            os.remove(OLD_LOGIN_ITEM)
        except OSError:
            pass


# ---------------------------------------------------------------- lifetime: the studio never outlives the app
# The app says it's open every 15 s (and the page while it's shown). With no word for 90 s and nothing in progress
# (a video, an install, a sign-in), the studio stops by itself. So quitting, a crash or deleting the app never
# leaves a studio running in the background.
SEEN = {"at": time.time()}
IDLE_LIMIT = int(os.environ.get("FILM_STUDIO_IDLE", "240" if IS_WIN else "90"))


def busy():
    return (any(j["status"] in ("queued", "working") for j in JOBS.values()) or SETUP["running"]
            or any(v == "installing" for v in AI_SETUP.values()) or LOGIN.get("running")
            or UPD_INSTALL["state"] in ("downloading", "installing", "restarting")
            or PAY["state"] == "waiting")  # paying in the browser: the window may be quiet for a while


def watchdog():
    while True:
        time.sleep(10)
        if time.time() - SEEN["at"] > IDLE_LIMIT and not busy():
            os._exit(0)


def ping():
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/ping" % PORT, timeout=1.5) as r:
            d = json.loads(r.read() or b"{}")
            return d if d.get("app") == "grit-film-studio" else None
    except Exception:  # noqa: BLE001
        return None


def server_up():
    return ping() is not None


def stop_old():
    """An older version still running (from before an update): ask it to quit, so the new one starts."""
    import urllib.request
    try:
        req = urllib.request.Request("http://127.0.0.1:%d/api/app/quit" % PORT, data=b'{"force": true}',
                                     headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:%d" % PORT})
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:  # noqa: BLE001
        pass
    for _ in range(40):
        time.sleep(0.25)
        if not server_up():
            return
    # It didn't quit (an old studio whose files are gone, or stuck): stop the studio process holding the port.
    if IS_WIN:
        return
    try:
        pids = subprocess.run(["lsof", "-ti", "tcp:%d" % PORT, "-sTCP:LISTEN"], capture_output=True, text=True).stdout.split()
        for pid in pids:
            cmd = subprocess.run(["ps", "-o", "command=", "-p", pid], capture_output=True, text=True).stdout
            if ("app.py" in cmd and ".grit-film-studio" in cmd) or "GRIT Film Studio" in cmd:
                os.kill(int(pid), 9)
    except Exception:  # noqa: BLE001
        pass
    for _ in range(20):
        time.sleep(0.25)
        if not server_up():
            return


def edge_path():
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        p = os.path.join(base or "", "Microsoft", "Edge", "Application", "msedge.exe")
        if base and os.path.exists(p):
            return p
    return None


def open_window(url):
    """An app-style window (no tabs or address bar) when a Chrome-family browser is here; else the default browser.
    Windows: Microsoft Edge (part of Windows) in app mode, with its own profile so it opens as a separate window."""
    if IS_WIN:
        br = edge_path() or chrome_path()
        if br:
            subprocess.Popen([br, "--app=" + url, "--user-data-dir=" + os.path.join(HOME, "window"), "--no-first-run",
                              "--no-default-browser-check", "--window-size=1400,900"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=0)  # shown normally
        else:
            webbrowser.open(url)
        return
    ch = chrome_path()
    if ch and IS_MAC:
        subprocess.Popen([ch, "--app=" + url, "--user-data-dir=" + os.path.join(HOME, "window"), "--no-first-run",
                          "--no-default-browser-check", "--window-size=1400,900"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    else:
        webbrowser.open(url)


def app_copy():
    """Run the studio from its own folder (~/.grit-film-studio/app/<version>), not from inside the .app: a running
    studio then never keeps the app's files busy, so the app can be replaced or updated at any time (macOS error -47)."""
    root = os.path.join(HOME, "app")
    if os.path.realpath(APP_DIR).startswith(os.path.realpath(root) + os.sep):
        return APP_DIR
    dst = os.path.join(root, APP_VERSION)
    if not os.path.exists(os.path.join(dst, "app.py")):
        tmp = dst + ".part"
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(APP_DIR, tmp, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.rmtree(dst, ignore_errors=True)
        os.replace(tmp, dst)
    for old in os.listdir(root):  # earlier versions' copies (code only; videos and settings live elsewhere)
        if old != APP_VERSION and not old.endswith(".part"):
            shutil.rmtree(os.path.join(root, old), ignore_errors=True)
    return dst


def launch(window=True):
    """Start the studio in the background if it isn't running (replacing an older version), then open its window.
    The native Mac app calls this with window=False and shows the studio itself."""
    url = "http://127.0.0.1:%d/" % PORT
    remove_old_login_item()
    running = ping()
    if running and running.get("version") != APP_VERSION:
        stop_old()
    if not server_up():
        os.makedirs(HOME, exist_ok=True)
        log = open(os.path.join(HOME, "server.log"), "a")
        src = app_copy()
        env = dict(os.environ)
        if IS_WIN:
            env.setdefault("FILM_STUDIO_BUNDLE", os.path.dirname(APP_DIR))  # {app}\studio\app.py -> {app}
        if FROM_STORE:
            env["FILM_STUDIO_CHANNEL"] = "store"
        subprocess.Popen([sys.executable, os.path.join(src, "app.py"), "--no-browser"], stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                         start_new_session=True, cwd=src, env=env)
        for _ in range(60):
            time.sleep(0.25)
            if server_up():
                break
    if window:
        open_window(url)


def main():
    if "--launch" in sys.argv:
        return launch()
    if "--start" in sys.argv:
        return launch(window=False)
    if "--stop" in sys.argv:  # the Windows installer and uninstaller: stop a running studio first
        return stop_old()
    os.makedirs(HOME, exist_ok=True)
    os.makedirs(settings()["library"], exist_ok=True)
    for p in projects():  # a restart stops any job that was running
        if p.get("status") in ("queued", "working"):
            p["status"], p["error"] = "stopped", "The app was closed while this was being made."
            save_project(p)
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=keep_checking, daemon=True).start()
    threading.Thread(target=keep_unlock, daemon=True).start()
    if "--no-browser" in sys.argv:  # started by the app: stop when the app is gone
        threading.Thread(target=watchdog, daemon=True).start()
    if IS_WIN:
        ThreadingHTTPServer.allow_reuse_address = False  # on Windows that flag would let a second studio share the port
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    url = "http://127.0.0.1:%d/" % PORT
    print("GRIT Film Studio is running at", url, flush=True)
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
