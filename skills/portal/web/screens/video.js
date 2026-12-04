// Your video (step 1): Brief + three pockets. The server picks every folder; the page only sends files and saved choices.
const css = `
.video{--ease:cubic-bezier(.32,.72,0,1);--shell:#F6F6F8;--hair:#E9E9EE}
.video .shell{padding:6px;border-radius:22px;background:var(--shell);box-shadow:inset 0 0 0 1px var(--hair)}
.video .core{height:100%;box-sizing:border-box;border-radius:16px;background:#FFFFFF;padding:22px 22px 24px;box-shadow:0 1px 2px rgba(23,23,27,.04),0 8px 24px -12px rgba(23,23,27,.08);display:flex;flex-direction:column;gap:16px}
.video h2{margin:0;font-size:18px;font-weight:600;letter-spacing:-.01em}
.video h3{margin:0;font-size:14px;font-weight:600}
.video .eyebrow{display:inline-flex;align-self:flex-start;font-size:11px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);padding:3px 10px;border-radius:999px;background:var(--soft)}
.video .hint{margin:0;font-size:14px;color:var(--muted);max-width:60ch}
.video .brief .grid{display:grid;grid-template-columns:minmax(0,220px) minmax(0,1fr) minmax(0,1fr);gap:14px}
.video label.f{display:flex;flex-direction:column;gap:6px;font-size:13px;font-weight:600;color:#3A3A42;min-width:0}
.video select,.video textarea{width:100%;border:1px solid #D9D9DF;border-radius:12px;background:#FFFFFF;padding:10px 12px;font-size:15px;font-weight:400;color:var(--ink);transition:border-color .3s var(--ease),box-shadow .3s var(--ease)}
.video select{min-height:44px}
.video textarea{resize:vertical;min-height:84px;line-height:1.45}
.video select:focus,.video textarea:focus{outline:none;border-color:var(--ink);box-shadow:0 0 0 3px rgba(23,23,27,.08)}
.video .fmt{margin:0;font-size:13px;color:var(--muted)}
.video .fmt b{color:var(--ink);font-weight:600}
.video .act{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.video .btn{min-height:44px;padding:0 20px;border-radius:999px;border:0;background:var(--ink);color:#FFFFFF;font-weight:600;cursor:pointer;transition:transform .4s var(--ease),background .3s var(--ease)}
.video .btn:active{transform:scale(.98)}
.video .btn:disabled{background:#EDEDF0;color:var(--muted);cursor:default}
.video .note{margin:0;font-size:14px;font-weight:500;color:var(--muted);min-height:21px}
.video p.note:empty{display:none}
.video textarea{font:inherit}
.video .note.done{color:var(--ok)}.video .note.pending{color:var(--warn)}.video .note.bad{color:var(--accent)}
.video .pockets{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}
.video .pocket.raw{grid-column:1/-1}
.video .drop{position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;min-height:112px;padding:18px;border-radius:14px;border:1.5px dashed #CFCFD6;background:#FCFCFD;text-align:center;cursor:pointer;transition:background .35s var(--ease),border-color .35s var(--ease)}
.video .drop:hover,.video .drop.over{background:#F4F4F7;border-color:var(--ink)}
.video .drop:focus-within{outline:2px solid var(--accent);outline-offset:2px}
.video .drop strong{font-size:15px;font-weight:600}
.video .drop span{font-size:13px;color:var(--muted)}
.video .drop input{position:absolute;inset:0;opacity:0;cursor:pointer;width:100%}
.video .own{display:flex;align-items:center;gap:10px;min-height:44px;font-size:14px;cursor:pointer}
.video .own input{width:18px;height:18px;accent-color:var(--ink)}
.video .items{list-style:none;margin:0;padding:0;display:flex;flex-direction:column}
.video .item{display:flex;align-items:center;gap:12px;padding:10px 2px;border-top:1px solid #F0F0F3;min-width:0}
.video .item:first-child{border-top:0}
.video .ico{flex:none;width:36px;height:36px;border-radius:9px;background:var(--soft);display:flex;align-items:center;justify-content:center;color:#6B6B75;overflow:hidden}
.video .ico img{width:100%;height:100%;object-fit:cover}
.video .who{flex:1;min-width:0;display:flex;flex-direction:column}
.video .who .n{font-size:14px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.video .who .m{font-size:12px;color:var(--muted)}
.video .state{flex:none;font-size:12px;font-weight:600;padding:2px 9px;border-radius:999px;background:var(--soft);color:#4A4A55}
.video .state[data-s=ready]{background:#E3F1EC;color:var(--ok)}
.video .state[data-s=preparing],.video .state[data-s=copying]{background:#FFF1D6;color:#6E4A00}
.video .state[data-s=failed]{background:#FCEDEB;color:#A3301F}
.video .bar{height:4px;border-radius:999px;background:var(--soft);overflow:hidden}
.video .bar i{display:block;height:100%;background:var(--accent);transform-origin:left;transition:transform .6s var(--ease)}
.video .run{display:flex;flex-direction:column;gap:6px;font-size:14px;font-weight:500}
.video .modes{display:flex;flex-direction:column;gap:6px;border:0;margin:0;padding:0}
.video .modes legend{font-size:13px;font-weight:600;color:#3A3A42;margin-bottom:4px;padding:0}
.video .modes label{display:flex;align-items:center;gap:10px;min-height:40px;font-size:14px;cursor:pointer}
.video .modes input{width:18px;height:18px;accent-color:var(--ink)}
.video .sub{display:flex;flex-direction:column;gap:10px;padding-top:14px;border-top:1px solid #F0F0F3}
.video .sub:first-of-type{padding-top:0;border-top:0}
.video a.doc{color:var(--ink);font-weight:600;text-decoration:underline;text-underline-offset:3px}
.video .stuffstrip{display:flex;flex-direction:column;gap:10px;padding:14px;border-radius:14px;background:var(--shell)}
.video .stuffstrip .row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:13px;color:#3A3A42}
.video .sw{width:22px;height:22px;border-radius:7px;box-shadow:inset 0 0 0 1px rgba(23,23,27,.12)}
.video .stuffstrip img{width:32px;height:32px;border-radius:8px;object-fit:contain;background:#FFFFFF;box-shadow:inset 0 0 0 1px var(--hair)}
.video .stuffstrip a{font-size:14px;font-weight:600;color:var(--ink);text-underline-offset:3px}
@media (prefers-reduced-motion:reduce){.video *{transition:none!important}}
@media (max-width:820px){.video .brief .grid{grid-template-columns:1fr}.video .pockets{grid-template-columns:1fr}.video .core{padding:18px 16px 20px}}
`;

