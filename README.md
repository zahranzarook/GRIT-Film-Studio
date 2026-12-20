# GRIT Film Studio

A Mac app for making explainer videos. Paste a script (or just a topic), pick one of 132 video styles, and Claude writes the film, checks every frame, records the voice and renders an MP4. Then ask for changes in plain words.

The styles and rendering come from the open-source [explainer-video](https://github.com/doorlessai/explainer-video) engine (MIT), pinned to a tested version.

## Install

   - It is signed and notarized by Apple (from 1.8.3), so macOS only asks the usual "downloaded from the internet" question.
   - It's signed with an Apple Developer ID and notarized by Apple, so macOS opens it like any other downloaded app.
2. **Install**: one button. The app downloads what it needs into its own folder (`~/.grit-film-studio`): Node.js, ffmpeg, the video engine, a browser for rendering (skipped if you have Chrome), voice tools and Claude Code. No Terminal, no Homebrew, no admin password.
3. **Connect an AI**, the one that writes and checks each film:
   - **Claude** (recommended, best films): **Sign in with Claude** to use your Pro or Max plan, or paste an **API key** from the Claude Console (kept in your Mac's Keychain). Claude's free plan doesn't include Claude Code, so it can't be used here.
   - **ChatGPT (Codex)**: sign in with a ChatGPT account. Free accounts work, with small limits, so a long film may stop partway.
   - **OpenCode free models**: no account. Pick a free model; the list changes often and quality varies. Free models may use your prompts for training. Optionally add a free **Google AI Studio** (Gemini) or **OpenRouter** key for more models (also kept in the Keychain).
   The ChatGPT and OpenCode tools are installed when you first pick them.

## Using it

- **Styles**: browse, search, open any style for a live demo, then **Use this style**.
- **New video**: title, then a script, just a topic, or **your own audio** (a voiceover, a song or a video's sound, up to 10 minutes), plus an optional **brief**, vertical or horizontal, voice and length. A film usually takes 10–30 minutes.
  - **Pace follows the brief.** Write how it should be cut and move ("a cut every second", "slow and calm", "fast zoom-ins"), and that wins over the style's own timing. The style sets the look. With no direction, films are cut like Reels: a hook in the first second and a new shot every 2–3 seconds.
  - **Voice**: the studio voices (Kokoro, marked "studio voice") run on your computer and download once (about 350 MB) the first time you pick one; the others are Microsoft's online voices. Sound effects are real recordings from [SFX Kit](https://github.com/wyzowl/sfx-kit) (CC0).
  - **Your own audio** becomes the soundtrack as it is (no AI voice, no added music). The studio finds the beat and, with speech recognition (installed the first time you use it, about 150 MB), the words and when they're said, so cuts and captions land on them.
- **My videos**: watch progress, play the film, ask for changes (every version is kept), Show in Finder. Films are saved to `~/Movies/GRIT Film Studio/`.
- **Usage**: what the AI used for every run, plus today, this month and all-time totals: tokens, Claude time and cost. On an API key the cost is what you're charged; on a Claude plan it's what the same work would cost on the API (your plan's own limits are at claude.ai → Settings → Usage).
- **Updates**: the studio checks for new versions by itself. When one is out you get a Mac notification and a bar in the window: **Update now** downloads it, checks it, replaces the app in place and reopens it. Sign-ins, settings, history and videos stay. Settings › Updates has **Check for updates**. (Each release publishes `latest.json` with the version, notes, zip, SHA-256 and size.)
- **Keeps running**: closing the window doesn't stop it. Videos keep being made in the background; open the app again to see them. Settings has **Start when I log in** and **Quit the studio**.

## For developers

- The Mac app is a native window (`native/main.swift`, AppKit + Apple's WebKit) around the studio, which runs as a local Python server from `~/.grit-film-studio/app/<version>`. GitHub Actions builds it on a Mac (`.github/workflows/build.yml`): run it from the Actions tab, or push a tag like `v1.3.0` to publish a release.

- Mac signing: builds are signed with a Developer ID and notarized by Apple when the Apple secrets are set in GitHub (`packaging/sign_mac.sh`); how to set them up is in `packaging/MAC_SIGNING.md`. Without them the app is only ad-hoc signed.
- `python3 app.py` runs it from source (opens http://127.0.0.1:8795). `python3 packaging/build_app.py` builds `dist/GRIT Film Studio.app` and a zip.
- Standard library only, Python 3.9+. The app finds a Python 3.9+ on the Mac, or downloads a private one the first time.
- `tests/fake_claude.py` stands in for `claude` (including `auth status`) so the whole flow can be tested without using Claude:
  ```
  mkdir -p /tmp/fake && cp tests/fake_claude.py /tmp/fake/claude && chmod +x /tmp/fake/claude
  PATH=/tmp/fake:$PATH FAKE_FILM=some.mp4 FAKE_POSTER=some.webp python3 app.py
  ```
- Test switches: `FILM_STUDIO_HOME`, `FILM_STUDIO_PORT`, `FILM_STUDIO_FRESH=1` (ignore Node/Claude already installed), `FILM_STUDIO_NODE_TGZ`, `FILM_STUDIO_ENGINE_SRC`.
