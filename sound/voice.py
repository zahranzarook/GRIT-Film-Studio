#!/usr/bin/env python3
"""GRIT Film Studio: records the narration, the same on Mac and Windows.

  python voice.py --script-file narration.txt --voice VOICE --out-wav voice.wav --out-json captions.json [--out-srt captions.srt]
                  [--rate +0%] [--models DIR]

VOICE is "kokoro:<name>" (Kokoro, runs on this computer, no internet needed once installed) or an edge-tts voice
such as "en-US-ChristopherNeural" (Microsoft's online voices). If the chosen voice can't be used, the other kind is
tried, then the computer's own voice (macOS `say`, Windows speech). Every voice gets the same polish (rumble cut,
softer "s" sounds, gentle compression) and the same loudness, so the music and effects sit the same under any voice.

Prints one JSON line: {"ok": true, "engine": "kokoro|edge-tts|system", "voice": ..., "duration": ..., "cues": n, "note": ...}
captions.json holds {"engine", "voice", "duration", "cues": [{start, end, text, words}], "words": [...]}, as the engine's
tts_align.py does, so the rest of the studio reads it unchanged.
"""

import argparse
import asyncio
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import wave

SR = 48000
# Every voice is cleaned and brought to the same loudness before mixing (-18 LUFS leaves room for music and effects).
POLISH = ("highpass=f=75,deesser=i=0.35,"
          "acompressor=threshold=-20dB:ratio=2.5:attack=6:release=120:makeup=1.5,"
          "equalizer=f=3200:t=q:w=1.2:g=1.5,"
          "loudnorm=I=-18:TP=-2:LRA=7")
KOKORO_MODEL, KOKORO_VOICES = "kokoro-v1.0.onnx", "voices-v1.0.bin"
# If a Kokoro voice can't be used, an online voice of the same kind is used instead (and the other way round).
KOKORO_TO_EDGE = {"a": {"f": "en-US-AriaNeural", "m": "en-US-ChristopherNeural"},
                  "b": {"f": "en-GB-SoniaNeural", "m": "en-GB-RyanNeural"}}
EDGE_FEMALE = ("Aria", "Jenny", "Sonia", "Neerja", "Natasha", "Libby", "Michelle", "Emma", "Ava")


def ff(args, **kw):
    subprocess.run(["ffmpeg", "-v", "error", "-y"] + args, check=True, stdin=subprocess.DEVNULL, **kw)