const PLATFORMS = [["", "Pick one"], ["tiktok", "TikTok"], ["reels", "Instagram Reels"], ["shorts", "YouTube Shorts"], ["youtube", "YouTube (horizontal)"], ["other", "Somewhere else"]];
const FORMAT = { vertical: "vertical 9:16", youtube: "YouTube, horizontal 16:9" };
const STATE = { copying: "Copying", preparing: "Getting it ready", ready: "Ready", waiting: "Not ready yet", failed: "Couldn't get this one ready" };
const MODES = [["voice", "I'll add my own voiceover"], ["script", "Use my written script"], ["story", "No voice, tell it with my clips"]];
let h, q, unsaved, root, data = null, saved = { brief: null, script: "" }, dirty = { brief: false, script: false }, inflight = 0;
const notes = {};

const fmtDur = s => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
const fmtSize = b => b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e6 ? `${Math.round(b / 1e6)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`;
const $ = sel => root.querySelector(sel);

async function load() {
  const r = await fetch(q("/api/video"));
  if (!r.ok) throw new Error(r.status);
  data = await r.json();
}

function report() { unsaved((dirty.brief ? 1 : 0) + (dirty.script ? 1 : 0)); }

function formatLine() {
  const b = data.brief, p = $("#v-platform").value;
  if (b.format_by === "claude" && b.format) return [`Claude set the format to `, h("b", { text: FORMAT[b.format] || b.format }), `. Changing the platform keeps it.`];
  if (!p) return ["Pick a platform and the format follows it."];
  return ["Format follows the platform: ", h("b", { text: FORMAT[p === "youtube" ? "youtube" : "vertical"] })];
}

