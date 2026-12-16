#!/usr/bin/env python3
"""GRIT Film Studio: script in, styled film out.

A small local app for Zahran's Mac. Pick one of the explainer-video engine's styles, give a script (or a topic),
and Claude Code writes the film in code, checks every frame, and renders the MP4 with voice, sound and music.

Run:  python3 app.py            (opens http://127.0.0.1:8795)
Needs: Claude Code (signed in), Node, ffmpeg, Google Chrome. Settings › Check & set up installs the rest.
Standard library only; Python 3.9+.
"""
import datetime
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

GROUPS = {
    "01-product-launch": "Products & apps", "02-viral-shorts": "Viral shorts", "03-ai-tech": "AI & tech",
    "04-documentary": "True crime & investigations", "05-finance-maps": "Money, business & maps",
    "06-science-3d": "Science & how things work", "07-courses-books": "Mindset & books", "08-creative-brand": "Cinematic essays",
}
VOICES = [  # edge-tts voices (natural, need internet); the engine falls back to the Mac's own voice offline
    ("en-US-ChristopherNeural", "Christopher · US, calm male"), ("en-US-AndrewNeural", "Andrew · US, warm male"),
    ("en-US-GuyNeural", "Guy · US, energetic male"), ("en-US-AriaNeural", "Aria · US, bright female"),
    ("en-US-JennyNeural", "Jenny · US, friendly female"), ("en-GB-RyanNeural", "Ryan · British male"),
    ("en-GB-SoniaNeural", "Sonia · British female"), ("en-AU-WilliamNeural", "William · Australian male"),
    ("en-IN-PrabhatNeural", "Prabhat · Indian male"), ("en-IN-NeerjaNeural", "Neerja · Indian female"),
]
DEFAULTS = {"library": os.path.expanduser("~/Movies/GRIT Film Studio"), "connection": "subscription", "model": "",
            "voice": "en-US-ChristopherNeural", "aspect": "9:16", "seconds": 45}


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
    return os.path.join(settings()["library"], "projects.json")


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
def key_get():
    if not IS_MAC:
        return os.environ.get("ANTHROPIC_API_KEY", "")
    r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", "anthropic", "-w"],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def key_set(value):
    if not IS_MAC:
        raise RuntimeError("The Keychain is only on a Mac.")
    subprocess.run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", "anthropic", "-w", value],
                   check=True, capture_output=True)


def key_delete():
    if IS_MAC:
        subprocess.run(["security", "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", "anthropic"], capture_output=True)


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


# ---------------------------------------------------------------- checks & setup
def which(cmd):
    return shutil.which(cmd) or next((p for p in ("/opt/homebrew/bin/" + cmd, "/usr/local/bin/" + cmd,
                                                   os.path.expanduser("~/.local/bin/" + cmd), os.path.expanduser("~/.claude/local/" + cmd))
                                      if os.path.exists(p)), None)


def run_ok(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, (r.stdout or r.stderr).strip()[:200]
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:200]


def chrome_path():
    for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
              "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
        if os.path.exists(p):
            return p
    return which("google-chrome") or which("chromium") or os.environ.get("CHROME_PATH")


def check():
    items = []
    claude = which("claude")
    ok, ver = run_ok([claude, "--version"]) if claude else (False, "")
    items.append({"id": "claude", "name": "Claude Code", "ok": ok, "detail": ver if ok else "Not found. In Terminal: curl -fsSL https://claude.ai/install.sh | bash, then run claude once to sign in."})
    node = which("node")
    ok, ver = run_ok([node, "--version"]) if node else (False, "")
    items.append({"id": "node", "name": "Node.js", "ok": ok, "detail": ver if ok else "Not found. Install from nodejs.org (LTS) or: brew install node"})
    ff = which("ffmpeg")
    items.append({"id": "ffmpeg", "name": "ffmpeg", "ok": bool(ff), "detail": ff or "Not found. In Terminal: brew install ffmpeg"})
    ch = chrome_path()
    items.append({"id": "chrome", "name": "Google Chrome", "ok": bool(ch), "detail": ch or "Not found. Install Google Chrome; the engine renders frames with it."})
    eng = os.path.exists(os.path.join(ENGINE, "core", "runtime", "stage.js"))
    mods = os.path.exists(os.path.join(ENGINE, "node_modules", "three"))
    items.append({"id": "engine", "name": "Video engine (132 styles)", "ok": eng and mods,
                  "detail": "Ready" if eng and mods else "Not installed yet: press Set up."})
    ok, _ = run_ok([sys.executable, "-c", "import numpy, scipy, edge_tts"])
    items.append({"id": "python", "name": "Voice & audio tools", "ok": ok, "detail": "Ready" if ok else "Not installed yet: press Set up."})
    s = settings()
    items.append({"id": "connection", "name": "Claude connection", "ok": s["connection"] == "subscription" or bool(key_get()),
                  "detail": "Your Claude plan (via Claude Code's sign-in)" if s["connection"] == "subscription" else
                  ("API key saved in your Keychain" if key_get() else "API key mode, but no key saved yet.")})
    return items