def duration_of(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def finish(raw, out_wav):
    """Any audio file -> polished 48 kHz stereo WAV."""
    os.makedirs(os.path.dirname(os.path.abspath(out_wav)), exist_ok=True)
    ff(["-i", raw, "-af", POLISH, "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", out_wav])


# ---------------------------------------------------------------- text and timings

ABBR = re.compile(r"\b(Mr|Mrs|Ms|Dr|Prof|St|vs|etc|e\.g|i\.e|U\.S|No)\.$", re.I)


def sentences(text):
    """Sentences with the pause after each: a longer one at a paragraph break."""
    out = []
    for para in re.split(r"\n\s*\n", text.strip()):
        para = " ".join(para.split())
        parts, buf = re.split(r"(?<=[.!?…])\s+", para), ""
        for p in parts:
            buf = (buf + " " + p).strip()
            if ABBR.search(buf):
                continue
            out.append([buf, 0.28])
            buf = ""
        if buf:
            out.append([buf, 0.28])
        if out:
            out[-1][1] = 0.55
    return [(s, gap) for s, gap in out if re.search(r"\w", s)]


def spread_words(text, start, end):
    """Word timings inside one spoken stretch, by length (a word's letters plus a little for punctuation)."""
    ws = text.split()
    weights = [len(re.sub(r"\W", "", w)) + 1 + (2 if re.search(r"[,;:]$", w) else 0) for w in ws]
    total, t, out = float(sum(weights) or 1), start, []
    for w, k in zip(ws, weights):
        d = (end - start) * k / total
        out.append({"text": w, "start": round(t, 3), "end": round(t + d, 3)})
        t += d
    return out


def group_words(words, max_words=7):
    """Caption cues of up to 7 words, broken at punctuation (as the engine does)."""
    cues, buf = [], []
    for w in words:
        buf.append(w)
        if len(buf) >= max_words or (w["text"].endswith((".", "!", "?", ",", ";", ":")) and len(buf) >= 3):
            cues.append(buf)
            buf = []
    if buf:
        cues.append(buf)
    return [{"start": c[0]["start"], "end": max(c[-1]["end"], round(c[0]["start"] + 0.45, 3)),
             "text": " ".join(x["text"] for x in c), "words": c} for c in cues]


def write_wav(path, samples, rate):
    import numpy as np
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def rate_to_speed(rate):
    m = re.match(r"^([+-]\d+)%$", (rate or "").strip())
    return max(0.7, min(1.4, 1 + int(m.group(1)) / 100.0)) if m else 1.0


# ---------------------------------------------------------------- the voices

def kokoro(text, name, rate, models, tmp):
    """Kokoro-82M (Apache-2.0) through ONNX Runtime: each sentence is spoken on its own, trimmed and joined with a
    natural pause, so its start and end are known exactly; the words are spread inside it."""
    import numpy as np
    from kokoro_onnx import Kokoro
    model, voices = os.path.join(models, KOKORO_MODEL), os.path.join(models, KOKORO_VOICES)
    if not (os.path.exists(model) and os.path.exists(voices)):
        raise RuntimeError("the studio voice isn't installed")
    k = Kokoro(model, voices)
    if name not in k.get_voices():
        raise RuntimeError("unknown studio voice " + name)
    lang = "en-gb" if name.startswith("b") else "en-us"
    speed = rate_to_speed(rate)
    pieces, words, t, rate_hz = [], [], 0.0, 24000
    for sent, gap in sentences(text):
        audio, rate_hz = k.create(sent, voice=name, speed=speed, lang=lang)
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        loud = np.nonzero(np.abs(audio) > max(0.01, float(np.abs(audio).max()) * 0.02))[0]
        if len(loud):  # trim the model's own silence, keep 40 ms either side
            pad = int(0.04 * rate_hz)
            audio = audio[max(0, loud[0] - pad): loud[-1] + pad]
        if not len(audio):
            continue
        d = len(audio) / float(rate_hz)
        words += spread_words(sent, t + 0.04, t + d - 0.04)
        pieces += [audio, np.zeros(int(gap * rate_hz), dtype=np.float32)]
        t += d + gap
    if not pieces:
        raise RuntimeError("nothing to say")
    raw = os.path.join(tmp, "kokoro.wav")
    write_wav(raw, np.concatenate(pieces[:-1]), rate_hz)  # no pause after the last sentence
    return raw, words


def edge(text, name, rate, tmp):
    """Microsoft's online voices (edge-tts), with the word timings they report."""
    import edge_tts

    async def go(path):
        c = edge_tts.Communicate(text, voice=name, rate=rate, boundary="WordBoundary")
        words = []
        with open(path, "wb") as f:
            async for ch in c.stream():
                if ch.get("type") == "audio":
                    f.write(ch["data"])
                elif ch.get("type") == "WordBoundary":
                    s = ch["offset"] / 1e7
                    words.append({"text": ch["text"], "start": round(s, 3), "end": round(s + ch["duration"] / 1e7, 3)})
        return words

    raw = os.path.join(tmp, "edge.mp3")
    words = asyncio.run(go(raw))
    if os.path.getsize(raw) < 512:
        raise RuntimeError("no audio came back")
    return raw, words


def system_voice(text, female, tmp):
    """The computer's own voice: macOS `say`, or Windows' built-in speech (System.Speech)."""
    if platform.system() == "Darwin" and shutil.which("say"):
        raw = os.path.join(tmp, "say.aiff")
        subprocess.run(["say", "-v", "Samantha" if female else "Daniel", "-o", raw, text], check=True)
    elif platform.system() == "Windows":
        raw, src = os.path.join(tmp, "sapi.wav"), os.path.join(tmp, "say.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write(text)
        ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "try { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::%s) } catch {}; "
              "$s.SetOutputToWaveFile($env:GRIT_OUT); $s.Speak([IO.File]::ReadAllText($env:GRIT_IN)); $s.Dispose()"
              % ("Female" if female else "Male"))
        env = dict(os.environ, GRIT_OUT=raw, GRIT_IN=src)
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], check=True, env=env,
                       stdin=subprocess.DEVNULL, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        raise RuntimeError("no voice on this computer")
    return raw, None  # timings are spread over the sentences once the length is known


