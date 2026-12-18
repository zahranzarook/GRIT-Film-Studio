"""Windows CI: run the engine's frame check and a full render exactly as the studio does (its tool_env, its node,
its Python, ffmpeg and browser), on one of the free styles' demos. Usage: python.exe win_engine_test.py <studio dir>"""
import json
import os
import subprocess
import sys

sys.path.insert(0, sys.argv[1])
import app  # noqa: E402

env = app.tool_env()
env["ENGINE_ROOT"] = app.ENGINE
runner = os.path.join(app.APP_DIR, "engine_run.mjs")
html = os.path.join(app.ENGINE, "styles", "coldfusion-empire", "demo", "index.html")
out = os.path.join(app.HOME, "ci-test")
os.makedirs(out, exist_ok=True)
node = app.which("node")
print("node", node, "| python", env.get("EXPLAINER_PYTHON"), "| ffmpeg", app.which("ffmpeg"), flush=True)
for args, what in (([node, runner, "check", html, "9:16"], "check"),
                   ([node, runner, "film", html, "9:16", os.path.join(out, "film.mp4"), os.path.join(out, "poster.webp"), "-",
                     "en-US-ChristopherNeural"], "film")):
    r = subprocess.run(args, cwd=app.ENGINE, env=env, capture_output=True, text=True, timeout=1800)
    print("---", what, "exit", r.returncode, "\n", r.stdout[-1500:], "\n", r.stderr[-3000:], flush=True)
    last = next((json.loads(l) for l in reversed(r.stdout.strip().splitlines()) if l.startswith("{")), None)
    if r.returncode or last is None:
        sys.exit("the engine's %s step failed on Windows" % what)
mp4 = os.path.join(out, "film.mp4")
assert os.path.getsize(mp4) > 50_000, "the film is empty"
print("rendered", mp4, os.path.getsize(mp4), "bytes")