function briefDirty() {
  const s = saved.brief;
  dirty.brief = $("#v-platform").value !== (s.platform || "") || $("#v-goal").value !== s.goal || $("#v-avoid").value !== s.avoid;
  $("#v-format").replaceChildren(...formatLine());
  const n = $("#v-brief-note");
  if (dirty.brief) { n.className = "note pending"; n.textContent = "Not saved yet"; }
  else if (s.platform) { n.className = "note done"; n.textContent = "Saved. Claude uses it for the plan."; }
  else { n.className = "note"; n.textContent = ""; }
  $("#v-save-brief").disabled = !dirty.brief || !$("#v-platform").value;
  report();
}

async function saveBrief() {
  const btn = $("#v-save-brief");
  btn.disabled = true;
  const body = { platform: $("#v-platform").value, goal: $("#v-goal").value, avoid: $("#v-avoid").value };
  const r = await fetch(q("/api/video/brief"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const n = $("#v-brief-note");
  if (!r.ok) { n.className = "note bad"; n.textContent = "Couldn't save. Check the platform is picked, then try again."; btn.disabled = false; return; }
  data.brief = (await r.json()).brief;
  saved.brief = { platform: data.brief.platform, goal: data.brief.goal, avoid: data.brief.avoid };
  briefDirty();
}

async function saveScript() {
  const t = $("#v-script").value, n = $("#v-script-note");
  if (t === saved.script) { dirty.script = false; report(); return; }
  const r = await fetch(q("/api/video/script"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: t }) });
  if (!r.ok) { n.className = "note bad"; n.textContent = "Too long to save. Keep it under 20,000 characters."; return; }
  saved.script = t; dirty.script = false; report();
  const words = t.trim() ? t.trim().split(/\s+/).length : 0;
  n.className = "note done"; n.textContent = words ? (n => `Saved. About ${n} ${n === 1 ? "second" : "seconds"} read aloud.`)(Math.max(1, Math.round(words / 2.6))) : "Saved.";
}

async function saveMode(m) {
  await fetch(q("/api/video/mode"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ vo_mode: m }) });
}

function send(pocket, file) {
  const own = pocket === "music" ? $("#v-music-own").checked : pocket === "kit" ? $("#v-kit-own").checked : false;
  const url = q("/api/video/upload") + `&pocket=${pocket}&name=${encodeURIComponent(file.name)}` + (own ? "&own=1" : "");
  return new Promise(done => {
    const x = new XMLHttpRequest();
    const live = { name: file.name, state: "copying", size: file.size, pct: 0 };
    (notes[pocket] = notes[pocket] || { up: [] }).up.push(live);
    x.upload.onprogress = e => { live.pct = e.lengthComputable ? e.loaded / e.total : 0; drawLists(); };
    x.onload = x.onerror = () => {
      notes[pocket].up = notes[pocket].up.filter(u => u !== live);
      let msg = "";
      try { msg = JSON.parse(x.responseText).error || ""; } catch {}
      if (x.status !== 200) notes[pocket].bad = `${file.name}: ${msg || "Couldn't add this file. Try again."}`;
      done();
    };
    x.open("POST", url);
    x.setRequestHeader("Content-Type", "application/octet-stream");
    x.send(file);
  });
}

async function sendAll(pocket, files) {
  notes[pocket] = { up: [], bad: "" };
  inflight++;
  for (const f of files) {
    if (f.name.startsWith(".")) continue;
    await send(pocket, f);
    await refresh();
  }
  inflight--;
  await refresh();
}

