// GRIT Film Studio UI
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// Mac or Windows: the same studio, with the words for each
const WIN = /Windows/.test(navigator.userAgent), PC = WIN ? "PC" : "Mac";
let S = { styles: [], groups: {}, voices: [], settings: {}, group: "", q: "", picked: null, polling: {}, unlock: null };

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || "Request failed (" + r.status + ")");
  return j;
}
function toast(m) { const t = $("#toast"); t.textContent = m; t.hidden = false; clearTimeout(t._h); t._h = setTimeout(() => t.hidden = true, 3500); }
function tab(name) { $$("nav button").forEach(b => b.classList.toggle("on", b.dataset.tab === name)); $$(".tab").forEach(t => t.classList.toggle("on", t.id === name)); if (name === "library") loadLibrary(); if (name === "settings") loadSettings(); if (name === "usage") loadUsage(); if (name === "start") loadStart(); }
function openSheet(html) { $("#sheetBody").innerHTML = html; $("#sheet").hidden = false; }
function closeSheet() { $("#sheet").hidden = true; $("#sheetBody").innerHTML = ""; }

// ---------------- gallery
function renderGallery() {
  const g = $("#groups");
  const nFree = S.styles.filter(s => !s.locked).length, anyLocked = nFree < S.styles.length;
  if (!anyLocked && S.group === "free") S.group = "";
  g.innerHTML = [["", `All ${S.styles.length}`], ...(anyLocked ? [["free", `Free · ${nFree}`]] : []), ...Object.entries(S.groups).map(([k, v]) => [k, `${v} · ${S.styles.filter(s => s.group === k).length}`])]
    .map(([k, v]) => `<button class="chip ${S.group === k ? "on" : ""}" data-g="${k}">${esc(v)}</button>`).join("");
  const q = S.q.toLowerCase();
  const list = S.styles.filter(s => (!S.group || s.group === S.group || (S.group === "free" && !s.locked)) &&
    (!q || (s.name + " " + s.tagline + " " + s.bestFor.join(" ") + " " + s.groupName + " " + s.tech.join(" ")).toLowerCase().includes(q)));
  $("#grid").innerHTML = list.map(s => `
    <div class="card${s.locked ? " locked" : ""}" data-style="${s.id}">
      <div class="cimg"><img loading="lazy" src="/docs/cards/${s.id}.webp" alt="">${s.locked ? `<span class="lock">${LOCK} Unlock</span>` : anyLocked ? `<span class="free">Free</span>` : ""}</div>
      <div class="meta"><div class="grp">${esc(s.groupName)}</div><h3>${esc(s.name)}</h3><p>${esc(s.bestFor.slice(0, 3).join(" · ") || s.tagline)}</p>
      <div class="sw">${s.palette.map(c => `<i style="background:${c}"></i>`).join("")}</div></div>
    </div>`).join("") || (S.styles.length ? `<div class="empty">No styles match "${esc(S.q)}".</div>`
      : `<div class="empty">The 132 video styles aren't installed yet.<div class="row" style="justify-content:center"><button class="btn" onclick="tab('start')">Install the styles</button></div></div>`);
}
function styleSheet(id) {
  const s = S.styles.find(x => x.id === id);
  if (s.locked) return unlockSheet(s);
  openSheet(`
    <div class="split">
      <div><iframe class="preview" src="/styles/${s.id}/demo/index.html?hud=0" title="Live preview"></iframe>
        <div class="row"><span class="muted">Live demo of this style. Your film gets new scenes for your script.</span></div></div>
      <div><div class="grp muted">${esc(s.groupName)}</div><h2>${esc(s.name)}</h2><p class="muted">${esc(s.tagline)}</p>
        <p><b>Best for</b><br>${esc(s.bestFor.join(" · "))}</p>
        <p class="muted">${esc(s.tech.join(" · "))}</p>
        <div class="sw">${s.palette.map(c => `<i style="background:${c};width:22px;height:22px"></i>`).join("")}</div>
        <div class="row" style="margin-top:20px"><button class="btn" data-use="${s.id}">Use this style</button></div></div>
    </div>`);
}

