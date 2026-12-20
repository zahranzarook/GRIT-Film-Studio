// GRIT Film Studio: runs the engine's technical steps itself, so the AI only writes the creative files.
// Run with node from anywhere; ENGINE_ROOT points at the explainer-video engine. The voice and the mix come from the
// studio's own sound/voice.py and sound/mix.py (real sound effects, the studio voice), not the engine's scripts.
//   node engine_run.mjs check <index.html> <aspect>
//      -> {"passed": bool, "issues": [...]}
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
      await renderExplainer({ target, aspect, fps: 30, duration: meta.duration, outMp4, outPoster, audioPath: mixWav, browserInstance: browser });
      return { ok: true, duration: meta.duration };
    } finally {
      fs.rmSync(work, { recursive: true, force: true });
    }
  } finally {
    await browser.close();
  }
}

try {
  const out = cmd === "check" ? await check() : cmd === "film" ? await film() : null;
  if (!out) { console.error("unknown command"); process.exit(2); }
  console.log(JSON.stringify(out));
  process.exit(0);
} catch (e) {
  const msg = (e && (e.stderr ? String(e.stderr) : "") || "") + (e && e.message ? e.message : String(e));
  console.log(JSON.stringify({ ok: false, passed: false, error: msg.slice(-1500) }));
  process.exit(1);
}