async function entries(items) {
  const out = [];
  const walk = async e => {
    if (!e) return;
    if (e.isFile) out.push(await new Promise((ok, no) => e.file(ok, no)));
    else if (e.isDirectory) {
      const rd = e.createReader();
      for (let batch; (batch = await new Promise((ok, no) => rd.readEntries(ok, no))).length;) for (const c of batch) await walk(c);
    }
  };
  for (const it of [...items].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry())) await walk(it);
  return out;
}

function dropZone(pocket, title, sub, accept) {
  const input = h("input", { type: "file", multiple: true, accept, "data-pocket": pocket, "aria-label": title,
    onchange: e => { const fs = [...e.target.files]; e.target.value = ""; sendAll(pocket, fs); } });
  const zone = h("label", { class: "drop" }, h("strong", { text: title }), h("span", { text: sub }), input);
  zone.addEventListener("dragover", e => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", async e => {
    e.preventDefault(); zone.classList.remove("over");
    const fs = e.dataTransfer.items && e.dataTransfer.items.length && e.dataTransfer.items[0].webkitGetAsEntry
      ? await entries(e.dataTransfer.items) : [...e.dataTransfer.files];
    sendAll(pocket, fs);
  });
  return zone;
}

const icon = kind => {
  const d = { video: "M3 5.5h8v7H3zM11 8l4-2.5v7L11 10", audio: "M6 12.5V4l7-1.5V11M6 12.5a2 2 0 1 1-2-2 2 2 0 0 1 2 2zm7-1.5a2 2 0 1 1-2-2 2 2 0 0 1 2 2z",
    font: "M4 13l4-10 4 10M5.6 9h4.8", doc: "M5 2.5h5l3 3V15H5zM10 2.5v3h3" }[kind];
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("width", "18"); s.setAttribute("height", "18"); s.setAttribute("viewBox", "0 0 18 18"); s.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", d); p.setAttribute("fill", "none"); p.setAttribute("stroke", "currentColor"); p.setAttribute("stroke-width", "1.3");
  p.setAttribute("stroke-linejoin", "round"); p.setAttribute("stroke-linecap", "round");
  s.append(p);
  return s;
};

function item(pocket, x, kind, extra) {
  const meta = x.state === "copying" && x.pct != null ? `${Math.round(x.pct * 100)}%` : x.duration ? fmtDur(x.duration) : x.size != null ? fmtSize(x.size) : "";
  return h("li", { class: "item", "data-pocket": pocket, "data-name": x.name },
    h("span", { class: "ico" }, extra && extra.img ? h("img", { src: extra.img, alt: "" }) : icon(kind)),
    h("span", { class: "who" }, extra && extra.href ? h("a", { class: "doc n", href: extra.href, download: x.name, "data-name": x.name, text: x.name })
      : h("span", { class: "n", text: x.name }), meta ? h("span", { class: "m", text: meta }) : null),
    h("span", { class: "state", "data-s": x.state, text: STATE[x.state] || "" }));
}

function list(pocket, rows, kind, extra) {
  const up = ((notes[pocket] || {}).up || []).filter(u => !rows.some(r => r.name === u.name && r.state === "ready"));
  const all = [...rows.filter(r => !up.some(u => u.name === r.name)), ...up];
  return all.length ? h("ul", { class: "items" }, all.map(x => item(pocket, x, kind, extra && extra(x)))) : null;
}

function noteFor(pocket) {
  const bad = (notes[pocket] || {}).bad;
  return h("p", { class: "note" + (bad ? " bad" : ""), "data-pocket-note": pocket, role: bad ? "alert" : null, text: bad || "" });
}

