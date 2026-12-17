#!/bin/bash
# GRIT Film Studio: the whole customer journey on a real Mac (run by .github/workflows/journey.yml).
#   0. a Mac with leftovers: an old studio still running, old data, an old key, an old login item,
#      plus Codex / Claude Code sign-ins and programs from outside the studio
#   1. first open        → brand new: none of that is used or shown, the old studio is replaced
#   2. Install           → tools, engine and the studio's own browser
#   3. pick a free AI    → OpenCode installs inside the studio
#   4. make a video      → a real film from a script, copied to Movies › GRIT Film Studio
#   5. quit              → the studio stops
#   6. open again        → everything kept
#   7. update            → a second copy opened while the first is installed keeps everything
#   8. crash             → with the app gone, the studio stops by itself
#   9. delete + reinstall→ brand new again (sign-ins, keys, settings, history, tools gone), the video file stays
#  10. deleted while open→ the app and the studio stop
set -uo pipefail
VER="$1"
APP="$PWD/dist/GRIT Film Studio.app"
D="$HOME/.grit-film-studio"
V="$HOME/Movies/GRIT Film Studio"
BASE="http://127.0.0.1:8795"
FAILS=0
ok()   { echo "  ✓ $*"; }
bad()  { echo "  ✗ $*"; FAILS=$((FAILS+1)); }
step() { echo; echo "== $*"; }
get()  { curl -s -m 15 "$BASE$1"; }
post() { curl -s -m 60 -H 'Content-Type: application/json' -H "Origin: $BASE" -X POST "$BASE$1" -d "$2"; }
js()   { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }
up()   { get /api/ping | grep -q grit-film-studio; }
running_version() { get /api/ping | js 'd.get("version","")' 2>/dev/null; }
app_pids() { pgrep -f "GRIT Film Studio.app/Contents/MacOS" || true; }
open_app() {  # $1 = path of the .app. Ready = the app has made its install decision and its studio answers.
  local before; before=$(grep "app: open" "$D/launcher.log" 2>/dev/null | tail -1)
  open -n --env FILM_STUDIO_NO_MOVE=1 --env "FILM_STUDIO_IDLE=${IDLE:-90}" "$1"
  for _ in $(seq 1 240); do
    local last; last=$(grep "app: open" "$D/launcher.log" 2>/dev/null | tail -1)
    if [ -n "$last" ] && [ "$last" != "$before" ] && [ "$(running_version)" = "$VER" ]; then
      echo "    $(grep "app: open" "$D/launcher.log" | tail -1 | sed 's/.*app: //')"; sleep 2; return 0
    fi
    sleep 1
  done
  bad "the studio $VER didn't start from $1"; tail -30 "$D/launcher.log" 2>/dev/null; return 1
}
quit_app() {
  osascript -e 'tell application id "io.grittech.filmstudio" to quit' >/dev/null 2>&1
  for _ in $(seq 1 30); do up || break; sleep 1; done
  for _ in $(seq 1 10); do [ -z "$(app_pids)" ] && break; sleep 1; done
}
copy_app() { mkdir -p "$(dirname "$2")"; ditto "$1" "$2"; xattr -dr com.apple.quarantine "$2" 2>/dev/null; }

