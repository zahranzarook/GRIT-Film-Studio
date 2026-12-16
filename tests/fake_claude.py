#!/usr/bin/env python3
"""Stand-in for `claude -p` in tests: prints stream-json like Claude Code and 'renders' by copying a sample film."""
import json, os, re, shutil, sys, time
args = sys.argv[1:]
if args[:2] == ["auth", "status"]:
    import json as _j; print(_j.dumps({"loggedIn": True, "authMethod": "claude.ai", "email": "you@example.com"})); sys.exit(0)
if "--version" in args: print("0.0.0 (fake Claude Code)"); sys.exit(0)
prompt = args[args.index("-p") + 1]
m = re.search(r"WORK IN THIS FOLDER ONLY: (\S+)", prompt) or re.search(r"the video in (\S+?):", prompt)
work = m.group(1)
if not os.path.isabs(work):
    work = os.path.join(os.getcwd(), work)
def emit(ev): print(json.dumps(ev), flush=True); time.sleep(0.2)
emit({"type": "system", "subtype": "init", "session_id": "sess-123"})
emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "I'll read the style guide first."}, {"type": "tool_use", "name": "Read", "input": {"file_path": "/x/STYLE.md"}}]}})
emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "python3 core/audio/tts_align.py --script-file narration.txt"}}]}})
emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": work + "/index.html"}}]}})
emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "node core/render/readcheck.mjs x --aspect 9:16"}}]}})
emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "node core/build-film.mjs x --out film.mp4"}}]}})
os.makedirs(os.path.join(work, "out"), exist_ok=True)
shutil.copy(os.environ["FAKE_FILM"], os.path.join(work, "out", "film.mp4"))
shutil.copy(os.environ["FAKE_POSTER"], os.path.join(work, "out", "poster.webp"))
open(os.path.join(work, "narration.txt"), "w").write("narration")
emit({"type": "result", "subtype": "success", "is_error": False, "session_id": "sess-123", "total_cost_usd": 1.23, "num_turns": 41, "duration_ms": 734000, "usage": {"input_tokens": 1830, "output_tokens": 48211, "cache_read_input_tokens": 1520400, "cache_creation_input_tokens": 96320}, "modelUsage": {"claude-opus-5-5": {}}, "result": "A 30-second paper-cut story about the Eiffel Tower con, in five acts."})
