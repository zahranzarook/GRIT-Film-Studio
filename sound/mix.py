#!/usr/bin/env python3
"""GRIT Film Studio: mixes the film's soundtrack, the same on Mac and Windows.

  python mix.py --duration S --bgm STYLE|none --events-json events.json [--voice voice.wav] --out mix.wav

Same inputs and output as the engine's core/audio/mix_master.py, which it replaces in the studio:
- Sound effects are real recordings (SFX Kit, CC0, in sound/sfx) instead of synthesized ones. Each of the engine's
  effect names has 2-3 sounds used in turn, so repeated effects don't sound identical; each sound is placed so its
  hit lands on the event's time, and plays at the kit's own level (as recorded), a little lower while the voice is speaking.
- The music is still the engine's (ENGINE_ROOT/core/audio/synth_audio.py), with a fade in and out, ducked under the voice.
- The master is brought to -14 LUFS (YouTube's level) with a -1.5 dBTP ceiling, as before.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np

SR = 48000
HERE = os.path.dirname(os.path.abspath(__file__))
SFX_DIR = os.path.join(HERE, "sfx")
VOICE_START = 0.25      # the voice starts this far into the film (the studio moves every time by it)
VOICE_GAIN = 0.95
BGM_GAIN = 0.28
DUCK_DB = -9.0
SFX_BOOST_DB = 5.0      # the kit's files already hold its levels; this lifts them to the old effects' loudness


def read_audio(path):
    """Any audio file -> float stereo at 48 kHz (through ffmpeg)."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tmp = tf.name
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", tmp],
                       check=True, stdin=subprocess.DEVNULL)
        with wave.open(tmp, "rb") as w:
            a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32768.0
        return a.reshape(-1, 2)
    finally:
        os.unlink(tmp)


def write_wav(path, a):
    pcm = (np.clip(a, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def speech_envelope(voice, n):
    """0..1: how much the voice is speaking at each sample (smoothed, 120 ms detector, 220 ms release)."""
    env = np.zeros(n)
    if voice is None:
        return env
    level = np.convolve(np.max(np.abs(voice), axis=1), np.ones(int(0.12 * SR)) / int(0.12 * SR), mode="same")
    active = (level > 0.015).astype(np.float64)
    smooth = np.convolve(active, np.ones(int(0.22 * SR)) / int(0.22 * SR), mode="same")
    m = min(len(smooth), n)
    env[:m] = np.clip(smooth[:m] * 1.25, 0, 1)
    return env


class Effects:
    def __init__(self):
        with open(os.path.join(SFX_DIR, "sfx.json"), encoding="utf-8") as f:
            self.kit = json.load(f)
        self.cache, self.used = {}, {}

    def pick(self, name):
        """The next sound for an effect name (each name's sounds are used in turn), or None if unknown."""
        name = (name or "").strip().lower()
        name = self.kit["aliases"].get(name, name)
        ids = self.kit["effects"].get(name)
        if not ids:
            return None
        i = self.used.get(name, 0)
        self.used[name] = i + 1
        sid = ids[i % len(ids)]
        if sid not in self.cache:
            self.cache[sid] = read_audio(os.path.join(SFX_DIR, sid + ".flac"))
        return sid, self.cache[sid], self.kit["sounds"][sid]


def engine_bgm(style, duration):
    root = os.environ.get("ENGINE_ROOT")
    sys.path.insert(0, os.path.join(root, "core", "audio")) if root else None
    from synth_audio import synth_bgm
    return synth_bgm(style, duration)


def engine_sfx(name, seed, pan):
    root = os.environ.get("ENGINE_ROOT")
    sys.path.insert(0, os.path.join(root, "core", "audio")) if root else None
    from synth_audio import synth_sfx
    return synth_sfx(name, seed=seed, pan=pan)


def pan_stereo(a, pan):
    if not pan:
        return a
    ang = (np.clip(pan, -1, 1) + 1) * np.pi / 4
    mono = a.mean(axis=1)
    return np.stack([mono * np.cos(ang) * np.sqrt(2), mono * np.sin(ang) * np.sqrt(2)], axis=-1)


def mix(duration, out, bgm="editorial_pulse", events=None, voice_path=None):
    voice = read_audio(voice_path) if voice_path and os.path.exists(voice_path) else None
    if voice is not None:
        duration = max(duration, VOICE_START + len(voice) / SR + 0.6)
    n = max(1, int(duration * SR))
    master = np.zeros((n, 2))
    placed_voice = None
    if voice is not None:
        placed_voice = np.zeros((n, 2))
        s = int(VOICE_START * SR)
        m = min(len(voice), n - s)
        placed_voice[s:s + m] = voice[:m]
        master += placed_voice * VOICE_GAIN
    speech = speech_envelope(placed_voice, n)

    # 1. music: faded in and out, ducked while the voice speaks
    if bgm and bgm != "none":
        music = np.asarray(engine_bgm(bgm, duration), dtype=np.float64)[:n] * BGM_GAIN
        fin, fout = min(len(music), int(1.0 * SR)), min(len(music), int(2.0 * SR))
        music[:fin] *= np.linspace(0, 1, fin)[:, None]
        music[len(music) - fout:] *= np.linspace(1, 0, fout)[:, None]
        duck = 1.0 - speech[:len(music)] * (1.0 - 10 ** (DUCK_DB / 20.0))
        master[:len(music)] += music * duck[:, None]

    # 2. effects: real recordings, the hit on the event's time
    fx, placed, synth = Effects(), 0, 0
    for i, ev in enumerate(events or []):
        name = ev.get("sfx") or ev.get("type")
        if not name:
            continue
        t, gain, pan = float(ev.get("t", 0)), float(ev.get("gain", 0.72)), float(ev.get("pan", 0) or 0)
        got = fx.pick(name)
        if got:
            sid, clip, info = got
            start = t - float(info["sync"]) if not sid.startswith("riser") else t  # a riser builds from its time
            ti = min(n - 1, max(0, int(t * SR)))
            under = 10 ** (float(info["under_voiceover_db"]) * speech[ti] / 20.0)
            clip = pan_stereo(clip, pan) * gain * 10 ** (SFX_BOOST_DB / 20.0) * under
        else:  # a name the kit doesn't have: the engine's synthesized effect, as before
            start, clip = t, np.asarray(engine_sfx(name, 100 + i * 17, pan), dtype=np.float64) * gain
            synth += 1
        st = int(round(start * SR))
        a, b = max(0, st), min(n, st + len(clip))
        if b > a:
            master[a:b] += clip[a - st:b - st]
            placed += 1

    peak = float(np.max(np.abs(master)))
    if peak > 0.96:
        master *= 0.92 / peak
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        pre = tf.name
    try:
        write_wav(pre, master)
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", pre, "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                        "-ar", str(SR), "-ac", "2", out], check=True, stdin=subprocess.DEVNULL)
    finally:
        os.unlink(pre)
    return {"ok": True, "duration": round(duration, 3), "bgm": bgm, "sfxCount": placed, "synthSfx": synth,
            "hasVoice": voice is not None, "out": out}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--duration", type=float, default=12.0)
    ap.add_argument("--bgm", default="editorial_pulse")
    ap.add_argument("--events-json")
    ap.add_argument("--voice")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    events = []
    if a.events_json:
        if os.path.exists(a.events_json):
            with open(a.events_json, encoding="utf-8") as f:
                d = json.load(f)
        else:
            d = json.loads(a.events_json)
        events = d.get("events", d) if isinstance(d, dict) else d
    print(json.dumps(mix(a.duration, a.out, a.bgm, events, a.voice)))


if __name__ == "__main__":
    main()