SETUP = {"running": False, "log": [], "done": False, "ok": False}


def setup_engine():
    SETUP.update(running=True, log=[], done=False, ok=False)

    def say(m):
        SETUP["log"].append(m)

    try:
        os.makedirs(HOME, exist_ok=True)
        git = which("git")
        if not os.path.exists(os.path.join(ENGINE, ".git")):
            if not git:
                raise RuntimeError("git isn't installed. In Terminal: xcode-select --install")
            say("Downloading the video engine (about 120 MB)…")
            subprocess.run([git, "clone", "--filter=blob:none", ENGINE_REPO, ENGINE], check=True, capture_output=True, text=True)
        say("Pinning the tested version…")
        subprocess.run([git, "-C", ENGINE, "checkout", "-q", ENGINE_COMMIT], check=True, capture_output=True, text=True)
        npm = which("npm")
        if not npm:
            raise RuntimeError("Node.js isn't installed. Install it from nodejs.org, then press Set up again.")
        say("Installing the engine's packages…")
        subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=ENGINE, check=True, capture_output=True, text=True)
        say("Installing voice and audio tools…")
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--user", "-q", "numpy", "scipy", "edge-tts"], capture_output=True, text=True)
        if r.returncode != 0:
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--user", "--break-system-packages", "-q", "numpy", "scipy", "edge-tts"], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("Couldn't install the voice tools: " + (r.stderr or "")[-300:])
        global _STYLES
        _STYLES = None
        say("Done. %d styles ready." % len(styles()))
        SETUP["ok"] = True
    except subprocess.CalledProcessError as e:
        say("Failed: " + ((e.stderr or e.stdout or str(e)) if isinstance(e.stderr, str) else str(e))[-400:])
    except Exception as e:  # noqa: BLE001
        say("Failed: %s" % e)
    finally:
        SETUP.update(running=False, done=True)


# ---------------------------------------------------------------- jobs (one at a time)
JOBS = {}
QUEUE = []
QLOCK = threading.Condition()


def slug(s):
    s = re.sub(r"[^A-Za-z0-9 _-]", "", s or "").strip()
    return re.sub(r"\s+", " ", s)[:60] or "Untitled"


def work_dir(pid):
    return os.path.join(ENGINE, "studio", pid)


MAKE_PROMPT = """You are making a finished video with the explainer-video engine in this repository ({engine}).
Follow the skill exactly: {engine}/skills/explainer-video/SKILL.md (read it first, and the references it points to).

THE JOB
- Style: {style} — read {engine}/styles/{style}/STYLE.md and study {engine}/styles/{style}/demo/index.html closely.
  Match its look, materials, palette, camera language, typography and caption treatment. Reuse its helper functions and
  drawing code where they fit, but build NEW scenes for this script; never just retitle the demo.
- Aspect: {aspect} ({orient}). Make it native to this aspect.
- Target length: about {seconds} seconds.
- Narration voice: edge-tts voice "{voice}" (pass --voice {voice} to core/audio/tts_align.py).
{script_block}
- Extra notes from the creator: {notes}

WORK IN THIS FOLDER ONLY: {work} (it's inside the repository, so /core/runtime imports work).
1. Write the narration to narration.txt. Run core/audio/tts_align.py with --script-file narration.txt --voice {voice}
   --out-wav out/voice.wav --out-json out/captions.json --out-srt out/captions.srt, so scene timing follows the real voice.
2. Plan 4-8 acts with a new visual idea every 3.5-5 seconds and a strong first 3 seconds (see the director playbook).
3. Write index.html (deterministic: everything a function of t; no Math.random or Date.now). Set the stage duration to the
   voice length plus about 1 second, and set stage.meta.narration to the narration text.
4. Run: node core/render/readcheck.mjs {rel}/index.html --aspect {aspect}. Fix every problem and run it again (at most 3 rounds).
5. Render: node core/build-film.mjs {rel}/index.html --aspect {aspect} --out {rel}/out/film.mp4 --poster {rel}/out/poster.webp
6. Check the result: extract 4 frames with ffmpeg (ffmpeg -ss <t> -i out/film.mp4 -frames:v 1 out/check-N.png), look at them,
   and fix anything that looks broken, clipped, empty or off-style, then render again.
Don't change anything outside {rel}. Don't install anything. Finish with a 2-3 line summary of the film.
"""

