"""GRIT Film Studio: get a creator's own audio ready to build a film on.

  python audio_in.py <input audio> <out dir> [--hint "words that are said"] [--models <folder>]

Writes <out dir>/voice.wav (48 kHz stereo, what the film plays), <out dir>/captions.json and <out dir>/captions.srt,
and prints one line of JSON: {"ok": true, "duration": s, "speech": bool, "words": n, "bpm": n, "transcribed": bool}.

captions.json has the same shape as the engine's recorded voice ("duration", "cues", "words") plus:
  "beats":  beat times in seconds (where a cut lands on the music),
  "accents": the strongest hits (drops, big drum hits),
  "bpm", "rhythm" (0-1, how steady the beat is; no beats are given below 0.25, e.g. a plain voiceover),
  "speech" (true when words are spoken or sung), "engine": "own-audio".
Speech recognition (faster-whisper) is optional: without it the film is cut to the beats and the creator's text.
"""
import argparse
import json
import os
import subprocess
import sys
import wave


def run(cmd):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def to_wav(src, dst, rate, channels):
    r = run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vn", "-ar", str(rate), "-ac", str(channels), "-c:a", "pcm_s16le", dst])
    if r.returncode != 0 or not os.path.exists(dst):
        raise RuntimeError("This file couldn't be read as audio. " + (r.stderr or "").strip()[-300:])


def read_mono(path):
    import numpy as np
    with wave.open(path, "rb") as w:
        sr, n = w.getframerate(), w.getnframes()
        x = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    return x, sr


def find_beats(x, sr):
    """Onset strength (spectral flux) -> tempo (autocorrelation) -> beats that follow the real hits, plus accents."""
    import numpy as np
    hop, win = 256, 1024
    if len(x) < win * 8:
        return [], [], 0, 0.0
    frames = 1 + (len(x) - win) // hop
    idx = np.arange(win)[None, :] + hop * np.arange(frames)[:, None]
    spec = np.log1p(100 * np.abs(np.fft.rfft(x[idx] * np.hanning(win), axis=1)))
    diff = np.maximum(0, np.diff(spec, axis=0))
    low = int(200 * win / sr) + 1  # kick drums and bass: few bins, so they get their own equal share

    def strength(d):
        f = np.concatenate([[0], d.sum(axis=1)])
        k = 32  # remove the slow trend so quiet and loud parts both show their hits
        o = np.maximum(0, f - np.convolve(f, np.ones(k) / k, mode="same"))
        return o / o.max() if o.max() > 0 else o

    bass = strength(diff[:, :low])
    onset = strength(diff) + bass
    if onset.max() <= 0:
        return [], [], 0, 0.0
    onset /= onset.max()
    fps = sr / float(hop)
    centre = win / 2.0 / sr  # a frame's time is the middle of its window

    # tempo: strongest autocorrelation between 70 and 180 BPM (gently favouring ~120), refined between frames
    ac = np.correlate(onset, onset, mode="full")[len(onset) - 1:]
    lo, hi = int(fps * 60 / 180), int(fps * 60 / 70) + 1
    if hi + 1 >= len(ac) or lo < 2:
        return [], [], 0, 0.0
    # how steady the rhythm is (0..1): music with a beat scores high, speech or ambience low
    full = np.concatenate([[0], diff.sum(axis=1)])
    full = full - full.mean()
    fac = np.correlate(full, full, mode="full")[len(full) - 1:]
    steady = float(np.max(fac[lo:hi]) / fac[0]) if fac[0] > 0 else 0.0
    if steady < 0.25:
        return [], [], 0, round(steady, 2)
    cand = np.arange(lo, hi)
    weight = np.exp(-0.5 * (np.log2((60.0 * fps / cand) / 120.0) / 0.9) ** 2)
    i = int(cand[np.argmax(ac[lo:hi] * weight)])
    y0, y1, y2 = ac[i - 1], ac[i], ac[i + 1]
    den = y0 - 2 * y1 + y2
    period = i + (0.5 * (y0 - y2) / den if den else 0.0)  # in frames
    bpm = 60.0 * fps / period

    # beats: start where the kick/bass hits line up best on the grid, step one period at a time,
    # and lock each beat onto the hit near it (so a drifting or live tempo is followed)
    score = lambda p: sum(bass[int(round(q))] + 0.5 * onset[int(round(q))] for q in np.arange(p, len(onset) - 1, period))
    pos = float(max(range(int(period)), key=score))
    beats, snap = [], max(1, int(period / 4))
    while pos < len(onset):
        c = int(round(pos))
        a, z = max(0, c - snap), min(len(onset), c + snap + 1)
        j = a + int(np.argmax(onset[a:z]))
        hit = j if onset[j] > 0.1 else c
        beats.append(hit / fps + centre)
        pos = hit + period

    # accents: the strongest hits, at least half a second apart
    accents, thr = [], max(0.35, float(np.percentile(onset, 98)))
    for j in np.argsort(onset)[::-1]:
        if onset[j] < thr or len(accents) >= 40:
            break
        if all(abs(j / fps + centre - t) >= 0.5 for t in accents):
            accents.append(j / fps + centre)
    return [round(t, 3) for t in beats], sorted(round(t, 3) for t in accents), round(bpm), round(steady, 2)