function drawLists() {
  if (!data) return;
  const run = data.ingest.live ? h("div", { class: "run" }, h("span", { text: `Getting your clips ready · ${data.ingest.done} of ${data.ingest.total} done` }),
    h("div", { class: "bar" }, h("i", { style: `transform:scaleX(${data.ingest.total ? data.ingest.done / data.ingest.total : 0})` }))) : null;
  $("#v-raw-list").replaceChildren(...[noteFor("raw"), run, list("raw", data.raw, "video")].filter(Boolean));
  $("#v-vo-list").replaceChildren(...[noteFor("vo"), list("vo", data.vo, "audio")].filter(Boolean));
  $("#v-music-list").replaceChildren(...[noteFor("music"), list("music", data.music, "audio")].filter(Boolean));
  const jobImg = x => x.state === "ready" ? { img: q("/job/input/kit/logo/" + encodeURIComponent(x.name)) } : null;
  $("#v-kit-list").replaceChildren(...[noteFor("kit"), list("kit", data.kit.logo, "image", jobImg), list("kit", data.kit.fonts, "font"),
    list("kit", data.kit.docs, "doc", x => x.url ? { href: q(x.url.split("/").map((p, i) => i < 4 ? p : encodeURIComponent(p)).join("/")) } : null)].filter(Boolean));
  drawStuff();
}

function drawStuff() {
  const s = data.stuff, parts = [];
  if (s.logo_url) parts.push(h("img", { src: q(s.logo_url.split("/").map((p, i) => i < 5 ? p : encodeURIComponent(p)).join("/")), alt: "Your logo" }));
  for (const c of s.colours) parts.push(h("span", { class: "sw", style: `background:${/^#[0-9A-Fa-f]{6}$/.test(c) ? c : "#FFFFFF"}`, title: c }));
  const words = [s.fonts.length ? `Fonts: ${s.fonts.join(", ")}` : "", s.music ? `${s.music} music ${s.music === 1 ? "track" : "tracks"}` : "",
    s.intro ? "Intro" : "", s.outro ? "Outro" : ""].filter(Boolean);
  $("#v-stuff").replaceChildren(h("h3", { text: "From Your stuff" }),
    parts.length || words.length ? h("div", { class: "row" }, parts, words.length ? h("span", { text: words.join(" · ") }) : null)
      : h("p", { class: "hint", text: "Nothing in Your stuff yet. Add your logo, colours and fonts once and every video uses them." }),
    h("a", { href: "#stuff", text: "Change these in Your stuff" }));
}

