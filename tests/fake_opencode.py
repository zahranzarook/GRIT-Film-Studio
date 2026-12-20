#!/usr/bin/env python3
"""Stand-in for `opencode` in tests: speaks `run --format json` events and writes the files the studio asks for.
FAKE_SCENE = scene HTML to use as index.html.
FAKE_OC_BROKEN = "model=error,model=nofile,…": models that break, either with an error event (like a rate limit)
                 or by ending the turn without saving any file, or "limit": like the real free gateway, print nothing,
                 write the error only to OpenCode's log and hang. Every other model works."""
import json, os, re, shutil, sys

args = sys.argv[1:]
if "--version" in args:
    print("0.0.0-fake"); sys.exit(0)
if args[:1] == ["models"]:
    prov = args[1] if len(args) > 1 else "opencode"
    if prov == "opencode":
        print("opencode/big-pickle\nopencode/grok-code-free\nopencode/qwen3-coder-free\nopencode/gpt-5-pro")
    sys.exit(0)
if args[:1] != ["run"]:
    sys.exit(0)
model = args[args.index("-m") + 1] if "-m" in args else "opencode/big-pickle"
prompt = args[-1]
broken = dict(x.split("=", 1) for x in os.environ.get("FAKE_OC_BROKEN", "").split(",") if "=" in x)
if os.environ.get("FAKE_PROMPT_LOG"):
    with open(os.environ["FAKE_PROMPT_LOG"], "a") as fh:
        fh.write("=" * 30 + " model " + model + "\n" + prompt[:300] + "\n")
work = (re.search(r"Work only in this folder: (\S+)", prompt) or re.search(r"(/\S+/studio/\w+)", prompt)).group(1)


def emit(o):
    o.setdefault("sessionID", "ses_fake_" + model.split("/")[-1])
    print(json.dumps(o), flush=True)


if broken.get(model) == "limit":
    import time
    log = os.path.join(os.environ.get("XDG_DATA_HOME", "."), "opencode", "log")
    os.makedirs(log, exist_ok=True)
    with open(os.path.join(log, "opencode.log"), "a") as fh:
        fh.write('timestamp=x level=ERROR run=1 message="stream error" providerID=opencode modelID=%s session.id=ses_x '
                 'error.error="AI_APICallError: Free usage limit reached. Subscribe to keep going"\n' % model.split("/")[-1])
    time.sleep(3600)
emit({"type": "step_start", "part": {}})
if broken.get(model) == "error":
    emit({"type": "error", "error": {"name": "APIError", "data": {"message": "Rate limit exceeded for " + model}}})
    sys.exit(1)
if broken.get(model) != "nofile":
    if "narration.txt as plain spoken English" in prompt:
        open(os.path.join(work, "narration.txt"), "w").write("The sky is blue because air scatters blue light the most.\n")
        emit({"type": "tool_use", "part": {"tool": "write", "state": {"input": {"filePath": work + "/narration.txt"}}}})
    elif any(k in prompt for k in ("Write the scene to", "Save it now", "Fix", "changes", "narration changed")):
        shutil.copy(os.environ["FAKE_SCENE"], os.path.join(work, "index.html"))
        emit({"type": "tool_use", "part": {"tool": "write", "state": {"input": {"filePath": work + "/index.html"}}}})
emit({"type": "text", "part": {"text": "Done (" + model + ")."}})
emit({"type": "step_finish", "part": {"cost": 0, "tokens": {"input": 1000, "output": 2000, "reasoning": 0, "cache": {"read": 0, "write": 0}}}})