step "0. A Mac with leftovers"
mkdir -p "$D" "$HOME/.codex" "$HOME/.local/bin" "$HOME/Library/LaunchAgents"
echo '{"ai": "claude", "connection": "subscription"}' > "$D/settings.json"
echo '[{"id": "old1", "title": "Old video", "status": "ready"}]' > "$D/projects.json"
echo '{"OPENAI_API_KEY": "sk-old"}' > "$HOME/.codex/auth.json"
printf '#!/bin/sh\necho "Logged in using ChatGPT"\n' > "$HOME/.local/bin/codex"; chmod +x "$HOME/.local/bin/codex"
printf '#!/bin/sh\necho "{\\"loggedIn\\": true, \\"authMethod\\": \\"claude.ai\\"}"\n' > "$HOME/.local/bin/claude"; chmod +x "$HOME/.local/bin/claude"
security add-generic-password -U -s "GRIT Film Studio" -a anthropic -w sk-ant-old-key >/dev/null
echo '<plist/>' > "$HOME/Library/LaunchAgents/io.grittech.filmstudio.plist"
mkdir -p /tmp/old && cp -R app.py ui engine_run.mjs /tmp/old/ && sed -i '' 's/^APP_VERSION = .*/APP_VERSION = "1.3.0"/' /tmp/old/app.py
(cd /tmp/old && nohup python3 app.py --no-browser >/tmp/old.log 2>&1 &)
for _ in $(seq 1 20); do up && break; sleep 0.5; done
[ "$(running_version)" = "1.3.0" ] && ok "an old 1.3.0 studio is running" || bad "couldn't start the old studio"

step "1. First open (from Downloads)"
copy_app "$APP" "$HOME/Downloads/A/GRIT Film Studio.app"
open_app "$HOME/Downloads/A/GRIT Film Studio.app" && ok "the window's studio is $VER (the old one was replaced)"
[ "$(get /api/connect | js 'd["ai"]')" = "" ] && ok "no AI chosen (nothing assumed)" || bad "an AI was already chosen"
[ "$(get /api/projects | js 'len(d)')" = "0" ] && ok "no old videos listed" || bad "old videos are listed"
security find-generic-password -s "GRIT Film Studio" >/dev/null 2>&1 && bad "the old Keychain key is still there" || ok "old Keychain key removed"
[ -e "$HOME/Library/LaunchAgents/io.grittech.filmstudio.plist" ] && bad "old login item still there" || ok "old login item removed"
get /api/ais | js '[a["id"] for a in d if a["installed"]]' | grep -q -E "codex|claude" && bad "outside Codex/Claude Code detected" || ok "Codex/Claude Code on the Mac are ignored"

step "2. Install"
post /api/setup '{}' >/dev/null
for _ in $(seq 1 240); do
  R=$(get /api/check); [ "$(echo "$R" | js 'd["setup"]["running"]')" = "False" ] && [ "$(echo "$R" | js 'd["setup"]["done"]')" = "True" ] && break; sleep 10
done
echo "$R" | js '"\n".join("    %s: %s" % (s["name"], s["state"]) for s in d["setup"]["steps"])'
[ "$(echo "$R" | js 'all(s["state"]=="done" for s in d["setup"]["steps"])')" = "True" ] && ok "everything installed" || { bad "install: $(echo "$R" | js 'd["setup"]["error"]')"; }
ls "$D/tools/browsers" | grep -q chromium && ok "the studio has its own browser" || bad "no own browser"

step "3. Pick the free AI (OpenCode)"
post /api/ai/select '{"ai": "opencode"}' >/dev/null
for _ in $(seq 1 60); do [ "$(get /api/connect | js 'd["ok"]')" = "True" ] && break; sleep 5; done
[ "$(get /api/connect | js 'd["ok"]')" = "True" ] && ok "OpenCode installed in the studio" || bad "OpenCode didn't install: $(get /api/ais)"
echo "    free models: $(get /api/ai/models | js 'len(d["models"])')"

step "4. Make a video"
P=$(post /api/make '{"title": "Journey test", "style": "clean-vector-explainer", "aspect": "16:9", "seconds": 15,
  "script": "Every great product starts with one small idea. You test it, you fix it, and you ship it. Then you do it again, a little better."}' | js 'd.get("project") or d')
echo "    project: $P"
for _ in $(seq 1 240); do S=$(get /api/projects | js "next((p['status'] for p in d if p['id']=='$P'), 'missing')"); case "$S" in ready|failed|stopped|missing) break;; esac; sleep 10; done
if [ "$S" = "ready" ]; then
  F=$(get /api/projects | js "next(p['folder']+'/'+p['file'] for p in d if p['id']=='$P')")
  [ -s "$F" ] && ok "film ready and saved: $F ($(du -h "$F" | cut -f1))" || bad "film missing in Movies"
  ffprobe -v error -show_entries format=duration -of csv=p=0 "$D/engine/studio/$P/out/film.mp4" 2>/dev/null | sed 's/^/    duration: /'
