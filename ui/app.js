// GRIT Film Studio UI
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let S = { styles: [], groups: {}, voices: [], settings: {}, group: "", q: "", picked: null, polling: {} };

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || "Request failed (" + r.status + ")");
  return j;
}
function toast(m) { const t = $("#toast"); t.textContent = m; t.hidden = false; clearTimeout(t._h); t._h = setTimeout(() => t.hidden = true, 3500); }
function tab(name) { $$("nav button").forEach(b => b.classList.toggle("on", b.dataset.tab === name)); $$(".tab").forEach(t => t.classList.toggle("on", t.id === name)); if (name === "library") loadLibrary(); if (name === "settings") loadChecks(); }
function openSheet(html) { $("#sheetBody").innerHTML = html; $("#sheet").hidden = false; }
function closeSheet() { $("#sheet").hidden = true; $("#sheetBody").innerHTML = ""; }

// ---------------- gallery
function renderGallery() {
  const g = $("#groups");
  g.innerHTML = [["", `All ${S.styles.length}`], ...Object.entries(S.groups).map(([k, v]) => [k, `${v} · ${S.styles.filter(s => s.group === k).length}`])]
    .map(([k, v]) => `<button class="chip ${S.group === k ? "on" : ""}" data-g="${k}">${esc(v)}</button>`).join("");
  const q = S.q.toLowerCase();
  const list = S.styles.filter(s => (!S.group || s.group === S.group) &&
    (!q || (s.name + " " + s.tagline + " " + s.bestFor.join(" ") + " " + s.groupName + " " + s.tech.join(" ")).toLowerCase().includes(q)));
  $("#grid").innerHTML = list.map(s => `
    <div class="card" data-style="${s.id}">
      <img loading="lazy" src="/docs/cards/${s.id}.webp" alt="">
      <div class="meta"><div class="grp">${esc(s.groupName)}</div><h3>${esc(s.name)}</h3><p>${esc(s.bestFor.slice(0, 3).join(" · ") || s.tagline)}</p>
      <div class="sw">${s.palette.map(c => `<i style="background:${c}"></i>`).join("")}</div></div>
    </div>`).join("") || `<div class="empty">No styles match "${esc(S.q)}".</div>`;
}
function styleSheet(id) {
  const s = S.styles.find(x => x.id === id);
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
          <div class="seg" id="mode"><button class="on" data-m="script">I have a script</button><button data-m="topic">Just a topic</button></div>
        </label>
        <textarea id="nScript" placeholder="Paste the narration. Claude uses your words as they are."></textarea>
        <input id="nTopic" type="text" placeholder="e.g. Why we procrastinate, and the 2-minute rule that fixes it" hidden>
        <label>Notes for Claude (optional) <input id="nNotes" type="text" placeholder="e.g. end on the question, keep it playful, use my channel colours"></label>
      </div>
      <div>
        <label>Style</label>
        <div class="picked" id="pickedBox">${st ? `<img src="/docs/cards/${st.id}.webp"><div><b>${esc(st.name)}</b><br><span class="muted">${esc(st.groupName)}</span></div>` : `<span class="muted">No style yet.</span>`}</div>
        <div class="row"><button class="btn ghost" id="choose">${st ? "Change style" : "Choose a style"}</button></div>
        <label>Format <div class="seg" id="aspect"><button data-a="9:16">Vertical 9:16</button><button data-a="16:9">Horizontal 16:9</button></div></label>
        <label>Voice <select id="nVoice">${S.voices.map(([v, n]) => `<option value="${v}" ${v === s.voice ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label>
        <label>Length (seconds) <input id="nSeconds" type="number" min="15" max="600" step="5" value="${s.seconds}"></label>
        <p class="muted" style="font-size:13px">Claude writes the film, checks every frame and renders it. Usually 10–30 minutes. You can keep using the app.</p>
        <div class="row"><button class="btn" id="make">Make video</button></div>
      </div>
    </div>`);
  let mode = "script", aspect = s.aspect;
  const setAspect = a => { aspect = a; $$("#aspect button").forEach(b => b.classList.toggle("on", b.dataset.a === a)); };
  setAspect(aspect);
  $$("#aspect button").forEach(b => b.onclick = () => setAspect(b.dataset.a));
  $$("#mode button").forEach(b => b.onclick = () => { mode = b.dataset.m; $$("#mode button").forEach(x => x.classList.toggle("on", x === b)); $("#nScript").hidden = mode !== "script"; $("#nTopic").hidden = mode !== "topic"; });
  $("#choose").onclick = () => { closeSheet(); tab("gallery"); toast("Pick a style, then press “Use this style”."); };
  $("#make").onclick = async () => {
    if (!S.picked) return toast("Choose a style first.");
    const body = { title: $("#nTitle").value, style: S.picked, aspect, voice: $("#nVoice").value, seconds: +$("#nSeconds").value,
      notes: $("#nNotes").value, script: mode === "script" ? $("#nScript").value : "", topic: mode === "topic" ? $("#nTopic").value : "" };
    try { const r = await api("/api/make", body); closeSheet(); tab("library"); openProject(r.project); }
    catch (e) { toast(e.message); }
  };
}

// ---------------- library & a video's page
async function loadLibrary() {
  const list = await api("/api/projects");
  $("#busyDot").hidden = !list.some(p => p.job);
  $("#lib").innerHTML = list.length ? list.map(p => `
    <div class="item" data-p="${p.id}">
      <div class="thumb" style="${p.status === "ready" ? `background-image:url(/api/projects/${p.id}/poster?t=${encodeURIComponent(p.updated)})` : ""}">${p.status === "ready" ? "" : esc(p.status === "failed" ? "Didn't finish" : "Making…")}</div>
      <div class="meta"><h3>${esc(p.title)}</h3><span class="badge ${p.status}">${esc(p.status)}</span><span class="badge">${esc(p.aspect)}</span>
      <span class="muted" style="font-size:12px">${esc((S.styles.find(s => s.id === p.style) || {}).name || p.style)} · ${esc(p.created)}</span></div>
    </div>`).join("") : `<div class="empty">No videos yet. Press <b>+ New video</b> to make your first one.</div>`;
}
async function openProject(pid) {
  const list = await api("/api/projects");
  const p = list.find(x => x.id === pid); if (!p) return;
  const st = S.styles.find(s => s.id === p.style) || { name: p.style };
  const v = p.aspect === "9:16";
  openSheet(`
    <div class="split">
      <div>${p.status === "ready"
        ? `<video class="preview ${v ? "v" : ""}" controls src="/api/projects/${p.id}/film?${encodeURIComponent(p.updated)}"></video>`
        : `<div class="feed" id="feed"></div>`}
        ${(p.versions || []).length ? `<div class="versions"><span class="muted">Earlier versions:</span>${p.versions.map(x => `<a class="badge" href="/api/projects/${p.id}/film?v=${x.n}" target="_blank">v${x.n}</a>`).join("")}</div>` : ""}
      </div>
      <div>
        <h2>${esc(p.title)}</h2>
        <p><span class="badge ${p.status}">${esc(p.status)}</span><span class="badge">${esc(p.aspect)}</span><span class="badge">${esc(st.name)}</span>${p.cost ? `<span class="badge">~$${p.cost}</span>` : ""}</p>
        ${p.error && p.status !== "ready" ? `<p class="bad">${esc(p.error)}</p>` : ""}
        ${p.summary && p.status === "ready" ? `<p class="muted">${esc(p.summary)}</p>` : ""}
        ${p.status === "ready" ? `
          <label>Ask for changes <textarea id="chg" placeholder="e.g. Make the first 3 seconds punchier. Slow down scene 2. Change the ending to a question." style="min-height:90px"></textarea></label>
          <div class="row"><button class="btn" id="chgGo">Make changes</button><button class="btn ghost" id="openF">Show in Finder</button></div>` : ""}
        ${p.job ? `<div class="row"><span class="muted" id="jobInfo"></span><button class="btn ghost" id="stop">Stop</button></div>` : ""}
        ${!p.job && p.status !== "ready" && p.session ? `<label>Try again with a note <input id="chg" type="text" placeholder="e.g. Keep going and finish the render"></label><div class="row"><button class="btn" id="chgGo">Continue</button></div>` : ""}
        <details style="margin-top:14px"><summary class="muted">Script</summary><pre class="log">${esc(p.script || ("Topic: " + p.topic))}</pre></details>
        <div class="row"><button class="btn ghost" id="del">Remove from list</button></div>
      </div>
    </div>`);
  if ($("#chgGo")) $("#chgGo").onclick = async () => {
    try { await api(`/api/projects/${pid}/change`, { note: $("#chg").value }); openProject(pid); toast("Claude is making the changes."); } catch (e) { toast(e.message); }
  };
  if ($("#openF")) $("#openF").onclick = () => api(`/api/projects/${pid}/open`, {});
  if ($("#stop")) $("#stop").onclick = async () => { await api(`/api/projects/${pid}/cancel`, {}); toast("Stopping…"); };
  $("#del").onclick = async () => { if (!confirm("Remove this video from the list? The files stay in your videos folder.")) return; await api(`/api/projects/${pid}/delete`, { confirm: true }); closeSheet(); loadLibrary(); };
  if (p.job) follow(p.job, pid);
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
      if ($("#jobInfo")) $("#jobInfo").textContent = j.position ? `Waiting: #${j.position} in line` : `Working · ${Math.floor(j.seconds / 60)}:${String(j.seconds % 60).padStart(2, "0")}`;
      if (j.status === "working" || j.status === "queued") setTimeout(tick, 1500);
      else { loadLibrary(); setTimeout(() => openProject(pid), 800); }
    } catch (e) { setTimeout(tick, 3000); }
  };
  tick();
}

