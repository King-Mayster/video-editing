// Your stuff (top-bar link): the brand kit (uploads, colours), the Inspiration board and What I learned. Saved on this Mac, used in every video.
const css = `
.stuff{--ease:cubic-bezier(.32,.72,0,1);--shell:#F6F6F8;--hair:#E9E9EE}
.stuff .tabs{display:flex;gap:4px;padding:4px;border-radius:999px;background:var(--shell);box-shadow:inset 0 0 0 1px var(--hair);align-self:flex-start;max-width:100%;overflow-x:auto}
.stuff .tabs button{min-height:40px;padding:0 16px;border:0;border-radius:999px;background:transparent;font-size:14px;font-weight:600;color:var(--muted);cursor:pointer;white-space:nowrap;transition:background .35s var(--ease),color .35s var(--ease)}
.stuff .tabs button[aria-selected=true]{background:#FFFFFF;color:var(--ink);box-shadow:0 1px 2px rgba(23,23,27,.08)}
.stuff .kinds{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:18px}
.stuff .shell{padding:6px;border-radius:22px;background:var(--shell);box-shadow:inset 0 0 0 1px var(--hair)}
.stuff .core{height:100%;box-sizing:border-box;border-radius:16px;background:#FFFFFF;padding:20px;display:flex;flex-direction:column;gap:12px;box-shadow:0 1px 2px rgba(23,23,27,.04),0 8px 24px -12px rgba(23,23,27,.08)}
.stuff h2{margin:0;font-size:17px;font-weight:600;letter-spacing:-.01em}
.stuff .hint{margin:0;font-size:13px;color:var(--muted)}
.stuff .own{display:flex;align-items:center;gap:10px;min-height:44px;font-size:14px;cursor:pointer}
.stuff .own input{width:18px;height:18px;accent-color:var(--ink)}
.stuff .drop{position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;min-height:84px;padding:14px;border-radius:14px;border:1.5px dashed #CFCFD6;background:#FCFCFD;text-align:center;cursor:pointer;transition:background .35s var(--ease),border-color .35s var(--ease)}
.stuff .drop:hover,.stuff .drop.over{background:#F4F4F7;border-color:var(--ink)}
.stuff .drop:focus-within{outline:2px solid var(--accent);outline-offset:2px}
.stuff .drop strong{font-size:14px;font-weight:600}.stuff .drop span{font-size:12px;color:var(--muted)}
.stuff .drop input{position:absolute;inset:0;opacity:0;cursor:pointer;width:100%}
.stuff p.note:empty{display:none}
.stuff textarea{font:inherit}
.stuff .note{margin:0;font-size:13px;font-weight:500;color:var(--muted);min-height:0}
.stuff .note.bad{color:var(--accent)}.stuff .note.done{color:var(--ok)}
.stuff ul.kl{list-style:none;margin:0;padding:0;display:flex;flex-direction:column}
.stuff .kitem{display:flex;align-items:center;gap:10px;padding:8px 0;border-top:1px solid #F0F0F3;font-size:14px;min-width:0}
.stuff .kitem:first-child{border-top:0}
.stuff .kitem .n{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600}
.stuff .kitem .m{font-size:12px;color:var(--muted);flex:none}
.stuff img.thumb{flex:none;width:40px;height:40px;border-radius:9px;object-fit:contain;background:var(--soft)}
.stuff .cur{font-size:11px;font-weight:600;padding:1px 8px;border-radius:999px;background:#E3F1EC;color:var(--ok);flex:none}
.stuff .cols{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.stuff .col{display:flex;align-items:center;gap:6px}
.stuff .col input[type=color]{width:44px;height:44px;border:1px solid #D6D6DC;padding:2px;border-radius:12px;background:#FFFFFF;cursor:pointer}
.stuff .col button,.stuff .ghost{min-height:36px;padding:0 12px;border-radius:999px;border:1px solid #D6D6DC;background:#FFFFFF;font-size:13px;font-weight:600;cursor:pointer}
.stuff .btn{min-height:44px;padding:0 20px;border-radius:999px;border:0;background:var(--ink);color:#FFFFFF;font-weight:600;cursor:pointer;transition:transform .4s var(--ease)}
.stuff .btn:active{transform:scale(.98)}.stuff .btn:disabled{background:#EDEDF0;color:var(--muted);cursor:default}
.stuff .rules{display:flex;flex-direction:column;gap:18px}
.stuff article.rule .rhead{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap}
.stuff article.rule .seen{font-size:12px;font-weight:600;color:var(--muted)}
.stuff article.rule p.txt{margin:0;font-size:15px;line-height:1.5;max-width:64ch}
.stuff .frames{display:flex;gap:10px;overflow-x:auto;padding-bottom:2px}
.stuff figure{margin:0;flex:none;display:flex;flex-direction:column;gap:4px;width:112px}
.stuff img.frame{width:112px;aspect-ratio:9/16;object-fit:cover;border-radius:10px;background:var(--soft)}
.stuff figcaption{font-size:11px;color:var(--muted);line-height:1.3}
.stuff .grade{display:flex;flex-direction:column;gap:4px;padding:10px 12px;border-radius:12px;background:#FFF6E8;font-size:13px;color:#6E4A00}
.stuff .grade label{display:flex;align-items:center;gap:8px;min-height:36px;font-weight:600;cursor:pointer}
.stuff .rbtns{display:flex;gap:8px;flex-wrap:wrap}
.stuff button.ok{min-height:40px;padding:0 16px;border-radius:999px;font-size:14px;font-weight:600;cursor:pointer;background:#FFFFFF;color:var(--ink);border:1px solid var(--ink);transition:background .35s var(--ease)}
.stuff button.ok[aria-pressed=true]{background:#E3F1EC;color:var(--ok);border-color:#BFDDD1}
.stuff button.fix{min-height:40px;padding:0 16px;border-radius:999px;font-size:14px;font-weight:600;cursor:pointer;background:transparent;border:1px solid #D6D6DC}
.stuff .fixbox{display:flex;flex-direction:column;gap:8px}
.stuff .fixbox textarea{width:100%;min-height:72px;border:1px solid #D9D9DF;border-radius:12px;padding:10px 12px;font-size:14px;resize:vertical}
.stuff .fixbox textarea:focus{outline:none;border-color:var(--ink);box-shadow:0 0 0 3px rgba(23,23,27,.08)}
.stuff .rnote{margin:0;font-size:13px;font-weight:500;color:var(--muted)}
.stuff .rnote.done{color:var(--ok)}.stuff .rnote.bad{color:var(--accent)}
.stuff .empty{margin:0;font-size:15px;color:var(--muted)}
.stuff .pockets{display:grid;grid-template-columns:1fr 1fr;gap:18px;align-items:start}
.stuff .count{margin:0;font-size:14px;font-weight:600}
.stuff .count span{font-weight:500;color:var(--muted)}
.stuff ul.cards{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:10px}
.stuff article.card{display:flex;gap:12px;padding:10px;border-radius:14px;background:#FCFCFD;box-shadow:inset 0 0 0 1px #EFEFF3;min-width:0}
.stuff .cthumb{flex:none;width:54px;aspect-ratio:9/16;border-radius:9px;object-fit:cover;background:#E9E9EE}
.stuff .cbody{flex:1;min-width:0;display:flex;flex-direction:column;gap:6px}
.stuff .ctop{display:flex;align-items:center;gap:8px;min-width:0}
.stuff .ctop .n{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:14px;font-weight:600}
.stuff .chip{flex:none;font-size:11px;font-weight:600;padding:2px 8px;border-radius:999px;background:#EDEDF0;color:var(--muted)}
.stuff .chip[data-state=studied]{background:#E3F1EC;color:var(--ok)}
.stuff .chip[data-state=studying]{background:#FFF6E8;color:#6E4A00}
.stuff textarea.cnote{width:100%;box-sizing:border-box;min-height:52px;border:1px solid #E1E1E6;border-radius:10px;padding:8px 10px;font-size:13px;resize:vertical;background:#FFFFFF}
.stuff textarea.cnote:focus{outline:none;border-color:var(--ink);box-shadow:0 0 0 3px rgba(23,23,27,.08)}
.stuff .crow{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:28px}
.stuff .csaved{font-size:12px;font-weight:600;color:var(--ok)}
.stuff button.rm{min-height:32px;padding:0 12px;border-radius:999px;border:1px solid #D6D6DC;background:#FFFFFF;font-size:12px;font-weight:600;cursor:pointer;margin-left:auto}
.stuff .partial{margin:0;padding:10px 14px;border-radius:12px;background:#FFF6E8;color:#6E4A00;font-size:14px;font-weight:500}
.stuff .pills{display:flex;gap:6px;flex-wrap:wrap}
.stuff .from,.stuff .bases{font-size:12px;font-weight:600;padding:2px 10px;border-radius:999px;background:#F1F1F4;color:var(--ink)}
.stuff .bases{background:transparent;box-shadow:inset 0 0 0 1px #E1E1E6;color:var(--muted)}
.stuff button.undo{min-height:40px;padding:0 16px;border-radius:999px;font-size:14px;font-weight:600;cursor:pointer;background:transparent;border:1px solid #D6D6DC}
.stuff article.lnote .core{background:#FCFCFD;box-shadow:none}
.stuff .previews{display:flex;gap:12px;flex-wrap:wrap}
.stuff img.preview{width:150px;aspect-ratio:9/16;object-fit:cover;border-radius:12px;background:var(--soft);box-shadow:0 1px 2px rgba(23,23,27,.08)}
@media (prefers-reduced-motion:reduce){.stuff *{transition:none!important}}
@media (max-width:720px){.stuff .kinds,.stuff .pockets{grid-template-columns:1fr}.stuff .core{padding:16px}}
`;