// ---------------- new video
function newVideo(styleId) {
  const s = S.settings, st = S.styles.find(x => x.id === (styleId || S.picked));
  S.picked = st ? st.id : null;
  openSheet(`
    <h2>New video</h2>
    <div class="split">
      <div>
        <label>Title <input id="nTitle" type="text" placeholder="e.g. The man who sold the Eiffel Tower"></label>
        <label>What it says
          <div class="seg" id="mode"><button class="on" data-m="script">I have a script</button><button data-m="topic">Just a topic</button><button data-m="audio">My own audio</button></div>
        </label>
        <div id="audioBox" hidden>
          <div class="row"><button class="btn ghost" id="pickAudio">Choose audio file</button><span class="muted" id="audioName">Your voiceover, a song or a video's sound. MP3, WAV, M4A, MP4…</span></div>
          <input id="audioFile" type="file" accept="audio/*,video/mp4,video/quicktime,.mp3,.wav,.m4a,.aac,.flac,.ogg,.mp4,.mov" hidden>
          <p class="muted" style="font-size:13px">The film is built to your audio: cuts land on the words and the beat. No AI voice is added.</p>
        </div>
        <textarea id="nScript" placeholder="Paste the narration. Your words are used as they are."></textarea>
        <input id="nTopic" type="text" placeholder="e.g. Why we procrastinate, and the 2-minute rule that fixes it" hidden>
        <label>Brief for the AI (optional) <textarea id="nNotes" style="min-height:80px" placeholder="How it should look and move, e.g. a cut every second, fast zoom-ins, hold on the logo at the end, playful, use my channel colours. Leave empty for a Reels pace (a cut every 2–3 seconds)."></textarea></label>
      </div>
      <div>
        <label>Style</label>
        <div class="picked" id="pickedBox">${st ? `<img src="/docs/cards/${st.id}.webp"><div><b>${esc(st.name)}</b><br><span class="muted">${esc(st.groupName)}</span></div>` : `<span class="muted">No style yet.</span>`}</div>
        <div class="row"><button class="btn ghost" id="choose">${st ? "Change style" : "Choose a style"}</button></div>
        <label>Format <div class="seg" id="aspect"><button data-a="9:16">Vertical 9:16</button><button data-a="16:9">Horizontal 16:9</button></div></label>
        <label id="voiceRow">Voice <select id="nVoice">${S.voices.map(([v, n]) => `<option value="${v}" ${v === s.voice ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label>
        <label id="lengthRow">Length (seconds) <input id="nSeconds" type="number" min="15" max="600" step="5" value="${s.seconds}"></label>
        <label>Mode <div class="seg" id="quality"><button class="on" data-q="quick">Social · quick</button><button data-q="director">Director · best</button></div></label>
        <p class="muted" style="font-size:13px" id="qualityNote"></p>
        <div class="row"><button class="btn" id="make">Make video</button></div>
      </div>
    </div>`);
  let mode = "script", aspect = s.aspect, audio = null, quality = "quick";
  const QNOTE = {
    quick: "Made for Reels, Shorts and TikTok: fast cuts, ready in about 15–20 minutes. The studio checks every frame and the AI fixes everything in one pass. You can keep using the app.",
    director: "The AI takes its time: it reads the full director's playbook, thinks harder and watches and refines the film twice. Best for 2–3 minute films. ⚠ Can take up to an hour. You can keep using the app.",
  };
  const setQuality = q => { quality = q; $$("#quality button").forEach(b => b.classList.toggle("on", b.dataset.q === q)); $("#qualityNote").textContent = QNOTE[q]; };
  setQuality("quick");
  $$("#quality button").forEach(b => b.onclick = () => setQuality(b.dataset.q));
  const setAspect = a => { aspect = a; $$("#aspect button").forEach(b => b.classList.toggle("on", b.dataset.a === a)); };
  setAspect(aspect);
  $$("#aspect button").forEach(b => b.onclick = () => setAspect(b.dataset.a));
  $$("#mode button").forEach(b => b.onclick = () => { mode = b.dataset.m; $$("#mode button").forEach(x => x.classList.toggle("on", x === b)); $("#nScript").hidden = mode === "topic"; $("#nTopic").hidden = mode !== "topic";
    $("#audioBox").hidden = mode !== "audio"; $("#voiceRow").hidden = $("#lengthRow").hidden = mode === "audio";
    $("#nScript").placeholder = mode === "audio" ? "Optional: the words in your audio (sharper captions), or the words to show on screen if it's music."
      : "Paste the narration. Your words are used as they are."; });
  $("#pickAudio").onclick = () => $("#audioFile").click();
  $("#audioFile").onchange = async () => {
    const f = $("#audioFile").files[0];
    if (!f) return;
    audio = null; $("#audioName").textContent = "Adding " + f.name + "…"; $("#make").disabled = true;
    try {
      const r = await fetch("/api/audio?name=" + encodeURIComponent(f.name), { method: "POST", body: f });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || "Couldn't add the file.");
      audio = d; $("#audioName").textContent = d.name + (d.duration ? " · " + mmss(Math.round(d.duration)) : "");
    } catch (e) { $("#audioName").textContent = "Choose an audio file."; toast(e.message); }
    $("#make").disabled = false; $("#audioFile").value = "";
  };
  $("#choose").onclick = () => { closeSheet(); tab("gallery"); toast("Pick a style, then press “Use this style”."); };
  $("#make").onclick = async () => {
    if (!S.picked) return toast("Choose a style first.");
    if (mode === "audio" && !audio) return toast("Choose your audio file first.");
    const body = { title: $("#nTitle").value, style: S.picked, aspect, voice: $("#nVoice").value, seconds: +$("#nSeconds").value,
      notes: $("#nNotes").value, script: mode !== "topic" ? $("#nScript").value : "", topic: mode === "topic" ? $("#nTopic").value : "",
      audio: mode === "audio" ? { file: audio.file, name: audio.name } : null, quality };
    try { const r = await api("/api/make", body); closeSheet(); tab("library"); openProject(r.project); }
    catch (e) { if (S.styles.find(x => x.id === S.picked && x.locked)) unlockSheet(S.styles.find(x => x.id === S.picked)); else toast(e.message); }
  };
}

// ---------------- library & a video's page
async function loadLibrary() {
  const list = await api("/api/projects");
  $("#busyDot").hidden = !list.some(p => p.job);
  $("#lib").innerHTML = list.length ? list.map(p => `
    <div class="item" data-p="${p.id}">
      <div class="thumb" style="${p.status === "ready" ? `background-image:url(/api/projects/${p.id}/poster?t=${encodeURIComponent(p.updated)})` : ""}">${p.job ? `<span class="thumbrun"><span class="pulse"></span>${p.jobKind === "change" ? "Making changes…" : "Making…"}</span>` : p.status === "ready" ? "" : esc(p.status === "failed" ? "Didn't finish" : "Making…")}</div>
      <div class="meta"><h3>${esc(p.title)}</h3><span class="badge ${p.job ? "working" : p.status}">${esc(p.job ? (p.jobKind === "change" ? "changing" : "working") : p.status)}</span><span class="badge">${esc(p.aspect)}</span>
      <span class="muted" style="font-size:12px">${esc((S.styles.find(s => s.id === p.style) || {}).name || p.style)} · ${esc(p.created)}</span></div>
    </div>`).join("") : `<div class="empty">No videos yet. Press <b>+ New video</b> to make your first one.</div>`;
  clearTimeout(S.libPoll);
  if (list.some(p => p.job)) S.libPoll = setTimeout(() => { if ($("#library").classList.contains("on")) loadLibrary(); }, 5000);
}
async function openProject(pid) {
  const list = await api("/api/projects");
  const p = list.find(x => x.id === pid); if (!p) return;
  const st = S.styles.find(s => s.id === p.style) || { name: p.style };
  const v = p.aspect === "9:16";
  openSheet(`
    <div class="split">
      <div>${p.job ? `
        <div class="runbox" id="runbox">
          <div class="runhead"><span class="pulse"></span><b id="runStage">Starting…</b><span class="muted" id="runTime"></span></div>
          <p class="runact muted" id="runAct">Waiting for the first update…</p>
          ${p.jobKind === "change" ? `<p class="runnote" id="runNote"></p>` : ""}
          <ol class="runsteps" id="runSteps"></ol>
          <details class="runlog" open><summary class="muted">Live log</summary><div class="feed" id="feed"></div></details>
        </div>
        ${p.jobKind === "change" ? `<p class="muted" style="margin:14px 0 6px">Current version (stays until the new one is ready)</p>
          <video class="preview ${v ? "v" : ""} small" controls src="/api/projects/${p.id}/film?${p.kept ? "v=" + p.kept : encodeURIComponent(p.updated)}"></video>` : ""}`
        : p.status === "ready"
        ? `<video class="preview ${v ? "v" : ""}" controls src="/api/projects/${p.id}/film?${encodeURIComponent(p.updated)}"></video>`
        : `<div class="feed" id="feed"></div>`}
        ${(p.versions || []).length ? `<div class="versions"><span class="muted">Earlier versions:</span>${p.versions.map(x => `<a class="badge" href="/api/projects/${p.id}/film?v=${x.n}" target="_blank">v${x.n}</a>`).join("")}</div>` : ""}
      </div>
      <div>
        <h2>${esc(p.title)}</h2>
        <p><span class="badge ${p.job ? "working" : p.status}">${esc(p.job ? (p.jobKind === "change" ? "changing" : "working") : p.status)}</span><span class="badge">${esc(p.aspect)}</span><span class="badge">${esc(st.name)}</span>${p.cost ? `<span class="badge">~$${p.cost}</span>` : ""}</p>
        ${p.error && p.status !== "ready" ? `<p class="bad">${esc(p.error)}</p>` : ""}
        ${p.summary && p.status === "ready" ? `<p class="muted">${esc(p.summary)}</p>` : ""}
        ${p.status === "ready" && !p.job ? `
          <label>Ask for changes <textarea id="chg" placeholder="e.g. Make the first 3 seconds punchier. Slow down scene 2. Change the ending to a question." style="min-height:90px"></textarea></label>
          <div class="row"><button class="btn" id="chgGo">Make changes</button><button class="btn ghost" id="openF">${WIN ? "Show in File Explorer" : "Show in Finder"}</button></div>` : ""}
        ${p.job ? `<div class="row"><button class="btn ghost" id="stop">Stop</button><span class="muted" style="font-size:13px">Stopping keeps the current version.</span></div>` : ""}
        ${!p.job && p.status !== "ready" && p.session ? `<label>Try again with a note <input id="chg" type="text" placeholder="e.g. Keep going and finish the render"></label><div class="row"><button class="btn" id="chgGo">Continue</button></div>` : ""}
        <details style="margin-top:14px"><summary class="muted">Script</summary><pre class="log">${esc(p.script || ("Topic: " + p.topic))}</pre></details>
        <div class="row"><button class="btn ghost" id="del">Remove from list</button></div>
      </div>
    </div>`);
  if ($("#chgGo")) $("#chgGo").onclick = async () => {
    try { await api(`/api/projects/${pid}/change`, { note: $("#chg").value }); openProject(pid); loadLibrary(); toast("Making the changes."); } catch (e) { toast(e.message); }
  };
  if ($("#openF")) $("#openF").onclick = () => api(`/api/projects/${pid}/open`, {});
  if ($("#stop")) $("#stop").onclick = async () => { if (!confirm("Stop this run?")) return; await api(`/api/projects/${pid}/cancel`, {}); toast("Stopping…"); };
  $("#del").onclick = async () => { if (!confirm("Remove this video from the list? The files stay in your videos folder.")) return; await api(`/api/projects/${pid}/delete`, { confirm: true }); closeSheet(); loadLibrary(); };
  if (p.job) follow(p.job, pid);
}
const mmss = n => `${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}`;
function ago(n) { return n < 5 ? "just now" : n < 60 ? `${n} s ago` : `${Math.floor(n / 60)} min ago`; }
function renderRun(j) {
  if (!$("#runbox")) return;
  const waiting = j.status === "queued";
  $("#runStage").textContent = waiting ? (j.position > 1 ? `Waiting: #${j.position} in line` : "Starting…")
    : (j.kind === "change" && j.stage === "change" ? "Making your changes" : j.stageLabel);
  $("#runTime").textContent = (j.kind === "change" ? "Changes · " : "") + mmss(j.seconds);
  const act = $("#runAct");
  if (waiting) { act.textContent = "It starts when the video before it is finished."; act.className = "runact muted"; }
  else if (j.idle < 180) { act.textContent = `Running. Last activity ${ago(j.idle)}.`; act.className = "runact ok"; }
  else if (j.idle < 600) { act.textContent = `Still running, quiet for ${ago(j.idle).replace(" ago", "")}. The AI can think for a few minutes before it writes.`; act.className = "runact warn"; }
  else { act.textContent = `No activity for ${ago(j.idle).replace(" ago", "")}. If the AI stays silent, the studio restarts it by itself, or you can stop it and ask again.`; act.className = "runact bad"; }
  $("#runbox").classList.toggle("quiet", !waiting && j.idle >= 600);
  if ($("#runNote")) $("#runNote").innerHTML = j.note ? `<span class="muted">Your request:</span> ${esc(j.note)}` : "";
  const icon = { done: "✓", now: "", todo: "", skipped: "–", failed: "!" };
  $("#runSteps").innerHTML = j.steps.map(x => `<li class="${x.state}"><i>${icon[x.state]}</i>${esc(x.label)}${x.state === "skipped" && x.key === "voice" ? ` <span class="muted">(words unchanged)</span>` : ""}</li>`).join("");
}
function follow(jobId, pid) {
  let since = 0;
  const tick = async () => {
    if ($("#sheet").hidden || !$("#feed")) return;
    try {
      const j = await api(`/api/jobs/${jobId}?since=${since}`);
      since = j.next;
      const feed = $("#feed");
      j.log.forEach(([kind, text]) => { const d = document.createElement("div"); d.className = kind; d.textContent = text; feed.appendChild(d); });
      if (j.log.length) feed.scrollTop = feed.scrollHeight;
      renderRun(j);
      if (j.status === "working" || j.status === "queued") setTimeout(tick, 1500);
      else { loadLibrary(); setTimeout(() => openProject(pid), 800); }
    } catch (e) { setTimeout(tick, 3000); }
  };
  tick();
}

// ---------------- connect an AI (welcome screen and Settings share this)
let connPoll = null;
async function renderConnect() {
  const boxes = $$(".connect").filter(b => b.offsetParent !== null);
  if (!boxes.length) return;
  const [ais, c] = await Promise.all([api("/api/ais"), api("/api/connect")]);
  const cur = ais.find(a => a.selected) || { id: "" };
  let models = null;
  if (cur.id === "opencode" && cur.installed) models = await api("/api/ai/models").catch(() => ({ models: [], current: "" }));
  const picker = `<div class="ais">${ais.map(a => `<button class="ai ${a.selected ? "on" : ""}" data-act="pick" data-ai="${a.id}">
      <span class="aname">${esc(a.name)}</span><span class="abadge ${a.id === "claude" ? "rec" : ""}">${esc(a.badge)}</span>
      <span class="aline">${esc(a.line)}</span></button>`).join("")}</div>`;
  const signIn = (who, act) => c.loginRunning ? `<p>Finish signing in in your browser.${c.loginUrl ? ` <a href="${esc(c.loginUrl)}" target="_blank" rel="noopener">Open the sign-in page</a>` : ""}</p>
      <label>If it shows you a code, paste it here <div class="row" style="margin-top:6px"><input type="text" class="codeIn" placeholder="Code"><button class="btn" data-act="code">Send</button></div></label>`
    : `<button class="btn" data-act="${act}" ${c.installed === false ? "disabled title='Install first'" : ""}>Sign in with ${who}</button>`;
  let body = "";
  if (!cur.id) body = `<p class="muted" style="margin-top:12px">Pick one above. It's set up inside the studio, separate from anything else on this ${PC}.</p>`;
  else if (cur.installing) body = `<div class="linked"><span class="muted">Installing ${esc(cur.name)}… (about a minute)</span></div>`;
  else if (cur.problem) body = `<p class="bad">Couldn't install ${esc(cur.name)}: ${esc(cur.problem)}</p><button class="btn" data-act="pick" data-ai="${cur.id}">Try again</button>`;
  else if (cur.id === "claude") body = (c.ok && !S.switching) ? `
    <div class="linked"><div><b class="ok">✓ ${c.mode === "apikey" ? "API key" : "Claude plan"}</b> <span class="muted">${esc(c.detail)}</span></div>
      <div class="row" style="margin:0"><button class="btn ghost" data-act="switch">Change</button>${c.mode === "apikey" ? `<button class="btn ghost" data-act="delkey">Remove key</button>` : `<button class="btn ghost" data-act="logout">Sign out</button>`}</div></div>` : `
    <div class="choices">
      <div class="choice"><h3>My Claude plan</h3><p class="muted">Pro or Max. Uses your plan's limits, no extra bill.</p>${signIn("Claude", "login")}</div>
      <div class="choice"><h3>API key</h3><p class="muted">From the Claude Console. Paid per video; ${WIN ? "kept encrypted on this PC" : "kept in your Mac's Keychain"}.</p>
        <div class="row" style="margin-top:0"><input type="password" class="keyIn" placeholder="sk-ant-…" autocomplete="off"><button class="btn" data-act="key">Save</button></div></div>
    </div>${c.ok ? `<div class="row"><button class="btn ghost" data-act="cancel">Cancel</button></div>` : ""}`;
  else if (cur.id === "codex") body = c.ok ? `
    <div class="linked"><div><b class="ok">✓ ChatGPT</b> <span class="muted">${esc(c.detail)}</span></div><button class="btn ghost" data-act="logout">Sign out</button></div>`
    : `<div class="choice" style="margin-top:12px"><h3>ChatGPT account</h3><p class="muted">Free, Plus or Pro. Free accounts have small limits.</p>${signIn("ChatGPT", "login-codex")}</div>`;
  else if (cur.id === "opencode") {
    const list = (models && models.models) || [];
    body = !cur.installed ? `<div class="linked"><span class="muted">Not installed yet.</span><button class="btn" data-act="pick" data-ai="opencode">Install</button></div>` : `
    ${c.keys && c.keys.gemini ? `<div class="linked"><div><b class="ok">✓ Free Google key</b> <span class="muted">Gemini makes your videos; OpenCode's shared free models are the backup.</span></div></div>` : `
    <div class="choice gkey" style="margin:12px 0"><h3>Steadier free videos: add a free Google key</h3>
      <p class="muted">OpenCode's shared free models are often busy. A free Google key gives you your own daily allowance of Gemini. It takes about a minute:</p>
      <ol class="muted" style="font-size:13px;margin:6px 0 10px 18px;padding:0"><li>Press <b>Open Google AI Studio</b> and sign in with any Google account.</li><li>Press <b>Create API key</b> there, then <b>Copy</b>.</li><li>Come back and press <b>Paste my key</b>.</li></ol>
      <div class="row" style="margin-top:0"><button class="btn" data-act="gopen">Open Google AI Studio</button><button class="btn" data-act="gpaste">Paste my key</button></div>
      <div class="row gmanual" hidden><input type="password" class="free-gemini-1" placeholder="Paste it here (starts with AIza…)" autocomplete="off"><button class="btn" data-act="gsave">Save</button></div>
    </div>`}
    <label>Free model <select class="ocModel">${list.map(m => `<option value="${esc(m.id)}" ${m.id === models.current ? "selected" : ""}>${esc(m.id)}${m.provider === "opencode" ? "" : " · your key"}</option>`).join("") || `<option value="${esc(models.current || "")}">${esc(models.current || "opencode/big-pickle")}</option>`}</select></label>
    <p class="muted" style="font-size:13px">Free models change often. If one fails or the film looks broken, try another.</p>
    <details class="morekeys"><summary>Add a free key for more models</summary>
      <div class="choices">
        <div class="choice"><h3>Google AI Studio (Gemini)</h3><p class="muted">Free key at <a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener">aistudio.google.com</a>. Daily limits apply.</p>
          ${c.keys && c.keys.gemini ? `<div class="row" style="margin-top:0"><b class="ok">✓ Saved</b><button class="btn ghost" data-act="delfree" data-acct="gemini">Remove</button></div>` : `<div class="row" style="margin-top:0"><input type="password" class="free-gemini" placeholder="AIza…"><button class="btn" data-act="free" data-acct="gemini">Save</button></div>`}</div>
        <div class="choice"><h3>OpenRouter</h3><p class="muted">Free key at <a href="https://openrouter.ai/keys" target="_blank" rel="noopener">openrouter.ai</a>; only its free models are listed.</p>
          ${c.keys && c.keys.openrouter ? `<div class="row" style="margin-top:0"><b class="ok">✓ Saved</b><button class="btn ghost" data-act="delfree" data-acct="openrouter">Remove</button></div>` : `<div class="row" style="margin-top:0"><input type="password" class="free-openrouter" placeholder="sk-or-…"><button class="btn" data-act="free" data-acct="openrouter">Save</button></div>`}</div>
      </div></details>`;
  }
  const html = picker + body;
  boxes.forEach(b => { if (b._html !== html) { const keep = {}; $$("input", b).forEach(i => { if (i.value) keep[i.className] = i.value; }); const open = b.querySelector("details")?.open;
    b.innerHTML = html; b._html = html; $$("input", b).forEach(i => { if (keep[i.className]) i.value = keep[i.className]; }); if (open && b.querySelector("details")) b.querySelector("details").open = true; } });
  clearTimeout(connPoll);
  // only watch while something is actually happening (a sign-in or an install): idle checks start heavy programs
  if (c.loginRunning || cur.installing) connPoll = setTimeout(() => { renderConnect(); if ($("#start").classList.contains("on")) loadStart(true); }, 3000);
  return c;
}
document.addEventListener("change", async e => {
  if (!e.target.matches(".connect .ocModel")) return;
  await api("/api/ai/model", { ocModel: e.target.value }); toast("Model set."); renderConnect();
});
document.addEventListener("click", async e => {
  const b = e.target.closest(".connect [data-act]"); if (!b) return;
  const box = b.closest(".connect"), act = b.dataset.act;
  try {
    if (act === "pick") { await api("/api/ai/select", { ai: b.dataset.ai }); S.switching = false; }
    if (act === "login") { await api("/api/connect/login", { ai: "claude" }); toast("A browser window opened. Sign in to Claude there."); S.switching = false; }
    if (act === "login-codex") { await api("/api/connect/login", { ai: "codex" }); toast("A browser window opened. Sign in to ChatGPT there."); }
    if (act === "code") { await api("/api/connect/code", { code: box.querySelector(".codeIn").value }); toast("Code sent."); }
    if (act === "key") { const r = await api("/api/key", { key: box.querySelector(".keyIn").value }); toast(r.message || "Key saved."); S.switching = false; }
    if (act === "gopen") { await api("/api/open", { url: "https://aistudio.google.com/apikey" }); toast("Google AI Studio opened in your browser. Create a key, copy it, then press Paste my key."); }
    if (act === "gpaste" || act === "gsave") {
      let k = act === "gsave" ? box.querySelector(".free-gemini-1").value.trim() : "";
      if (act === "gpaste") { try { k = ((await navigator.clipboard.readText()) || "").trim(); } catch (_) { k = ""; } }
      if (!k.startsWith("AIza")) {  // the clipboard couldn't be read here, or it holds something else: paste by hand
        box.querySelector(".gmanual").hidden = false; box.querySelector(".free-gemini-1").focus();
        toast(k ? "That isn't a Google key (they start with AIza). Copy it again, or paste it in the box." : "Paste your key in the box, then press Save.");
        return;
      }
      toast("Checking your key with Google…");
      const r = await api("/api/freekey", { account: "gemini", key: k, use: true });
      toast(r.model ? `Done. Free videos now use ${r.model.split("/").pop()}.` : "Key saved.");
      S.switching = false;
    }
    if (act === "free") { await api("/api/freekey", { account: b.dataset.acct, key: box.querySelector(".free-" + b.dataset.acct).value }); toast(WIN ? "Key saved, encrypted on this PC." : "Key saved in your Keychain."); }
    if (act === "delfree") { if (!confirm(WIN ? "Remove this key?" : "Remove this key from your Keychain?")) return; await api("/api/freekey", { account: b.dataset.acct, delete: true }); }
    if (act === "delkey") { if (!confirm(WIN ? "Remove the API key?" : "Remove the API key from your Keychain?")) return; await api("/api/key", { delete: true }); toast("Key removed."); }
    if (act === "logout") { if (!confirm("Sign out on this " + PC + "?")) return; await api("/api/connect/logout", {}); toast("Signed out."); }
    if (act === "switch") S.switching = true;
    if (act === "cancel") S.switching = false;
  } catch (err) { toast(err.message); }
  S.settings = (await api("/api/state")).settings;
  renderConnect(); if ($("#start").classList.contains("on")) loadStart(true);
});

// ---------------- welcome: install, then connect
async function loadStart(quiet) {
  const r = await api("/api/check");
  const installed = r.items.filter(i => i.id !== "connection").every(i => i.ok);
  const conn = r.items.find(i => i.id === "connection");
  const label = { done: "Ready", installing: "Installing…", checking: "Checking…", failed: "Didn't work", todo: "Not installed" };
  $("#steps").innerHTML = r.setup.steps.map(x => `<div class="st ${x.state}"><span>${esc(x.name)}</span><span class="s">${label[x.state] || x.state}</span></div>`).join("");
  $("#setupErr").hidden = !r.setup.error; $("#setupErr").textContent = r.setup.error ? "Problem: " + r.setup.error : "";
  $("#installBtn").hidden = installed; $("#installBtn").disabled = r.setup.running;
  $("#installBtn").textContent = r.setup.running ? "Installing…" : r.setup.error ? "Try again" : "Install";
  $("#stepInstall").classList.toggle("done", installed);
  $("#stepConnect").classList.toggle("locked", !installed);
  $("#stepConnect").classList.toggle("done", conn.ok);
  $("#startGo").disabled = !(installed && conn.ok);
  if (!quiet) renderConnect();
  if (r.setup.running) setTimeout(() => loadStart(true), 2500);
  else if (S._wasRunning) { S._wasRunning = false; renderConnect(); }
  if (r.setup.running) S._wasRunning = true;
  return { installed, connected: conn.ok };
}

// ---------------- usage
const n0 = x => Number(x || 0).toLocaleString();
const money = x => "$" + Number(x || 0).toFixed(2);
async function loadUsage() {
  const u = await api("/api/usage");
  const plan = u.ai === "claude" && u.mode === "subscription";
  const stat = (k, t) => `<div class="stat"><div class="k">${k}</div><div class="v">${money(t.cost)}</div><div class="d">${t.runs} run${t.runs === 1 ? "" : "s"} · ${n0(t.tokens)} tokens · ${t.minutes} min of AI time</div></div>`;
  $("#usageBody").innerHTML = `
    <div class="note">${plan
      ? `You're on your <b>Claude plan</b>, so you aren't billed these amounts: they show what the same work would cost on the API, to compare videos. Your plan's own limits are at <a href="https://claude.ai/settings/usage" target="_blank" rel="noopener">claude.ai › Settings › Usage</a>.`
      : u.ai === "claude" ? `You're using an <b>API key</b>: these are the amounts Anthropic charges for each run (as Claude Code reports them).`
      : u.ai ? `Free models and ChatGPT sign-ins show tokens and time; their cost shows as $0.00 because you aren't billed per run.`
      : `Pick an AI in Settings to start. Each run will show here with what it used.`}</div>
    <div class="stats">${stat("Today", u.today)}${stat("This month", u.month)}${stat("All time", u.all)}</div>
    <div class="panel" style="max-width:none">
      <h2>Every run</h2>
      ${u.rows.length ? `<table class="use"><thead><tr><th>When</th><th>Video</th><th>Run</th><th>AI</th><th class="n">Cost</th><th class="n">Tokens in</th><th class="n">Tokens out</th><th class="n">Cached</th><th class="n">Steps</th><th class="n">Minutes</th></tr></thead><tbody>
        ${u.rows.map(r => `<tr><td>${esc(r.at)}</td><td>${esc(r.title)}</td><td>${r.kind === "make" ? "New video" : "Changes"}${r.ok ? "" : " <span class='bad'>(failed)</span>"}</td><td>${esc({ claude: r.mode === "apikey" ? "Claude · key" : "Claude · plan", codex: "ChatGPT", opencode: "OpenCode free" }[r.ai] || "—")}</td><td class="n">${money(r.cost)}</td><td class="n">${n0(r.input + r.cacheWrite)}</td><td class="n">${n0(r.output)}</td><td class="n">${n0(r.cacheRead)}</td><td class="n">${r.turns}</td><td class="n">${r.minutes}</td></tr>`).join("")}
      </tbody></table>` : `<div class="empty">Nothing yet. Each video you make shows up here with what the AI used.</div>`}
    </div>`;
}

// ---------------- settings
async function loadSettings() {
  renderConnect();
  const r = await api("/api/check");
  $("#checks").innerHTML = r.items.filter(i => i.id !== "connection").map(i => `<div class="check"><b class="${i.ok ? "ok" : "bad"}">${i.ok ? "✓" : "✕"} ${esc(i.name)}</b></div>`).join("");
  const s = S.settings;
  $("#model").value = s.model || "";
  $("#defVoice").innerHTML = S.voices.map(([v, n]) => `<option value="${v}" ${v === s.voice ? "selected" : ""}>${esc(n)}</option>`).join("");
  $("#defAspect").value = s.aspect; $("#defSeconds").value = s.seconds; $("#libDir").value = s.library;
  const a = await api("/api/app");
  $("#appVer").textContent = a.version ? "v" + a.version : "";
  loadUnlock();
  $("#modelRow").hidden = s.ai !== "claude";
  $("#removeRow").hidden = !native;
}
async function saveSettings(extra) { await api("/api/settings", extra); S.settings = (await api("/api/state")).settings; }

// ---------------- unlock all styles: one payment through Ziina, no account
const LOCK = `<svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true"><path fill="currentColor" d="M12 2a5 5 0 0 0-5 5v3H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8a2 2 0 0 0-2-2h-1V7a5 5 0 0 0-5-5Zm-3 8V7a3 3 0 1 1 6 0v3H9Z"/></svg>`;
let unlockPoll = null;
async function loadUnlock() {
  const was = S.unlock && S.unlock.unlocked;
  try { S.unlock = await api("/api/unlock"); } catch (e) { return; }
  const u = S.unlock, total = S.styles.length || 132;
  if (u.unlocked && !was && S.styles.some(s => s.locked)) {
    S.styles = await api("/api/styles"); renderGallery();
    if (u.pay.state === "done" || $("#unlockSheet")) { closeSheet(); toast("All " + total + " styles are unlocked. Thank you!"); }
  }
  const bar = $("#unlockBar");
  bar.hidden = u.unlocked || !S.styles.length;
  bar.innerHTML = u.unlocked ? "" : `<span>${LOCK} <b>${u.free.length} styles are free.</b> <span class="muted">Unlock all ${total}, plus every new style, for ${esc(u.price)} once.</span></span><button class="btn" data-unlock="open">Unlock all styles</button>`;
  const box = $("#unlockBox");
  if (box) box.innerHTML = u.unlocked
    ? `<p><b class="ok">✓ All styles unlocked</b> <span class="muted">· order ${esc(u.order)}</span></p><p class="muted">Every new style is included. Reinstalling on this ${PC} keeps it unlocked.</p>`
    : `<p class="muted">${u.free.length} styles are free. One payment of ${esc(u.price)} unlocks all ${total}, plus every new style, on this ${PC}. No account and no subscription.</p>
      <div class="row"><button class="btn" data-unlock="buy">Unlock for ${esc(u.price)}</button></div>`;
  const w = $("#unlockWait");
  if (w) w.innerHTML = payLine(u);
  clearTimeout(unlockPoll);
  if (u.pay.state === "waiting" && !u.unlocked) unlockPoll = setTimeout(loadUnlock, 3000);
}
const payLine = u => u.pay.state === "waiting" ? `<div class="note"><span class="pulse"></span> <b>Finish the payment in your browser.</b> The studio unlocks by itself as soon as it goes through. <button class="btn ghost" data-unlock="buy">Open the payment page again</button></div>`
  : u.pay.error ? `<div class="note bad">${esc(u.pay.error)}</div>` : "";
function unlockSheet(s) {
  const u = S.unlock || { free: [], price: "$9.99", pay: {} }, total = S.styles.length || 132;
  const peek = S.styles.filter(x => x.locked && (!s || x.id !== s.id)).slice(0, 5);
  openSheet(`<div id="unlockSheet" class="unlock">
    ${s ? `<div class="hero"><img src="/docs/cards/${s.id}.webp" alt=""><span class="lock">${LOCK} ${esc(s.name)}</span></div>` : ""}
    <h2>Unlock all ${total} styles</h2>
    <p class="muted">${s ? `<b>${esc(s.name)}</b> comes with the full set. ` : ""}Pay ${esc(u.price)} once and every style is yours on this ${PC}, including every new style we add. No account, no subscription.</p>
    <div class="peek">${peek.map(x => `<img src="/docs/cards/${x.id}.webp" alt="">`).join("")}</div>
    <div class="row"><button class="btn" data-unlock="buy">Unlock for ${esc(u.price)}</button><span class="muted" style="font-size:13px">Secure card payment by Ziina opens in your browser.</span></div>
    <div id="unlockWait">${payLine(u)}</div>
  </div>`);
}
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-unlock]"); if (!b) return;
  const what = b.dataset.unlock;
  if (what === "open") return unlockSheet();
  b.disabled = true;
  try {
    if (what === "buy") S.unlock = await api("/api/unlock/buy", {});
    await loadUnlock();
  } catch (err) { toast(err.message); }
  finally { b.disabled = false; }
});

