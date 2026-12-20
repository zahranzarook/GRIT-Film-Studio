// GRIT Film Studio: runs the engine's technical steps itself, so the AI only writes the creative files.
// Run with node from anywhere; ENGINE_ROOT points at the explainer-video engine. The voice and the mix come from the
// studio's own sound/voice.py and sound/mix.py (real sound effects, the studio voice), not the engine's scripts.
//   node engine_run.mjs check <index.html> <aspect>
//      -> {"passed": bool, "issues": [...]}
//   node engine_run.mjs frames <index.html> <aspect> <out-dir> [step-seconds]
//      -> {"ok": true, "duration": ..., "times": [...]}  (small screenshots, one every step seconds,
//      for the studio's variety check)
//   node engine_run.mjs film <index.html> <aspect> <out.mp4> <poster.webp> <voice.wav|-> <voice-name> [bgm]
//      -> {"ok": true, "duration": ...}   (uses the studio's recorded voice, so the chosen voice is the one you hear;
//      bgm "none" when the creator's own audio is the soundtrack, so no music is added under it)
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { pathToFileURL, fileURLToPath } from "node:url";

const ROOT = process.env.ENGINE_ROOT;
if (!ROOT) { console.error("ENGINE_ROOT is not set"); process.exit(2); }
const SOUND = path.join(path.dirname(fileURLToPath(import.meta.url)), "sound");  // the studio's own voice and mixer
const mod = (p) => import(pathToFileURL(path.join(ROOT, p)).href);
const { startStaticServer, REPO_ROOT, resolvePythonBin } = await mod("core/render/server.mjs");
const { launchHeadlessBrowser, resolveTargetUrl } = await mod("core/render/browser.mjs");
const { runReadcheck } = await mod("core/render/readcheck.mjs");
const { renderExplainer } = await mod("core/render/render-video.mjs");

const [cmd, target, aspect = "9:16", ...rest] = process.argv.slice(2);

async function check() {
  const rep = await runReadcheck({ target, aspects: [aspect], samples: 6 });
  const a = (rep.aspects && rep.aspects[aspect]) || {};
  return { passed: !!rep.passed, issues: a.issues || [] };
}

async function frames() {
  const [outDir, stepArg] = rest;
  const step = Number(stepArg) || 1;
  fs.mkdirSync(outDir, { recursive: true });
  const [w, h] = aspect === "16:9" ? [1920, 1080] : aspect === "1:1" ? [1080, 1080] : [1080, 1920];
  const browser = await launchHeadlessBrowser();
  try {
    const resolved = resolveTargetUrl(target, "", REPO_ROOT);
    const srv = await startStaticServer({ rootDir: REPO_ROOT, extraMount: resolved.extraMount });
    try {
      const ctx = await browser.newContext({ viewport: { width: w, height: h } });
      const page = await ctx.newPage();
      const extraQ = resolved.extraQuery ? `&${resolved.extraQuery}` : "";
      await page.goto(`${srv.baseUrl}${resolved.urlPath}?aspect=${encodeURIComponent(aspect)}&capture=1${extraQ}`, { waitUntil: "networkidle" });
      await page.waitForFunction(() => window.READY === true && typeof window.seekTo === "function", null, { timeout: 15000 });
      const duration = await page.evaluate(() => window.DUR || (window.EXPLAINER_META && window.EXPLAINER_META.duration) || 12);
      const times = [];
      for (let t = 0.5; t < duration; t += step) times.push(Math.round(t * 100) / 100);
      for (let i = 0; i < times.length; i++) {
        await page.evaluate((sec) => window.seekTo(sec), times[i]);
        await page.screenshot({ path: path.join(outDir, `f${String(i).padStart(4, "0")}.jpg`), type: "jpeg", quality: 40 });
      }
      await ctx.close();
      return { ok: true, duration, times };
    } finally {
      await srv.close();
    }
  } finally {
    await browser.close();
  }
}