CHANGE_PROMPT = """The creator wants changes to the video in {rel}: {note}
Make only those changes in {rel}/index.html (and narration.txt plus the voice files if the words change — re-run
tts_align.py and re-time the scenes). Then run the readcheck again, fix problems, and render again to the same
{rel}/out/film.mp4 and poster. Check a few frames. Don't change anything outside {rel}. Finish with a 1-2 line summary.
"""


def claude_cmd(prompt, p, resume=None):
    s = settings()
    tools = ",".join(["Read", "Edit", "Write", "Glob", "Grep", "Bash(node *)", "Bash(python3 *)", "Bash(ffmpeg *)", "Bash(ffprobe *)",
                      "Bash(ls *)", "Bash(mkdir *)", "Bash(cat *)", "Bash(cp *)"])
    cmd = [which("claude") or "claude", "-p", prompt, "--output-format", "stream-json", "--verbose",
           "--permission-mode", "acceptEdits", "--allowedTools", tools]
    env = dict(os.environ)
    ch = chrome_path()
    if ch:
        env["CHROME_PATH"] = ch
    env["PATH"] = os.pathsep.join([os.path.dirname(x) for x in (which("node"), which("ffmpeg")) if x] + [env.get("PATH", "")])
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
                    cmdline = inp.get("command", "")
                    label = ("Checking every frame for problems" if "readcheck" in cmdline else
                             "Rendering the film" if "build-film" in cmdline else
                             "Recording the voice" if "tts_align" in cmdline else
                             "Looking at frames" if "ffmpeg" in cmdline and "frames" in cmdline else cmdline[:90])
                    lines.append(("tool", label))
                elif name in ("Glob", "Grep"):
                    lines.append(("tool", "Searching the engine"))
                else:
                    lines.append(("tool", name))
        return lines
    if t == "result":
        return [("done", (ev.get("result") or "")[:600])]
    return None


def run_job(job):
    p = get_project(job["project"])
    work = work_dir(p["id"])
    os.makedirs(os.path.join(work, "out"), exist_ok=True)
    rel = os.path.relpath(work, ENGINE)
    if job["kind"] == "make":
        script = (p.get("script") or "").strip()
        script_block = ("- Narration (use these words exactly; you may only fix obvious typos):\n\"\"\"\n%s\n\"\"\"" % script if script else
                        "- Topic: %s\n  Write the narration yourself first: a strong hook, clear and true, in plain spoken English, "
                        "sized to the target length. Don't invent facts, numbers or quotes; keep claims general if unsure." % p.get("topic", ""))
        prompt = MAKE_PROMPT.format(engine=ENGINE, style=p["style"], aspect=p["aspect"],
                                    orient="vertical 1080x1920" if p["aspect"] == "9:16" else "horizontal 1920x1080",
                                    seconds=p["seconds"], voice=p["voice"], script_block=script_block,
                                    notes=p.get("notes") or "none", work=work, rel=rel)
        resume = None
    else:
        prompt = CHANGE_PROMPT.format(rel=rel, note=job["note"])
        resume = p.get("session")
        film = os.path.join(work, "out", "film.mp4")
        if os.path.exists(film):  # keep the previous version
            n = len(p.get("versions", [])) + 1
            shutil.copy2(film, os.path.join(work, "out", "film-v%d.mp4" % n))
            p.setdefault("versions", []).append({"n": n, "note": p.get("last_note", "first version"), "at": p.get("updated")})
    p["status"], p["updated"] = "working", now()
    if job["kind"] == "change":
        p["last_note"] = job["note"]
    save_project(p)
    try:
        cmd, env = claude_cmd(prompt, p, resume)
    except RuntimeError as e:
        job["log"].append(("error", str(e)))
        finish(job, p, False, str(e))
        return
    job["log"].append(("tool", "Starting Claude…"))
    try:
        proc = subprocess.Popen(cmd, cwd=ENGINE, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
                                start_new_session=True)
    except OSError as e:
        finish(job, p, False, "Couldn't start Claude Code: %s" % e)
        return
    job["proc"] = proc
    result = {}
    for line in proc.stdout:
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            p["session"] = ev.get("session_id") or p.get("session")
            save_project(p)
        for item in friendly(ev) or []:
            job["log"].append(item)
            del job["log"][:-300]
        if ev.get("type") == "result":
            result = ev
    proc.wait()
    err = (proc.stderr.read() or "").strip()[-600:]
    if job.get("cancelled"):
        finish(job, p, False, "Stopped.")
        return
    p["session"] = result.get("session_id") or p.get("session")
    if result.get("total_cost_usd") is not None:
        p["cost"] = round(float(p.get("cost") or 0) + float(result["total_cost_usd"]), 2)
    film = os.path.join(work, "out", "film.mp4")
    ok = os.path.exists(film) and not result.get("is_error")
    if ok:
        dest = os.path.join(settings()["library"], "%s %s" % (p["created"][:10], slug(p["title"])))
        os.makedirs(dest, exist_ok=True)
        name = slug(p["title"]) + (" v%d" % (len(p.get("versions", [])) + 1) if p.get("versions") else "") + ".mp4"
        shutil.copy2(film, os.path.join(dest, name))
        for extra in ("narration.txt",):
            if os.path.exists(os.path.join(work, extra)):
                shutil.copy2(os.path.join(work, extra), os.path.join(dest, extra))
        p["folder"], p["file"] = dest, name
        p["summary"] = (result.get("result") or "")[:600]
    finish(job, p, ok, "" if ok else (result.get("result") or err or "Claude stopped without a film. See the log.")[:600])