function render() {
  const b = data.brief;
  saved.brief = { platform: b.platform, goal: b.goal, avoid: b.avoid };
  saved.script = data.script;
  const brief = h("section", { class: "shell brief", "aria-labelledby": "v-brief-h" }, h("div", { class: "core" },
    h("span", { class: "eyebrow", text: "Brief" }),
    h("h2", { id: "v-brief-h", text: "What is this video for?" }),
    h("div", { class: "grid" },
      h("label", { class: "f" }, "Platform", h("select", { id: "v-platform", onchange: briefDirty },
        PLATFORMS.map(([v, t]) => h("option", { value: v, selected: v === (b.platform || ""), text: t })))),
      h("label", { class: "f" }, "What's this video for?", h("textarea", { id: "v-goal", maxlength: "500", rows: "3", oninput: briefDirty,
        placeholder: "Show how wild the rafting trip was" })),
      h("label", { class: "f" }, "Anything to avoid?", h("textarea", { id: "v-avoid", maxlength: "500", rows: "3", oninput: briefDirty,
        placeholder: "No shots of other people's faces" }))),
    h("p", { class: "fmt", id: "v-format" }),
    h("div", { class: "act" }, h("button", { type: "button", class: "btn", id: "v-save-brief", onclick: saveBrief, text: "Save brief" }),
      h("span", { class: "note", id: "v-brief-note", "aria-live": "polite" }))));
  const raw = h("section", { class: "shell pocket raw", "data-pocket": "raw", "aria-labelledby": "v-raw-h" }, h("div", { class: "core" },
    h("h2", { id: "v-raw-h", text: "Raw footage" }),
    h("p", { class: "hint", text: "Drop clips or a whole folder. Already on your Mac? Ask Claude in the chat to choose a folder; Claude only reads it, never moves or deletes anything." }),
    dropZone("raw", "Drop clips or a folder here", "Videos from any phone or camera", ".mov,.mp4,.m4v,video/*"),
    h("div", { id: "v-raw-list" })));
  const audio = h("section", { class: "shell pocket", "data-pocket": "audio", "aria-labelledby": "v-audio-h" }, h("div", { class: "core" },
    h("h2", { id: "v-audio-h", text: "Audio" }),
    h("div", { class: "sub" }, h("h3", { text: "Voiceover" }),
      dropZone("vo", "Drop a voiceover", "A voice memo from your phone is fine", ".m4a,.mp3,.wav,audio/*"), h("div", { id: "v-vo-list" })),
    h("div", { class: "sub" }, h("h3", { text: "Music for this video" }),
      h("label", { class: "own" }, h("input", { type: "checkbox", id: "v-music-own" }), "I own this music or have the rights to use it"),
      dropZone("music", "Drop a music track", "MP3, M4A or WAV", ".mp3,.m4a,.wav,audio/*"), h("div", { id: "v-music-list" })),
    h("div", { class: "sub" }, h("h3", { text: "No voiceover? Paste a script" }),
      h("textarea", { id: "v-script", rows: "5", "aria-label": "Script", placeholder: "Write what the video should say, line by line",
        oninput: () => { dirty.script = $("#v-script").value !== saved.script; report(); }, onblur: saveScript }),
      h("span", { class: "note", id: "v-script-note", "aria-live": "polite" }),
      h("fieldset", { class: "modes" }, h("legend", { text: "How should this video be told?" }),
        MODES.map(([v, t]) => h("label", {}, h("input", { type: "radio", name: "v-mode", value: v, checked: data.vo_mode === v, onchange: () => saveMode(v) }), t))))));
  const assets = h("section", { class: "shell pocket", "data-pocket": "assets", "aria-labelledby": "v-assets-h" }, h("div", { class: "core" },
    h("h2", { id: "v-assets-h", text: "Assets" }),
    h("p", { class: "hint", text: "Logos, fonts or notes just for this video." }),
    h("label", { class: "own" }, h("input", { type: "checkbox", id: "v-kit-own" }), "The fonts I add are mine or I have the rights"),
    dropZone("kit", "Drop logos, fonts or docs", "PNG or JPG images, TTF or OTF fonts, PDF, TXT or MD notes", ".png,.jpg,.jpeg,.ttf,.otf,.pdf,.txt,.md"),
    h("div", { id: "v-kit-list" }),
    h("div", { class: "stuffstrip", id: "v-stuff" })));
  root.replaceChildren(h("section", { class: "wrap video", id: "video" },
    h("div", {}, h("h1", { text: "Your video" }),
      h("p", { class: "lede", text: "Tell Claude what this one is for, then drop everything for it into its pocket. Nothing here is moved or deleted." })),
    brief, h("div", { class: "pockets" }, raw, audio, assets)));
  $("#v-goal").value = b.goal || "";
  $("#v-avoid").value = b.avoid || "";
  $("#v-script").value = data.script || "";
  briefDirty();
  drawLists();
}

async function refresh() {
  await load();
  if (!root.querySelector("#video")) return render();
  if (!dirty.brief) {
    saved.brief = { platform: data.brief.platform, goal: data.brief.goal, avoid: data.brief.avoid };
    if (document.activeElement && !root.contains(document.activeElement)) {
      $("#v-platform").value = data.brief.platform || ""; $("#v-goal").value = data.brief.goal; $("#v-avoid").value = data.brief.avoid;
    }
    briefDirty();
  }
  drawLists();
}

export default {
  css,
  async mount(el, ctx) {
    ({ h, q, unsaved } = ctx);
    root = el;
    await load();
    render();
  },
  refresh,
  running() { return !!data && (data.ingest.live || inflight > 0 || data.raw.some(x => x.state === "copying")); },
};