async function film() {
  const [outMp4, outPoster, voiceIn, voiceName, bgmOverride] = rest;
  const browser = await launchHeadlessBrowser();
  try {
    const resolved = resolveTargetUrl(target, "", REPO_ROOT);
    const srv = await startStaticServer({ rootDir: REPO_ROOT, extraMount: resolved.extraMount });
    let meta;
    try {
      const ctx = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
      const page = await ctx.newPage();
      const errors = [];
      page.on("pageerror", (e) => errors.push(String(e.message || e)));
      const extraQ = resolved.extraQuery ? `&${resolved.extraQuery}` : "";
      await page.goto(`${srv.baseUrl}${resolved.urlPath}?aspect=${encodeURIComponent(aspect)}&capture=1${extraQ}`, { waitUntil: "networkidle" });
      try {
        await page.waitForFunction(() => window.READY === true, null, { timeout: 15000 });
      } catch (e) {
        throw new Error("The scene never became ready (window.READY). " + (errors.length ? "Page errors: " + errors.join(" | ") : ""));
      }
      meta = await page.evaluate(() => ({
        ...(window.EXPLAINER_META || {}),
        duration: window.DUR || (window.EXPLAINER_META && window.EXPLAINER_META.duration) || 12,
        events: window.EV || (window.EXPLAINER_META && window.EXPLAINER_META.events) || [],
      }));
      await ctx.close();
    } finally {
      await srv.close();
    }
    const work = fs.mkdtempSync(path.join(os.tmpdir(), "grit-film-"));
    try {
      let voiceWav = voiceIn && voiceIn !== "-" && fs.existsSync(voiceIn) ? voiceIn : null;
      if (!voiceWav && meta.narration) {           // no recorded voice yet: record it with the chosen voice
        voiceWav = path.join(work, "voice.wav");
        const args = [path.join(SOUND, "voice.py"), "--text", meta.narration, "--out-wav", voiceWav];
        if (voiceName) args.push("--voice", voiceName);
        execFileSync(resolvePythonBin(), args, { stdio: "pipe" });
      }
      const mixWav = path.join(work, "mix.wav");
      const eventsPath = path.join(work, "events.json");
      fs.writeFileSync(eventsPath, JSON.stringify(meta.events || []));
      const mixArgs = [path.join(SOUND, "mix.py"), "--duration", String(meta.duration),
        "--bgm", bgmOverride || meta.bgm || "editorial_pulse", "--events-json", eventsPath, "--out", mixWav];
      if (voiceWav && fs.existsSync(voiceWav)) mixArgs.push("--voice", voiceWav);
      execFileSync(resolvePythonBin(), mixArgs, { stdio: "pipe" });
      const t0 = Date.now();
      let parts = 1;
      try {
        parts = await renderInParts({ browser, outMp4, outPoster, mixWav, duration: meta.duration, work });
      } catch (e) {  // a scene that can't be rendered in parts is rendered in one go, as before
        console.error("parallel render failed, rendering in one go: " + (e && e.message));
        await renderExplainer({ target, aspect, fps: FPS, duration: meta.duration, outMp4, outPoster, audioPath: mixWav, browserInstance: browser });
        parts = 1;
      }
      return { ok: true, duration: meta.duration, parts, renderSeconds: Math.round((Date.now() - t0) / 1000) };
    } finally {
      fs.rmSync(work, { recursive: true, force: true });
    }
  } finally {
    await browser.close();
  }
}

// The film is rendered in a few slices at once (each in its own browser tab, every frame a function of t, so a slice
// can start anywhere), then the slices are joined without re-encoding and the soundtrack is added. This makes the
// render several times faster on a multi-core computer. GRIT_RENDER_PARTS=1 renders in one go.
const FPS = 30;
async function renderInParts({ browser, outMp4, outPoster, mixWav, duration, work }) {
  const total = Math.max(1, Math.round(duration * FPS));
  const cores = os.cpus().length || 2;
  const want = Number(process.env.GRIT_RENDER_PARTS) || Math.max(1, Math.min(4, Math.floor(cores / 2)));
  const parts = Math.max(1, Math.min(want, Math.floor(total / (FPS * 4))));  // slices of at least 4 seconds
  if (parts === 1) {
    await renderExplainer({ target, aspect, fps: FPS, duration, outMp4, outPoster, audioPath: mixWav, browserInstance: browser });
    return 1;
  }
  const bounds = Array.from({ length: parts + 1 }, (_, i) => Math.round((total * i) / parts));
  const files = bounds.slice(0, -1).map((_, i) => path.join(work, `part${i}.mp4`));
  const done = await Promise.allSettled(files.map((f, i) => renderExplainer({
    target, aspect, fps: FPS, startTime: bounds[i] / FPS, duration: (bounds[i + 1] - bounds[i]) / FPS,
    outMp4: f, outPoster: i === 0 ? outPoster : null, browserInstance: browser,
  })));
  const bad = done.find((r) => r.status === "rejected");
  if (bad) throw bad.reason;
  const list = path.join(work, "parts.txt");
  fs.writeFileSync(list, files.map((f) => `file '${f.replace(/\\/g, "/").replace(/'/g, "'\\''")}'`).join("\n"));
  execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", list, "-i", mixWav,
    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
    path.resolve(outMp4)], { stdio: "pipe" });
  return parts;
}

try {
  const out = cmd === "check" ? await check() : cmd === "film" ? await film() : cmd === "frames" ? await frames() : null;
  if (!out) { console.error("unknown command"); process.exit(2); }
  console.log(JSON.stringify(out));
  process.exit(0);
} catch (e) {
  const msg = (e && (e.stderr ? String(e.stderr) : "") || "") + (e && e.message ? e.message : String(e));
  console.log(JSON.stringify({ ok: false, passed: false, error: msg.slice(-1500) }));
  process.exit(1);
}