def finish(job, p, ok, error):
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
    proc = job.get("proc")
    if proc and proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGINT)
            time.sleep(2)
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass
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
            return self.send(200, styles())
        if path == "/api/check":
            return self.send(200, {"items": check(), "setup": {k: SETUP[k] for k in ("running", "log", "done", "ok")}})
        if path == "/api/projects":
            out = []
            for p in projects():
                live = next((j for j in JOBS.values() if j["project"] == p["id"] and j["status"] in ("queued", "working")), None)
                out.append(dict(p, job=live["id"] if live else None))
            return self.send(200, out)
        m = re.match(r"^/api/jobs/(\w+)$", path)
        if m:
            j = JOBS.get(m.group(1))
            if not j:
                return self.send(404, {"error": "no such job"})
            since = int(parse_qs(u.query).get("since", ["0"])[0])
            return self.send(200, {"status": j["status"], "log": j["log"][since:], "next": len(j["log"]),
                                   "seconds": int(time.time() - j["started"]), "position": QUEUE.index(j) + 1 if j in QUEUE else 0})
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
        path = urlparse(self.path).path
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
        if path == "/api/key":
            if b.get("delete"):
                key_delete()
                return self.send(200, {"ok": True})
            k = (b.get("key") or "").strip()
            if not k.startswith("sk-ant-"):
                return self.send(400, {"error": "That doesn't look like an Anthropic API key (they start with sk-ant-)."})
            try:
                key_set(k)
            except Exception as e:  # noqa: BLE001
                return self.send(500, {"error": str(e)})
            return self.send(200, {"ok": True})
        if path == "/api/setup":
            if not SETUP["running"]:
                threading.Thread(target=setup_engine, daemon=True).start()
            return self.send(200, {"ok": True})
        if path == "/api/make":
            style = b.get("style", "")
            if style not in {x["id"] for x in styles()}:
                return self.send(400, {"error": "Pick a style first."})
            script, topic = (b.get("script") or "").strip(), (b.get("topic") or "").strip()
            if not script and not topic:
                return self.send(400, {"error": "Add a script or a topic."})
            s = settings()
            p = {"id": uuid.uuid4().hex[:10], "title": slug(b.get("title") or topic or script[:40]), "style": style,
                 "aspect": b.get("aspect") if b.get("aspect") in ("9:16", "16:9") else s["aspect"],
                 "voice": b.get("voice") if b.get("voice") in dict(VOICES) else s["voice"],
                 "seconds": max(15, min(600, int(b.get("seconds") or s["seconds"]))), "script": script[:20000], "topic": topic[:2000],
                 "notes": (b.get("notes") or "")[:2000], "created": now(), "updated": now(), "status": "queued", "versions": []}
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
                    return self.send(400, {"error": "This video has no Claude session to continue."})
                job = enqueue(pid, "change", note[:3000])
                return self.send(200, {"job": job["id"]})
            if action == "cancel":
                for j in JOBS.values():
                    if j["project"] == pid and j["status"] in ("queued", "working"):
                        cancel(j)
                return self.send(200, {"ok": True})
            if action == "open":
                if p.get("folder") and IS_MAC:
                    subprocess.run(["open", p["folder"]])
                return self.send(200, {"ok": True})
            if action == "delete":  # removes it from the list; the files stay in the library folder
                if not b.get("confirm"):
                    return self.send(400, {"error": "confirm"})
                with LOCK:
                    save_json(projects_file(), [x for x in projects() if x["id"] != pid])
                return self.send(200, {"ok": True})
        return self.send(404, {"error": "not found"})


def main():
    os.makedirs(HOME, exist_ok=True)
    os.makedirs(settings()["library"], exist_ok=True)
    for p in projects():  # a restart stops any job that was running
        if p.get("status") in ("queued", "working"):
            p["status"], p["error"] = "stopped", "The app was closed while this was being made."
            save_project(p)
    threading.Thread(target=worker, daemon=True).start()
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