// ---------------- updates: checked in the background, installed inside the app (your data stays)
let updPoll = null;
const UPD_ACTIVE = ["downloading", "installing", "restarting"];
async function loadUpdate(force) {
  let u;
  try { u = await api("/api/update" + (force ? "?force=1" : "")); }
  catch (e) { if (S.update && UPD_ACTIVE.includes(S.update.install.state)) updPoll = setTimeout(() => loadUpdate(), 1500); return; }
  if (S.update && S.update.current && u.current !== S.update.current) return location.reload();
  S.update = u; renderUpdate(); updatePopup(u);
  clearTimeout(updPoll);
  S.updEarly = (S.updEarly || 0) + 1;  // the studio's own check runs a few seconds after it opens: ask again soon
  updPoll = setTimeout(() => loadUpdate(), UPD_ACTIVE.includes(u.install.state) ? 1000 : (!u.available && S.updEarly <= 4) ? 10000 : 30 * 60 * 1000);
  return u;
}
function updProgress(i) {
  if (i.state !== "downloading") return "";
  const mb = n => (n / 1048576).toFixed(1) + " MB";
  return i.total ? Math.min(99, Math.round(100 * i.done / i.total)) + "% (" + mb(i.done) + " of " + mb(i.total) + ")" : mb(i.done);
}
function updLine(u, inBar) {
  const i = u.install, v = esc(u.latest);
  if (i.state === "downloading") return `<b>Downloading version ${v}…</b> <span class="muted">${updProgress(i)}</span>`;
  if (i.state === "installing") return `<b>Installing version ${v}…</b>`;
  if (i.state === "restarting") return `<b>Restarting with version ${v}…</b> <span class="muted">The studio reopens by itself in a few seconds.</span>`;
  const download = u.page ? `<a href="${esc(u.page)}" data-ext>Download it</a>` : "";
  if (i.state === "error") return `<span class="bad">${esc(i.error)}</span> <button class="btn" data-upd="install">Try again</button> ${download}`;
  if (!u.available) return "";
  return `<b>Version ${v} is ready.</b> ${inBar ? `<span class="muted">You have ${esc(u.current)}.</span>` : ""}
    ${u.notes ? `<button class="btn ghost" data-upd="notes">What's new</button>` : ""}
    ${u.canInstall ? `<button class="btn" data-upd="install">Update now</button>` : `<span class="muted">${esc(u.why)}</span> ${download}`}
    ${inBar ? `<button class="btn ghost" data-upd="later">Later</button>` : ""}`;
}
// Each time the studio opens with a new version waiting, it says so in a popup (once per opening; "Later" only closes it).
function updatePopup(u) {
  if (S.updPopped || !u || !u.available || u.store || u.install.state) return;
  if (!$("#sheet").hidden) { setTimeout(() => updatePopup(S.update), 5000); return; }  // something else is open: ask a bit later
  S.updPopped = true;
  const download = u.page ? `<a class="btn" href="${esc(u.page)}" data-ext>Download it</a>` : "";
  openSheet(`<h2>Update available: version ${esc(u.latest)}</h2>
    <p class="muted">You have ${esc(u.current)}. Updating takes about a minute: the studio closes, installs it and opens again. Your sign-ins, settings and videos stay.</p>
    ${u.notes ? `<h3 style="margin-top:14px">What's new</h3><div class="notes">${esc(u.notes).replace(/\n/g, "<br>")}</div>` : ""}
    <div class="row">${u.canInstall ? `<button class="btn" data-upd="install-now">Update now</button>` : `<span class="muted">${esc(u.why || "")}</span> ${download}`}
      <button class="btn ghost" data-upd="later-popup">Later</button></div>`);
}
function renderUpdate() {
  const u = S.update; if (!u) return;
  let later = ""; try { later = localStorage.getItem("grit-update-later") || ""; } catch (e) {}
  const active = !!u.install.state, line = updLine(u, true), bar = $("#updateBar");
  bar.hidden = !line || (!active && later === u.latest);
  if (bar._html !== line) { bar.innerHTML = line; bar._html = line; }
  const box = $("#updateBox");
  if (u.store) {  // installed from the Microsoft Store: the Store keeps it up to date
    const h = `<p class="muted">You have version ${esc(u.current)}. The Microsoft Store keeps GRIT Film Studio up to date for you; your sign-ins, settings and videos stay.</p>`;
    if (box._html !== h) { box.innerHTML = h; box._html = h; }
    return;
  }
  const html = `<p class="muted">You have version ${esc(u.current)}. The studio checks for new versions by itself and installs them here; your sign-ins, settings and videos stay.</p>
    ${updLine(u, false) ? `<div class="row">${updLine(u, false)}</div>` : `<div class="row"><span class="ok">✓ You're up to date.</span>
      <button class="btn ghost" data-upd="check">Check for updates</button></div>${u.error ? `<p class="muted">${esc(u.error)}</p>` : ""}`}`;
  if (box._html !== html) { box.innerHTML = html; box._html = html; }
}
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-upd]"); if (!b) return;
  const what = b.dataset.upd, u = S.update || {};
  try {
    if (what === "check") { b.disabled = true; const r = await loadUpdate(true); toast(r && r.available ? "Version " + r.latest + " is ready." : (r && r.error) || "You're up to date."); }
    if (what === "later-popup") closeSheet();
    if (what === "install-now") { closeSheet(); S.update = await api("/api/update/install", {}); renderUpdate(); loadUpdate(); }
    if (what === "later") { try { localStorage.setItem("grit-update-later", u.latest); } catch (err) {} renderUpdate(); }
    if (what === "notes") openSheet(`<h2>What's new in ${esc(u.latest)}</h2><div class="notes">${esc(u.notes).replace(/\n/g, "<br>")}</div>
      ${u.canInstall ? `<div class="row"><button class="btn" data-upd="install" data-close>Update now</button></div>` : ""}`);
    if (what === "install") {
      if (!confirm("Update to version " + u.latest + "? The studio closes, installs it and opens again. Your sign-ins, settings and videos stay.")) return;
      S.update = await api("/api/update/install", {}); renderUpdate(); loadUpdate();
    }
  } catch (err) { toast(err.message); }
});

// ---------------- wiring
async function boot() {
  const st = await api("/api/state");
  Object.assign(S, { settings: st.settings, voices: st.voices, groups: st.groups });
  if (!st.engine) tab("start"); // styles not installed yet: show Install right away
  S.styles = await api("/api/styles");
  renderGallery();
  loadUnlock();
  loadLibrary();
  const ready = await loadStart(true);
  if (!ready.installed || !ready.connected) tab("start");
  loadUpdate();
}
document.addEventListener("click", e => {
  const t = e.target.closest("[data-tab],[data-g],[data-style],[data-use],[data-close],[data-p]");
  if (!t) { if (e.target.id === "sheet") closeSheet(); return; }
  if (t.dataset.tab) tab(t.dataset.tab);
  else if (t.dataset.g !== undefined) { S.group = t.dataset.g; renderGallery(); }
  else if (t.dataset.style) styleSheet(t.dataset.style);
  else if (t.dataset.use) { closeSheet(); newVideo(t.dataset.use); }
  else if (t.dataset.close !== undefined) closeSheet();
  else if (t.dataset.p) openProject(t.dataset.p);
});
$("#q").addEventListener("input", e => { S.q = e.target.value; renderGallery(); });
// theme: dark (matte) or light, like grittech.io
function setSkin(k) { document.documentElement.dataset.skin = k; try { localStorage.setItem("grit-skin", k); } catch (e) {} $$(".skin button").forEach(b => b.classList.toggle("on", b.dataset.skin === k)); }
$$(".skin button").forEach(b => b.onclick = () => setSkin(b.dataset.skin));
setSkin(document.documentElement.dataset.skin || "dark");
// GRIT links open in your normal browser (the studio window has no tabs)
document.addEventListener("click", e => {
  const a = e.target.closest("a[data-ext], .connect a[target=_blank], .note a"); if (!a) return;
  e.preventDefault(); api("/api/open", { url: a.href }).catch(() => window.open(a.href, "_blank"));
});
$("#newBtn").onclick = () => newVideo();
$("#installBtn").onclick = async () => { await api("/api/setup", {}); S._wasRunning = true; loadStart(true); };
$("#setupBtn").onclick = async () => { await api("/api/setup", {}); tab("start"); };
if (WIN) { // Windows words for the This Mac panel
  $("#pcTitle").textContent = "This PC";
  $("#pcNote").textContent = "Closing the window stops the studio a few minutes later, unless a video is being made (it finishes first). Quitting stops it now. To remove it, use Settings › Apps in Windows; your finished videos stay.";
}
$("#startGo").onclick = async () => { await boot(); tab("gallery"); };
$("#model").onchange = e => saveSettings({ model: e.target.value });
// In the Mac app, Quit and Remove go through the app itself (it stops the studio, and can clear everything)
const native = !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.studio);
$("#removeBtn").onclick = () => { if (native) window.webkit.messageHandlers.studio.postMessage("uninstall"); };
// the studio stops by itself when nothing has been heard from the app or this page for a while
setInterval(() => { fetch("/api/app/beat", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {}); }, 20000);
$("#quitBtn").onclick = async () => {
  if (native) return window.webkit.messageHandlers.studio.postMessage("quit");
  try { await api("/api/app/quit", {}); }
  catch (e) { if (!confirm("A video is being made. Quit anyway? It will stop.")) return; await api("/api/app/quit", { force: true }).catch(() => {}); }
  document.body.innerHTML = '<div class="empty" style="padding-top:120px"><h2>The studio has stopped.</h2><p>Open GRIT Film Studio again to start it.</p></div>';
};
$("#saveDefaults").onclick = async () => { await saveSettings({ voice: $("#defVoice").value, aspect: $("#defAspect").value, seconds: +$("#defSeconds").value, library: $("#libDir").value }); toast("Saved."); };
setInterval(() => { if ($("#library").classList.contains("on") && $("#sheet").hidden) loadLibrary(); }, 5000);
setInterval(() => { if (S.unlock && !S.unlock.unlocked) loadUnlock(); }, 60000); // a purchase restored in the background shows up
boot();
