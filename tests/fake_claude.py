#!/usr/bin/env python3
"""Stand-in for `claude` in tests: speaks stream-json and writes the files the studio asks for (no real AI).
FAKE_SCENE = path to a scene HTML to use as index.html (e.g. a style demo with a short duration)."""
import json, os, re, shutil, sys, time

args = sys.argv[1:]
if "--version" in args:
    print("0.0.0 (fake Claude Code)"); sys.exit(0)
if args[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "email": "you@example.com"})); sys.exit(0)
prompt = args[args.index("-p") + 1] if "-p" in args else ""
work = (re.search(r"Work only in this folder: (\S+)", prompt) or re.search(r"(/\S+/studio/\w+)", prompt)).group(1)

def emit(o):
    print(json.dumps(o), flush=True)

emit({"type": "system", "subtype": "init", "session_id": "sess-123"})
if "narration.txt as plain spoken English" in prompt:
    open(os.path.join(work, "narration.txt"), "w").write("Paris, 1925. A man reads a short story in the paper and sees a chance to sell the Eiffel Tower.\n")
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": work + "/narration.txt"}}]}})
elif "Write the scene to" in prompt or "Fix" in prompt or "changes" in prompt or "narration changed" in prompt:
    shutil.copy(os.environ["FAKE_SCENE"], os.path.join(work, "index.html"))
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": work + "/index.html"}}]}})
    if "changes" in prompt and "ending" in prompt:
        open(os.path.join(work, "narration.txt"), "a").write("And nobody ever got their money back.\n")
emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Done."}]}})
time.sleep(0.5)
emit({"type": "result", "subtype": "success", "is_error": False, "session_id": "sess-123", "total_cost_usd": 0.41, "num_turns": 7,
      "duration_ms": 60000, "usage": {"input_tokens": 900, "output_tokens": 12000, "cache_read_input_tokens": 300000, "cache_creation_input_tokens": 20000},
      "result": "A short paper-cut story about the Eiffel Tower con."})