const KINDS = [
  ["logo", "Logo", "PNG or JPG, up to 10 MB. The newest one is used.", ".png,.jpg,.jpeg", false],
  ["fonts", "Fonts", "TTF or OTF.", ".ttf,.otf", true],
  ["music", "Music", "MP3, M4A or WAV.", ".mp3,.m4a,.wav,audio/*", true],
  ["intro", "Intro", "A short MP4 or MOV.", ".mp4,.mov", false],
  ["outro", "Outro", "A short MP4 or MOV.", ".mp4,.mov", false],
  ["overlays", "Overlays", "PNG with a see-through background.", ".png", false],
];
const POCKETS = [
  ["past", "My past posts", "Your own videos, as you posted them. I learn your pace, your captions and your look from these."],
  ["inspo", "Creators I like", "Save the video to your Mac first (TikTok: Share → Save video, or screen-record it full-screen: long-press the video → Clear display, then record), then drop it here. Their watermark and the app's buttons are ignored. If you have a link, put it in the note."],
];
const CHIP = { studied: "Studied", studying: "Studying", skipped: "Not studied this time", new: "Not studied yet", copying: "Copying" };
const FROM = { past: "From your own posts", inspo: "Borrowed from creators you like (the idea, not their look)", both: "Both" };
const INSPO_ONLY = "From other creators alone I learn how captions and hooks look, not your pace: pacing comes from your own posts.";
let h, q, root, data = null, tab = "uploads", colours = [], coloursSaved = [], unsaved;
const notes = {}, ruleNotes = {}, fixing = new Set(), fixText = {}, gradeYes = {}, draft = {}, saved = new Set();
const $ = s => root.querySelector(s);
const enc = u => u.split("/").map((p, i) => i < 4 ? p : encodeURIComponent(p)).join("/");
const size = b => b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e6 ? `${Math.round(b / 1e6)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`;
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