def system_timings(text, dur):
    ss = sentences(text)
    total = float(sum(len(s) for s, _ in ss) or 1)
    words, t, usable = [], 0.1, max(1.0, dur - 0.2)
    for s, _ in ss:
        d = usable * len(s) / total
        words += spread_words(s, t, t + d - 0.05)
        t += d
    return words


# ---------------------------------------------------------------- main

def record(text, voice, rate, models, out_wav):
    is_k = voice.startswith("kokoro:")
    kname = voice.split(":", 1)[1] if is_k else ""
    female = (kname[1:2] == "f") if is_k else any(n in voice for n in EDGE_FEMALE)
    backup_edge = KOKORO_TO_EDGE.get(kname[:1], KOKORO_TO_EDGE["a"])["f" if female else "m"] if is_k else voice
    backup_k = ("kokoro", ("bf_emma" if female else "bm_george") if "en-GB" in voice else ("af_heart" if female else "am_michael"))
    tries = ([("kokoro", kname), ("edge-tts", backup_edge)] if is_k else [("edge-tts", voice), backup_k]) + [("system", "")]
    notes = []
    with tempfile.TemporaryDirectory() as tmp:
        for engine, name in tries:
            try:
                if engine == "kokoro":
                    raw, words = kokoro(text, name, rate, models, tmp)
                elif engine == "edge-tts":
                    raw, words = edge(text, name, rate, tmp)
                else:
                    raw, words = system_voice(text, female, tmp)
                finish(raw, out_wav)
                dur = duration_of(out_wav)
                if words is None:
                    words = system_timings(text, dur)
                return {"engine": engine, "voice": name or "system", "duration": round(dur, 3), "words": words,
                        "note": "; ".join(notes)}
            except Exception as e:  # try the next voice
                notes.append("%s couldn't be used (%s)" % ({"kokoro": "The studio voice", "edge-tts": "The online voice",
                                                            "system": "The computer's voice"}[engine], str(e)[:160]))
    raise RuntimeError("; ".join(notes))


def srt_time(s):
    ms = max(0, int(round(s * 1000)))
    return "%02d:%02d:%02d,%03d" % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--script-file")
    ap.add_argument("--text")
    ap.add_argument("--voice", default="en-US-ChristopherNeural")
    ap.add_argument("--rate", default="+0%")
    ap.add_argument("--models", default=os.path.join(os.path.expanduser("~"), ".grit-film-studio", "tools", "kokoro"))
    ap.add_argument("--out-wav", required=True)
    ap.add_argument("--out-json")
    ap.add_argument("--out-srt")
    a = ap.parse_args()
    text = a.text or ""
    if a.script_file:
        with open(a.script_file, encoding="utf-8") as f:
            text = f.read()
    text = text.strip()
    if not text:
        print(json.dumps({"ok": False, "error": "The narration is empty."}))
        return 1
    try:
        r = record(text, a.voice, a.rate, a.models, a.out_wav)
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)[-1200:]}))
        return 1
    cues = group_words(r["words"])
    cap = {"engine": r["engine"], "voice": r["voice"], "duration": r["duration"], "cues": cues, "words": r["words"]}
    if a.out_json:
        with open(a.out_json, "w", encoding="utf-8") as f:
            json.dump(cap, f, indent=1, ensure_ascii=False)
    if a.out_srt:
        with open(a.out_srt, "w", encoding="utf-8") as f:
            f.write("\n".join("%d\n%s --> %s\n%s\n" % (i, srt_time(c["start"]), srt_time(c["end"]), c["text"])
                              for i, c in enumerate(cues, 1)))
    print(json.dumps({"ok": True, "engine": r["engine"], "voice": r["voice"], "duration": r["duration"],
                      "cues": len(cues), "note": r["note"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