// ---------------- settings
async function loadChecks() {
  const r = await api("/api/check");
  $("#checks").innerHTML = r.items.map(i => `<div class="check"><b class="${i.ok ? "ok" : "bad"}">${i.ok ? "✓" : "✕"} ${esc(i.name)}</b><span class="muted">${esc(i.detail)}</span></div>`).join("");
  const log = $("#setupLog"); log.hidden = !r.setup.log.length; log.textContent = r.setup.log.join("\n");
  $("#setupBtn").disabled = r.setup.running;
  if (r.setup.running) setTimeout(loadChecks, 2000); else if (r.setup.done && r.setup.ok) boot();
  const s = S.settings;
  $$("input[name=conn]").forEach(x => x.checked = x.value === s.connection);
  $("#keyRow").hidden = s.connection !== "apikey";
  $("#model").value = s.model || "";
  $("#defVoice").innerHTML = S.voices.map(([v, n]) => `<option value="${v}" ${v === s.voice ? "selected" : ""}>${esc(n)}</option>`).join("");
  $("#defAspect").value = s.aspect; $("#defSeconds").value = s.seconds; $("#libDir").value = s.library;
}
async function saveSettings(extra) { await api("/api/settings", extra); S.settings = (await api("/api/state")).settings; }

// ---------------- wiring
async function boot() {
  const st = await api("/api/state");
  Object.assign(S, { settings: st.settings, voices: st.voices, groups: st.groups });
  S.styles = await api("/api/styles");
  $("#setupHint").hidden = st.engine && S.styles.length;
  $("#setupHint").innerHTML = `The video engine isn't installed yet. Open <b>Settings</b> and press <b>Set up the engine</b> (one time, a few minutes).`;
  renderGallery();
  loadLibrary();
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
$("#newBtn").onclick = () => newVideo();
$("#setupBtn").onclick = async () => { await api("/api/setup", {}); loadChecks(); };
$$("input[name=conn]").forEach(x => x.onchange = async () => { await saveSettings({ connection: x.value }); loadChecks(); });
$("#model").onchange = e => saveSettings({ model: e.target.value });
$("#keySave").onclick = async () => { try { await api("/api/key", { key: $("#keyIn").value }); $("#keyIn").value = ""; toast("Key saved in your Keychain."); loadChecks(); } catch (e) { toast(e.message); } };
$("#keyDel").onclick = async () => { await api("/api/key", { delete: true }); toast("Key removed."); loadChecks(); };
$("#saveDefaults").onclick = async () => { await saveSettings({ voice: $("#defVoice").value, aspect: $("#defAspect").value, seconds: +$("#defSeconds").value, library: $("#libDir").value }); toast("Saved."); };
setInterval(() => { if ($("#library").classList.contains("on") && $("#sheet").hidden) loadLibrary(); }, 5000);
boot();