def transcribe(samples, hint, models):
    """Word-timed transcript with faster-whisper, or None when it isn't installed or fails."""
    try:
        from faster_whisper import WhisperModel
    except Exception:  # noqa: BLE001
        return None
    model = WhisperModel(os.environ.get("FILM_STUDIO_WHISPER", "base"), device="cpu", compute_type="int8", download_root=models)
    # the samples are passed already decoded (16 kHz mono), so faster-whisper never needs its own audio decoder
    segs, info = model.transcribe(samples, word_timestamps=True, vad_filter=True, initial_prompt=(hint or None) and hint[:800])
    words = []
    for s in segs:
        if getattr(s, "no_speech_prob", 0) > 0.8:
            continue
        for w in s.words or []:
            t = (w.word or "").strip()
            if t:
                words.append({"text": t, "start": round(float(w.start), 3), "end": round(float(w.end), 3)})
    return {"words": words, "language": getattr(info, "language", "")}


def group(words, max_words=7):
    cues, buf = [], []
    for w in words:
        buf.append(w)
        punct = w["text"].endswith((".", "!", "?", ",", ";", ":"))
        gap = False
        if len(buf) >= 2 and buf[-1]["start"] - buf[-2]["end"] > 0.6:  # a pause starts a new line
            buf.pop()
            gap = True
        if gap or len(buf) >= max_words or (punct and len(buf) >= 3):
            if buf:
                cues.append({"text": " ".join(x["text"] for x in buf), "start": buf[0]["start"], "end": buf[-1]["end"]})
            buf = [w] if gap else []
    if buf:
        cues.append({"text": " ".join(x["text"] for x in buf), "start": buf[0]["start"], "end": buf[-1]["end"]})
    return cues


def srt_time(sec):
    ms = max(0, int(round(sec * 1000)))
    return "%02d:%02d:%02d,%03d" % (ms // 3600000, ms % 3600000 // 60000, ms % 60000 // 1000, ms % 1000)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--hint", default="")
    ap.add_argument("--models", default=None)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    voice = os.path.join(a.out, "voice.wav")
    mono = os.path.join(a.out, "audio-16k.wav")
    to_wav(a.src, voice, 48000, 2)
    to_wav(a.src, mono, 16000, 1)
    x, sr = read_mono(mono)
    duration = round(len(x) / float(sr), 3)
    if duration < 1:
        raise RuntimeError("The audio is shorter than a second.")
    beats, accents, bpm, steady = find_beats(x, sr)
    tr, note = None, ""
    try:
        tr = transcribe(x, a.hint, a.models)
    except Exception as e:  # noqa: BLE001
        note = "Speech recognition didn't work (%s), so the film follows the beats and your text." % str(e)[:200]
    words = (tr or {}).get("words") or []
    speech = len(words) >= max(3, duration / 10.0)  # a few stray words over music isn't speech
    cues = group(words) if speech else []
    data = {"engine": "own-audio", "duration": duration, "speech": speech, "cues": cues, "words": words if speech else [],
            "beats": beats, "accents": accents, "bpm": bpm, "rhythm": steady, "language": (tr or {}).get("language", "")}
    with open(os.path.join(a.out, "captions.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    with open(os.path.join(a.out, "captions.srt"), "w", encoding="utf-8") as f:
        f.write("\n".join("%d\n%s --> %s\n%s\n" % (i, srt_time(c["start"]), srt_time(c["end"]), c["text"]) for i, c in enumerate(cues, 1)))
    os.remove(mono)
    print(json.dumps({"ok": True, "duration": duration, "speech": speech, "words": len(words), "bpm": bpm,
                      "transcribed": tr is not None, "note": note}))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(e)[-800:]}))
        sys.exit(1)