else
  bad "the video ended as '$S': $(get /api/projects | js "next((p.get('error') for p in d if p['id']=='$P'), '')")"
  J=$(get /api/projects | js "next((p.get('job') or '' for p in d if p['id']=='$P'), '')")
fi
post /api/freekey '{"account": "gemini", "key": "AIzaJourneyTestKey"}' >/dev/null   # a key to check removal later

step "5. Quit"
quit_app
up && bad "the studio is still running after Quit" || ok "Quit stopped the studio"

step "6. Open again"
open_app "$HOME/Downloads/A/GRIT Film Studio.app"
[ "$(get /api/connect | js 'd["ai"]')" = "opencode" ] && ok "AI choice kept" || bad "AI choice lost"
[ "$(get /api/projects | js 'len(d)')" = "1" ] && ok "video list kept" || bad "video list lost"
quit_app

step "7. Update: a second copy opened while the first is still installed"
copy_app "$APP" "$HOME/Applications/GRIT Film Studio.app"
open_app "$HOME/Applications/GRIT Film Studio.app"
[ "$(get /api/connect | js 'd["ai"]')" = "opencode" ] && ok "settings kept on update" || bad "settings lost on update"
security find-generic-password -s "GRIT Film Studio" -a gemini >/dev/null 2>&1 && ok "keys kept on update" || bad "keys lost on update"

step "8. The app crashes: the studio stops by itself"
quit_app
IDLE=20 open_app "$HOME/Applications/GRIT Film Studio.app"
kill -9 $(app_pids) 2>/dev/null
for _ in $(seq 1 60); do up || break; sleep 2; done
up && bad "the studio kept running without the app" || ok "the studio stopped by itself"

step "9. Delete the app and install it again"
mv "$HOME/Downloads/A/GRIT Film Studio.app" "$HOME/.Trash/GRIT Film Studio A.app"
mv "$HOME/Applications/GRIT Film Studio.app" "$HOME/.Trash/GRIT Film Studio.app"
copy_app "$APP" "$HOME/Downloads/C/GRIT Film Studio.app"
open_app "$HOME/Downloads/C/GRIT Film Studio.app"
[ "$(get /api/connect | js 'd["ai"]')" = "" ] && ok "no AI remembered" || bad "AI remembered after reinstall"
[ "$(get /api/projects | js 'len(d)')" = "0" ] && ok "no history" || bad "history remembered after reinstall"
security find-generic-password -s "GRIT Film Studio" >/dev/null 2>&1 && bad "keys remembered after reinstall" || ok "no keys"
[ "$(get /api/check | js 'next(i["ok"] for i in d["items"] if i["id"]=="engine")')" = "False" ] && ok "tools cleared (Install again)" || bad "old tools reused"
[ -d "$D/ai/opencode" ] && [ -n "$(ls -A "$D/ai/opencode/data" 2>/dev/null)" ] && bad "old AI data remains" || ok "no AI sign-in data"
if [ "${S:-}" = "ready" ]; then [ -s "$F" ] && ok "your finished video is still in Movies" || bad "the finished video was deleted"; fi

step "10. Deleted while it's open"
mv "$HOME/Downloads/C/GRIT Film Studio.app" "$HOME/.Trash/GRIT Film Studio C.app"
for _ in $(seq 1 40); do [ -z "$(app_pids)" ] && ! up && break; sleep 2; done
[ -z "$(app_pids)" ] && ok "the app quit" || bad "the app kept running from the Bin"
up && bad "the studio kept running" || ok "the studio stopped"

echo; echo "launcher.log:"; tail -15 "$D/launcher.log" 2>/dev/null
echo; [ "$FAILS" = 0 ] && echo "JOURNEY PASSED" || { echo "JOURNEY FAILED: $FAILS problem(s)"; exit 1; }