async function load() {
  const r = await fetch(q("/api/stuff"));
  if (!r.ok) throw new Error(r.status);
  data = await r.json();
}

const post = (path, body) => fetch(q(path), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const errorOf = async res => { try { return (await res.clone().json()).error || ""; } catch { return ""; } };

function sendFile(kind, file) {
  const own = $(`#s-own-${kind}`) ? $(`#s-own-${kind}`).checked : false;
  return new Promise(done => {
    const x = new XMLHttpRequest();
    x.onload = x.onerror = () => {
      let msg = "";
      try { msg = JSON.parse(x.responseText).error || ""; } catch {}
      if (x.status !== 200) notes[kind] = { bad: true, text: `${file.name}: ${msg || "Couldn't add this file. Try again."}` };
      done();
    };
    x.open("POST", q("/api/stuff/upload") + `&kind=${kind}&name=${encodeURIComponent(file.name)}` + (own ? "&own=1" : ""));
    x.setRequestHeader("Content-Type", "application/octet-stream");
    x.send(file);
  });
}

async function sendAll(kind, files) {
  notes[kind] = { bad: false, text: files.length ? "Adding..." : "" };
  draw();
  for (const f of files) if (!f.name.startsWith(".")) await sendFile(kind, f);
  if (!notes[kind].bad) notes[kind] = { bad: false, text: "" };
  await load();
  draw();
}

function drop(kind, accept, label) {
  const input = h("input", { type: "file", multiple: kind !== "logo", accept, "data-kind": kind, "aria-label": `Add ${label.toLowerCase()}`,
    onchange: e => { const fs = [...e.target.files]; e.target.value = ""; sendAll(kind, fs); } });
  const z = h("label", { class: "drop" }, h("strong", { text: `Drop ${label.toLowerCase()} here` }), h("span", { text: "or click to choose" }), input);
  z.addEventListener("dragover", e => { e.preventDefault(); z.classList.add("over"); });
  z.addEventListener("dragleave", () => z.classList.remove("over"));
  z.addEventListener("drop", e => { e.preventDefault(); z.classList.remove("over"); sendAll(kind, [...e.dataTransfer.files]); });
  return z;
}

const kindNote = kind => { const n = notes[kind] || {}; return h("p", { class: "note" + (n.bad ? " bad" : ""), "data-kind-note": kind, role: n.bad ? "alert" : null, text: n.text || "" }); };

function kindCard([kind, label, hint, accept, own]) {
  const items = data.kit.items[kind] || [];
  return h("section", { class: "shell", "data-kind-card": kind }, h("div", { class: "core" },
    h("h2", { text: label }), h("p", { class: "hint", text: hint }),
    own ? h("label", { class: "own" }, h("input", { type: "checkbox", id: `s-own-${kind}` }), `I own this ${kind === "fonts" ? "font" : "music"} or have the rights to use it`) : null,
    drop(kind, accept, label), kindNote(kind),
    items.length ? h("ul", { class: "kl" }, items.map(x => h("li", { class: "kitem", "data-kind": kind, "data-name": x.name },
      x.url ? h("img", { class: "thumb", "data-kind": kind, src: q(enc(x.url)), alt: "" }) : null,
      h("span", { class: "n", text: x.name }),
      kind === "logo" && x.current ? h("span", { class: "cur", text: "In use" }) : null,
      h("span", { class: "m", text: x.state === "copying" ? "Copying" : size(x.size) })))) : null));
}

function coloursCard() {
  const dirty = JSON.stringify(colours) !== JSON.stringify(coloursSaved);
  unsaved(dirty ? 1 : 0);
  return h("section", { class: "shell", "data-kind-card": "colours" }, h("div", { class: "core" },
    h("h2", { text: "Brand colours" }), h("p", { class: "hint", text: "Used for titles and highlighted words." }),
    h("div", { class: "cols" }, colours.map((c, i) => h("span", { class: "col" },
      h("input", { type: "color", class: "s-colour", value: c.toLowerCase(), "aria-label": `Colour ${i + 1}`,
        onchange: e => { colours[i] = e.target.value.toUpperCase(); draw(); } }),
      h("button", { type: "button", "aria-label": `Remove colour ${i + 1}`, onclick: () => { colours.splice(i, 1); draw(); }, text: "Remove" }))),
      colours.length < 12 ? h("button", { type: "button", class: "ghost", onclick: () => { colours.push("#17171B"); draw(); }, text: "Add a colour" }) : null),
    h("div", { class: "rbtns" }, h("button", { type: "button", class: "btn", id: "s-save-colours", disabled: !dirty, text: "Save colours",
      onclick: async () => { const r = await post("/api/stuff/colours", { colours }); if (r.ok) { coloursSaved = [...colours]; draw(); } } }))));
}

async function saveNote(c, text) {
  if (text === c.note) return;
  const res = await post("/api/stuff/note", { id: c.id, note: text });
  if (res.ok) { saved.add(c.id); delete draft[c.id]; } else ruleNotes["c:" + c.id] = await errorOf(res) || "Couldn't save that note. Try again.";
  await load();
  draw();
}

async function removeCard(c) {
  await post("/api/stuff/remove", { id: c.id });
  saved.delete(c.id);
  await load();
  draw();
}

function boardCard(c) {
  if (c.state === "copying") return h("li", {}, h("article", { class: "card", "data-name": c.name, "data-state": "copying" }, h("div", { class: "cthumb" }),
    h("div", { class: "cbody" }, h("div", { class: "ctop" }, h("span", { class: "n", text: c.name }), h("span", { class: "chip", text: CHIP.copying })))));
  const ta = h("textarea", { class: "cnote", maxlength: "300", placeholder: "What do you like about it?", "aria-label": `What you like about ${c.name}`,
    "data-id": c.id, oninput: e => { draft[c.id] = e.target.value; saved.delete(c.id); }, onblur: e => saveNote(c, e.target.value) });
  ta.value = draft[c.id] ?? c.note;
  const err = ruleNotes["c:" + c.id];
  return h("li", {}, h("article", { class: "card", "data-id": c.id, "data-name": c.name, "data-state": c.state },
    c.thumb ? h("img", { class: "cthumb", src: q(enc(c.thumb)), alt: `A frame from ${c.name}`, loading: "lazy" }) : h("div", { class: "cthumb", "aria-hidden": "true" }),
    h("div", { class: "cbody" },
      h("div", { class: "ctop" }, h("span", { class: "n", text: c.name }), h("span", { class: "chip", "data-state": c.state, text: CHIP[c.state] || CHIP.new })),
      ta,
      h("div", { class: "crow" }, err ? h("span", { class: "rnote bad", role: "alert", text: err }) : saved.has(c.id) ? h("span", { class: "csaved", text: "Saved" }) : h("span", {}),
        h("button", { type: "button", class: "rm", "aria-label": `Remove ${c.name}`, onclick: () => removeCard(c), text: "Remove" })))));
}

function inspoPanel() {
  const b = data.board || { past: [], inspo: [] };
  const ready = k => (b[k] || []).filter(c => c.state !== "copying").length;
  const n = ready("past") + ready("inspo");
  const st = b.studying;
  return h("div", { class: "rules" },
    h("p", { class: "count" }, n ? `${plural(n, "video")}. ` : "No videos yet. ", h("span", { text: "One is enough to start; more makes the rules surer." })),
    st ? h("p", { class: "partial", text: `Studying ${Math.min(st.done + 1, st.total)} of ${st.total}` }) : null,
    h("div", { class: "pockets" }, POCKETS.map(([kind, label, hint]) => h("section", { class: "shell", "data-pocket": kind }, h("div", { class: "core" },
      h("h2", { text: label }), h("p", { class: "hint", text: hint }),
      kind === "inspo" && !ready("past") ? h("p", { class: "hint", text: INSPO_ONLY }) : null,
      drop(kind, ".mp4,.mov,video/mp4,video/quicktime", label === "My past posts" ? "Your videos" : "Their videos"), kindNote(kind),
      (b[kind] || []).length ? h("ul", { class: "cards" }, b[kind].map(boardCard)) : null)))));
}

function groups(kind) {
  const by = new Map();
  for (const s of data.learned) for (const r of s[kind]) {
    if (!by.has(r.key)) by.set(r.key, { ...r, members: [] });
    by.get(r.key).members.push({ style: s.style, sha: s.sha, approved: !!r.approved });
  }
  return [...by.values()].map(g => ({ ...g, approved: g.members.every(m => m.approved) }));
}

async function approve(g) {
  let bad = "";
  for (const m of g.members.filter(m => !m.approved)) {
    const res = await post("/api/stuff/rule_ok", { style: m.style, key: g.key, sha: m.sha, grade_yes: gradeYes[g.key] === true });
    if (!res.ok) bad = bad || await errorOf(res) || "Couldn't save that. Try again.";
  }
  ruleNotes[g.key] = bad ? { ok: false, text: bad } : { ok: true, text: "Saved to your style." };
  await load();
  draw();
}

async function undo(g) {
  let bad = "", note = "";
  for (const m of g.members.filter(m => m.approved)) {
    const res = await post("/api/stuff/rule_undo", { style: m.style, key: g.key });
    if (!res.ok) bad = bad || await errorOf(res) || "Couldn't undo that. Try again.";
    else { try { note = note || (await res.json()).note || ""; } catch {} }
  }
  ruleNotes[g.key] = bad ? { ok: false, text: bad } : { ok: true, text: note || "Undone. Your style is back to how it was." };
  await load();
  draw();
}

async function sendFix(g, id) {
  const res = await post("/api/stuff/rule_fix", { style: g.members[0].style, key: g.key, text: fixText[id] || "" });
  ruleNotes[id] = res.ok ? { ok: true, text: "Fix saved. Claude reads it next time it learns your style." } : { ok: false, text: "Write what should change first." };
  if (res.ok) { fixing.delete(id); fixText[id] = ""; }
  draw();
}

function fixBox(g, id, name) {
  return fixing.has(id) ? h("div", { class: "fixbox" },
    h("textarea", { "aria-label": `What should change about ${name.toLowerCase()}?`, placeholder: "What should change?", maxlength: "2000", "data-fix": id,
      oninput: e => { fixText[id] = e.target.value; } }),
    h("button", { type: "button", class: "btn send", onclick: () => sendFix(g, id), text: "Save fix" })) : null;
}

const fixBtn = id => h("button", { type: "button", class: "fix", "aria-expanded": fixing.has(id) ? "true" : "false", text: "Fix this",
  onclick: () => { fixing.has(id) ? fixing.delete(id) : fixing.add(id); draw(); } });
const noteLine = n => n ? h("p", { class: "rnote " + (n.ok ? "done" : "bad"), role: n.ok ? null : "alert", text: n.text }) : null;
const pills = g => h("div", { class: "pills" }, FROM[g.from] ? h("span", { class: "from", text: FROM[g.from] }) : null,
  g.members.length > 1 ? h("span", { class: "bases", text: "Talking and voiceover videos" }) : null);
const clock = t => `${Math.floor(t / 60)}:${String(Math.round(t % 60)).padStart(2, "0")}`;

function ruleCard(g) {
  return h("article", { class: "shell rule", "data-key": g.key }, h("div", { class: "core" },
    h("div", { class: "rhead" }, h("h2", { text: g.name }), h("span", { class: "seen", text: g.seen })),
    pills(g),
    h("p", { class: "txt", text: g.rule }),
    g.frames.length ? h("div", { class: "frames" }, g.frames.map(f => h("figure", {},
      h("img", { class: "frame", src: q(enc(f.url)), alt: `Frame from ${f.src}`, loading: "lazy" }),
      h("figcaption", { text: typeof f.t === "number" ? `${f.src}, ${clock(f.t)}` : f.src })))) : null,
    g.grade ? h("div", { class: "grade" }, g.approved ? "This one changes the colour of your footage. You said yes."
      : ["This one changes the colour of your footage. Nothing is colour graded unless you say yes.",
        h("label", {}, h("input", { type: "checkbox", class: "grade-yes", checked: gradeYes[g.key] === true, onchange: e => { gradeYes[g.key] = e.target.checked; } }),
          "Yes, change the colour of my footage")]) : null,
    h("div", { class: "rbtns" },
      h("button", { type: "button", class: "ok", "aria-pressed": g.approved ? "true" : "false", disabled: g.approved, text: g.approved ? "Right" : "Looks right",
        onclick: () => approve(g) }),
      g.approved ? h("button", { type: "button", class: "undo", onclick: () => undo(g), text: "Undo" }) : null,
      fixBtn(g.key)),
    fixBox(g, g.key, g.name), noteLine(ruleNotes[g.key])));
}

function noteCard(g) {
  const id = "n:" + g.key;
  return h("article", { class: "shell lnote", "data-key": g.key }, h("div", { class: "core" },
    h("div", { class: "rhead" }, h("h2", { text: g.key.replace(/-/g, " ").replace(/^./, c => c.toUpperCase()) }), h("span", { class: "seen", text: g.seen })),
    pills(g), h("p", { class: "txt", text: g.text }),
    h("div", { class: "rbtns" }, fixBtn(id)), fixBox(g, id, "this note"), noteLine(ruleNotes[id])));
}

function learnedPanel() {
  if (!data.learned.length) return h("p", { class: "empty", text: "Nothing learned yet. Add a few videos on the Inspiration tab, then ask Claude in the chat to learn your style." });
  const titles = data.learned.map(s => s.title);
  const partial = data.learned.find(s => s.partial);
  const stills = data.learned.flatMap(s => s.preview.map(p => ({ ...p, title: s.title })));
  const notesG = groups("notes");
  return h("div", { class: "rules" },
    h("h2", { text: `Your style, built on ${titles.length > 1 ? titles.slice(0, -1).join(", ") + " and " + titles.at(-1) : titles[0]}` }),
    partial ? h("p", { class: "partial", text: `First rules from ${plural(partial.sources, "video")}. ${partial.pending ? `Still studying ${partial.pending} more.` : "Still studying the rest."}` }) : null,
    stills.length ? h("section", { class: "shell" }, h("div", { class: "core" },
      h("div", { class: "previews" }, stills.map(p => h("img", { class: "preview", src: q(enc(p.url)) + `&v=${p.v}`, alt: `${p.title}: how your ${p.kind.replace(/-/g, " ")} will look` }))),
      h("p", { class: "hint", text: "How your captions will look. Updates when you approve a rule." }))) : null,
    h("p", { class: "lede", text: "Mark each rule as right, or fix it. When you're done, answer Claude in the chat." }),
    groups("rules").map(ruleCard),
    notesG.length ? [h("h2", { text: "Things I noticed" }), ...notesG.map(noteCard)] : null);
}

function draw() {
  const act = document.activeElement;
  const focus = act && root.contains(act) && act.tagName === "TEXTAREA" ? act.dataset.fix || (act.dataset.id ? "c:" + act.dataset.id : null) : null;
  const tabBtn = (id, label) => h("button", { type: "button", role: "tab", id: `s-tab-${id}`, "aria-selected": tab === id ? "true" : "false", text: label,
    onclick: () => { tab = id; draw(); } });
  const tabs = h("div", { class: "tabs", role: "tablist" }, tabBtn("uploads", "Your uploads"), tabBtn("inspo", "Inspiration"), tabBtn("learned", "What I learned"));
  const body = tab === "uploads" ? h("div", { class: "kinds", role: "tabpanel" }, coloursCard(), KINDS.map(kindCard))
    : h("div", { role: "tabpanel" }, tab === "inspo" ? inspoPanel() : learnedPanel());
  root.replaceChildren(h("section", { class: "wrap stuff", id: "stuff" },
    h("div", {}, h("h1", { text: "Your stuff" }),
      h("p", { class: "lede", text: "Your logo, colours, fonts and music, and the videos your style is learned from. Kept on your Mac, used in every video, kept if you ever reinstall." })),
    tabs, body));
  for (const k of fixing) {
    const t = root.querySelector(`textarea[data-fix="${CSS.escape(k)}"]`);
    if (t) { t.value = fixText[k] || ""; if (k === focus) t.focus(); }
  }
  if (focus && focus.startsWith("c:")) { const t = root.querySelector(`textarea.cnote[data-id="${CSS.escape(focus.slice(2))}"]`); if (t) t.focus(); }
}

export default {
  css,
  async mount(el, ctx) {
    ({ h, q, unsaved } = ctx);
    root = el;
    await load();
    colours = [...data.kit.colours];
    coloursSaved = [...colours];
    draw();
  },
  async refresh() {
    if (root.contains(document.activeElement) && document.activeElement.tagName === "TEXTAREA") return;
    await load();
    if (JSON.stringify(colours) === JSON.stringify(coloursSaved)) { colours = [...data.kit.colours]; coloursSaved = [...colours]; }
    draw();
  },
};
