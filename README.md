# GRIT Film Studio

A personal desktop app for making explainer videos. Paste a script (or just a topic), pick one of 132 video styles, and Claude writes the film, checks every frame, records the voice and renders an MP4. Then ask for changes in plain words.

The styles and rendering come from the open-source [explainer-video](https://github.com/doorlessai/explainer-video) engine (MIT), pinned to a tested commit.

## What you need (Mac)

1. **Claude Code**, signed in to your Claude plan:
   ```
   curl -fsSL https://claude.ai/install.sh | bash
   claude        # sign in once, then type /exit
   ```
   Or use an API key instead (Settings → Claude → API key). The key is kept in your Mac's Keychain, never in a file.
2. **Node.js 20+**: `brew install node`
3. **ffmpeg**: `brew install ffmpeg`
4. **Google Chrome** (normal install in /Applications)
5. **Python 3.9+** (already on macOS with the Xcode command line tools)

## Start

Double-click **start.command**. The first time, macOS may ask you to allow it: right-click → Open.

Or from Terminal:
```
python3 app.py
```
It opens http://127.0.0.1:8795 in your browser. Only this computer can reach it.

First time: go to **Settings → Set up / repair the engine**. This downloads the engine (about 5 minutes), its Node packages and the voice tools. Every row in "Check & set up" should then show a tick.

## Making a video

1. **Styles**: browse, search and open any style to see its live demo. Click **Use this style**.
2. Add a title, then either your script or a topic, plus any notes for Claude.
3. Choose vertical 9:16 or horizontal 16:9, a voice and a length. Click **Make video**.
4. Watch progress under **My videos**. A film usually takes 10–30 minutes; you can keep using the app while it works.
5. When it's ready, play it, then type changes under **Ask for changes**. Claude carries on the same session, and each version is saved separately.

Finished films are saved to `~/Movies/GRIT Film Studio/<date> <title>/` (you can change this in Settings), together with the narration script.

## Costs

- **My Claude plan**: uses your plan's limits; no extra bill.
- **API key**: paid per video. The app shows the approximate cost on each video.

## Notes

- "Remove from list" only hides a video in the app. Your files in the videos folder are never deleted.
- **Stop** cancels a running job safely.
- App data lives in `~/.grit-film-studio` (the engine plus working files for each video).
- Port: set `FILM_STUDIO_PORT` to change it.

## Development

`tests/fake_claude.py` stands in for `claude` so the whole flow can be tested without spending usage:
```
mkdir -p /tmp/fake && cp tests/fake_claude.py /tmp/fake/claude && chmod +x /tmp/fake/claude
PATH=/tmp/fake:$PATH FAKE_FILM=some.mp4 FAKE_POSTER=some.webp python3 app.py
```
