#!/usr/bin/env python3
"""Stand-in for `claude` in tests: speaks stream-json and writes the files the studio asks for (no real AI).
FAKE_SCENE = path to a scene HTML to use as index.html (e.g. a style demo with a short duration)."""
import json, os, re, shutil, sys, time

args = sys.argv[1:]
if "--version" in args:
    print("0.0.0 (fake Claude Code)"); sys.exit(0)
# Sign-in, like the real one: a long, pretty-printed status (longer than 200 characters) and a browser login.
# FAKE_SIGNED_OUT=1 starts signed out; `auth login` then signs in after a few seconds and exits.
SIGNED = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR", "/tmp"), "fake-signed-in")
if args[:2] == ["auth", "status"]:
    if os.environ.get("FAKE_SIGNED_OUT") and not os.path.exists(SIGNED):
        print(json.dumps({"loggedIn": False, "authMethod": "none", "apiProvider": "firstParty"}, indent=2)); sys.exit(1)
    print(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty", "email": "you@example.com",
                      "orgId": "00000000-0000-0000-0000-000000000000", "orgName": "you@example.com's Organization",
                      "subscriptionType": "max", "configDirectory": os.environ.get("CLAUDE_CONFIG_DIR", "")}, indent=2)); sys.exit(0)
if args[:2] == ["auth", "login"]:
    print("Opening browser to sign in…\nIf the browser didn't open, visit: https://claude.ai/oauth/authorize?code=true&client_id=fake", flush=True)
    time.sleep(float(os.environ.get("FAKE_LOGIN_SECONDS", "4")))
    open(SIGNED, "w").close()
    print("Login successful.", flush=True); sys.exit(0)
if args[:2] == ["auth", "logout"]:
    if os.path.exists(SIGNED):
        os.remove(SIGNED)
    print("Successfully logged out."); sys.exit(0)
prompt = args[args.index("-p") + 1] if "-p" in args else ""
work = (re.search(r"Work only in this folder: (\S+)", prompt) or re.search(r"(/\S+/studio/\w+)", prompt)).group(1)

if os.environ.get("FAKE_PROMPT_LOG"):  # tests can read what the AI was asked
    with open(os.environ["FAKE_PROMPT_LOG"], "a") as fh:
        fh.write("=" * 30 + "\n" + prompt + "\n")
def emit(o):
    print(json.dumps(o), flush=True)

emit({"type": "system", "subtype": "init", "session_id": "sess-123"})
if "narration.txt as plain spoken English" in prompt:
    open(os.path.join(work, "narration.txt"), "w").write("Paris, 1925. A man reads a short story in the paper and sees a chance to sell the Eiffel Tower.\n")
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": work + "/narration.txt"}}]}})
elif "Write the scene to" in prompt and os.environ.get("FAKE_SCENE_MISS") == "nothing":
    pass  # like a free model that ends its turn without saving the scene
elif "Write the scene to" in prompt and os.environ.get("FAKE_SCENE_MISS") == "stray":
    shutil.copy(os.environ["FAKE_SCENE"], os.path.join(os.getcwd(), "index.html"))  # saved with a relative path
elif "Write the scene to" in prompt or "Fix" in prompt or "changes" in prompt or "narration changed" in prompt or "Save it now" in prompt:
    shutil.copy(os.environ["FAKE_SCENE"], os.path.join(work, "index.html"))
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": work + "/index.html"}}]}})
    if "changes" in prompt and "ending" in prompt:
        open(os.path.join(work, "narration.txt"), "a").write("And nobody ever got their money back.\n")
emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Done."}]}})
time.sleep(0.5)
emit({"type": "result", "subtype": "success", "is_error": False, "session_id": "sess-123", "total_cost_usd": 0.41, "num_turns": 7,
      "duration_ms": 60000, "usage": {"input_tokens": 900, "output_tokens": 12000, "cache_read_input_tokens": 300000, "cache_creation_input_tokens": 20000},
      "result": "A short paper-cut story about the Eiffel Tower con."})
