// Clips screen (moved from index.html unchanged; lane A owns it). Styles are scoped under its .clips section.
const css = `
.clips .bar{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
.clips .pills{display:flex;gap:8px;flex-wrap:wrap}
.clips .pill{display:inline-flex;align-items:center;gap:8px;min-height:40px;padding:0 14px;border-radius:999px;cursor:pointer;font-size:14px;font-weight:500;background:#FFFFFF;border:1px solid #D6D6DC}
.clips .pill[aria-pressed=true]{background:var(--ink);color:#FFFFFF;border-color:var(--ink)}
.clips .pill .dot{width:8px;height:8px;border-radius:50%}
.clips .pill[aria-pressed=true] .dot{box-shadow:0 0 0 2px #FFFFFF}
.clips .pill .count{font-size:12px;font-weight:600;padding:1px 7px;border-radius:999px;background:var(--soft);color:#4A4A55}
.clips .pill[aria-pressed=true] .count{background:rgba(255,255,255,.18);color:#FFFFFF}
.clips .actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.clips #undo{min-height:44px;padding:0 12px;border:0;background:transparent;font-weight:500;text-decoration:underline;cursor:pointer}
.clips #undo:disabled{color:#8A8A94;cursor:default}
.clips #save{min-height:44px;padding:0 18px;border-radius:999px;border:0;font-weight:600;background:var(--accent);color:#FFFFFF;cursor:pointer}
.clips #save:disabled{background:#EDEDF0;color:var(--muted);cursor:default}
.clips #note{margin:-8px 0 0;min-height:21px;font-size:14px;font-weight:500;color:var(--muted)}
.clips #note.pending{color:var(--warn)}.clips #note.done{color:var(--ok)}
.clips .grid{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(188px,1fr));gap:18px}
.clips .card{--c:#C4C4CC;--chip:#F1F1F3;--chipink:#5B5B66;display:flex;flex-direction:column;border-radius:14px;overflow:hidden;background:#FFFFFF;border:1px solid var(--line);border-top:4px solid var(--c)}
.clips .card[data-label=talking-head]{--c:#0F766E;--chip:#E0F2EF;--chipink:#0F766E}
.clips .card[data-label=talking]{--c:#2B56A8;--chip:#E8EEFA;--chipink:#2B56A8}
.clips .card[data-label=b-roll]{--c:#7A4B8C;--chip:#F2EAF5;--chipink:#6A3D7B}
.clips .card[data-label=action]{--c:#C2620E;--chip:#FBEBDB;--chipink:#8F440B}
.clips .card[data-label=unusable]{--c:#8A8A94;--chip:#EDEDF0;--chipink:#4A4A55}
.clips .card[data-hidden=true]{opacity:.6}.clips .card[data-state=not_ready]{opacity:.7}
.clips .card[hidden]{display:none}
.clips .filmstrip{position:relative;display:grid;grid-template-columns:1fr 1fr;gap:2px;padding:0;border:0;background:var(--soft);cursor:pointer}
.clips .filmstrip:disabled{cursor:default}
.clips .card[data-shape=wide] .filmstrip{grid-template-columns:1fr}
.clips .frame,.clips .ph{width:100%;aspect-ratio:var(--ar,9/13);object-fit:contain;display:block;background:linear-gradient(180deg,#E9E9EC,#DADADF)}
.clips .dur{position:absolute;bottom:8px;right:8px;font-size:12px;font-weight:600;padding:2px 7px;border-radius:6px;background:rgba(15,15,18,.72);color:#FFFFFF}
.clips .hid{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;background:rgba(245,245,247,.7);font-weight:600;font-size:13px}
.clips .body{display:flex;flex-direction:column;gap:6px;padding:12px 12px 14px;flex:1}
.clips .meta{display:flex;align-items:center;justify-content:space-between;gap:8px}
.clips .chip{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600;padding:2px 8px;border-radius:999px;background:var(--chip);color:var(--chipink)}
.clips .chip .dot{width:7px;height:7px;border-radius:50%;background:var(--c)}
.clips .state{font-size:12px;font-weight:500;color:var(--muted)}
.clips .card[data-state=done] .state{color:var(--ok)}
.clips .live{display:inline-block;width:6px;height:6px;margin-right:5px;border-radius:50%;background:var(--accent);animation:pulse 1.6s ease-in-out infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.3}}
@media (prefers-reduced-motion:reduce){.clips .live{animation:none}}
.clips .name{font-size:14px;font-weight:600;line-height:1.3}
.clips .rename-input{width:100%;min-height:34px;padding:4px 8px;border:1px solid #B9B9C2;border-radius:8px;font-size:14px;font-weight:600}
.clips .rows{display:flex;flex-direction:column;gap:28px}
.clips .row{display:flex;flex-direction:column;gap:12px}
.clips .row[hidden]{display:none}
.clips .rowhead{margin:0;font-size:15px;font-weight:600;color:var(--ink)}
.clips .rowhead button{display:flex;align-items:center;gap:8px;width:100%;min-height:44px;padding:0;border:0;background:none;font:inherit;color:inherit;text-align:left;cursor:pointer}
.clips .rowhead button::before{content:"";flex:none;width:7px;height:7px;border-right:2px solid currentColor;border-bottom:2px solid currentColor;transform:rotate(-45deg);transition:transform .15s}
.clips .rowhead button[aria-expanded=true]::before{transform:rotate(45deg)}
@media (prefers-reduced-motion:reduce){.clips .rowhead button::before{transition:none}}
.clips .grid[hidden]{display:none}
.clips #banner{margin:0;padding:12px 14px;border-radius:10px;background:#FBEBDB;color:var(--warn);font-size:14px;font-weight:500}
.clips #banner:empty{display:none}
.clips .quote{font-size:13px;line-height:1.35;font-style:italic;color:var(--ink)}
.clips .hint{font-size:12px;font-weight:600;color:var(--warn)}
.clips .reason{font-size:13px;line-height:1.35;color:var(--muted)}
.clips .pend{font-size:12px;font-weight:600;color:var(--warn)}
.clips .tools{display:flex;flex-wrap:wrap;gap:6px;margin-top:auto;padding-top:6px}
.clips .tools select{flex:1 1 100%;min-width:0;min-height:36px;border:1px solid #D6D6DC;border-radius:8px;background:#FFFFFF;font-size:13px;padding:0 4px}
.clips .tools button{flex:1 1 0;min-height:36px;padding:0 8px;border:1px solid #D6D6DC;border-radius:8px;background:#FFFFFF;font-size:13px;font-weight:500;cursor:pointer}
.clips dialog{border:0;border-radius:16px;padding:16px;max-width:min(92vw,720px);box-shadow:0 20px 60px rgba(0,0,0,.25)}
.clips dialog::backdrop{background:rgba(15,15,18,.5)}
.clips dialog video{display:block;max-width:100%;max-height:72vh;border-radius:10px;background:#000;margin:0 auto}
.clips .dhead{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:12px;font-weight:600}
.clips .dhead button{min-height:36px;padding:0 12px;border:1px solid #D6D6DC;border-radius:8px;background:#FFFFFF;cursor:pointer}
@media (max-width:720px){.clips .grid{grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:12px}}
`;

const NAMES = { "talking-head": "Talking head", talking: "Talking to camera", action: "Action", "b-roll": "B-roll", unusable: "Unusable" };
const ROWS = { ...NAMES, progress: "Not done yet" };
const DOTS = { "talking-head": "#0F766E", talking: "#2B56A8", "b-roll": "#7A4B8C", action: "#C2620E", unusable: "#8A8A94", progress: "#C4C4CC" };
const STATES = {  // chip word, card line; the server decides the state (code, from run files and logs)
  reviewing: ["Watching", () => `Claude is watching, ${data.review ? data.review.done : 0} of ${data.review ? data.review.total : 0}`],
  rewatching: ["Watching again", () => "Claude is watching this one again"],
  second_look: ["Second look", () => "Taking a second look, frame by frame"],
  preparing: ["Getting ready", () => "Getting it ready"],
  not_reviewed: ["Not reviewed", () => "Not reviewed yet"],
  not_ready: ["Not ready", () => "Not ready yet"],
  failed: ["Couldn't review", () => "Couldn't review this one"],
};
const HINTS = { failed: "Say: try that clip again", not_ready: "Say: get my clips ready" };
const LIVE = new Set(["reviewing", "rewatching", "second_look", "preparing"]);
const NARROW = matchMedia("(max-width:480px)");  // phone width: rows fold to their header line
const store = { get: k => { try { return JSON.parse(sessionStorage.getItem(k)); } catch { return null; } },
                set: (k, v) => { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch {} } };
let data = { clips: [], can_undo: false, review: null, running: false }, filter = "all", renaming = null, draft = null, message = "", busy = false;
const edits = new Map();
let h, q, unsaved, dlg, vid;

const mmss = s => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
const footage = s => s < 60 ? `${s} s` : `${Math.floor(s / 60)} min${s % 60 ? ` ${s % 60} s` : ""}`;
const view = c => ({
  ...c,
  label: edits.get("label:" + c.id) ?? c.label,
  name: edits.get("name:" + c.id) ?? c.name,
  hidden: edits.get("hidden:" + c.id) ?? c.hidden,
});
const rowOf = c => c.state === "done" ? c.label : "progress";

function edit(key, value, original) {
  if (value === original) edits.delete(key); else { edits.delete(key); edits.set(key, value); }
  message = "";
  render();
}

function shows(c) {
  if (filter === "all") return true;
  if (filter === "progress") return c.state !== "done";
  return c.state === "done" && c.label === filter;
}

function card(c, orig) {
  const done = c.state === "done";
  const pend = ["label", "name", "hidden"].filter(k => edits.has(k + ":" + c.id)).length;
  const frames = c.video
    ? [1, 2].map(n => h("img", { class: "frame", alt: "", loading: "lazy", src: q(`/frame/${encodeURIComponent(c.id)}/${n}`),
        onerror: e => e.target.replaceWith(h("span", { class: "ph" })) }))
    : [h("span", { class: "ph" }), h("span", { class: "ph" })];
  const nameEl = renaming === c.id
    ? h("input", { class: "rename-input", value: draft ?? c.name, maxlength: "120", "aria-label": "New name for " + c.name,
        oninput: e => { draft = e.target.value; },
        onkeydown: e => {
          if (e.key === "Enter") e.target.blur();
          if (e.key === "Escape") { renaming = null; draft = null; render(); }
        },
        onblur: e => {
          if (renaming !== c.id || !e.target.isConnected) return;
          renaming = null; draft = null;
          const v = e.target.value.trim().replace(/\s+/g, " ");
          if (v) edit("name:" + c.id, v, orig.name); else render();
        } })
    : h("span", { class: "name", text: c.name, title: c.summary || null });
  const shape = c.w && c.h ? { style: `--ar:${c.w}/${c.h}`, "data-shape": c.w > c.h ? "wide" : "tall" } : {};
  const [chipWord, line] = done ? [NAMES[c.label], () => c.reason] : STATES[c.state] || ["", () => ""];
  return h("li", { class: "card", "data-clip": c.id, "data-label": done ? c.label : "", "data-state": c.state,
      "data-hidden": String(!!c.hidden), hidden: !shows(c), ...shape },
    h("button", { type: "button", class: "filmstrip", disabled: !c.video, "aria-label": "Play " + c.name,
        onclick: () => play(c) },
      frames, c.duration ? h("span", { class: "dur", text: mmss(c.duration) }) : null,
      c.hidden ? h("span", { class: "hid", text: "Removed" }) : null),
    h("div", { class: "body" },
      h("div", { class: "meta" },
        h("span", { class: "chip" }, h("span", { class: LIVE.has(c.state) ? "live" : "dot", "aria-hidden": "true" }), chipWord),
        done ? h("span", { class: "state", text: "Done" }) : null),
      nameEl,
      done && c.quote ? h("span", { class: "quote", text: `“${c.quote}”` }) : null,
      h("span", { class: "reason", text: line() }),
      HINTS[c.state] ? h("span", { class: "hint", text: HINTS[c.state] }) : null,
      pend ? h("span", { class: "pend", text: pend === 1 ? "1 change not saved yet" : `${pend} changes not saved yet` }) : null,
      done ? h("div", { class: "tools" },
        h("select", { class: "relabel", "aria-label": "Label for " + c.name,
            onchange: e => edit("label:" + c.id, e.target.value, orig.label) },
          Object.entries(NAMES).map(([k, v]) => h("option", { value: k, selected: k === c.label, text: v }))),
        h("button", { type: "button", class: "rename", "aria-label": "Rename " + c.name,
            onclick: () => { renaming = c.id; draft = null; render(); const i = document.querySelector(".clips .rename-input"); i.focus(); i.select(); } }, "Rename"),
        h("button", { type: "button", class: "hide", "aria-label": (c.hidden ? "Put back " : "Remove ") + c.name,
            onclick: () => edit("hidden:" + c.id, !c.hidden, orig.hidden) }, c.hidden ? "Put back" : "Remove")) : null));
}

function render() {
  const all = data.clips.map(view);
  const count = f => all.filter(c => f === "all" ? true : f === "progress" ? c.state !== "done" : c.state === "done" && c.label === f).length;
  const pills = [["all", "All"], ...Object.entries(ROWS)];
  document.getElementById("pills").replaceChildren(...pills.map(([f, name]) =>
    h("button", { type: "button", class: "pill", "data-filter": f, "aria-pressed": String(filter === f),
        onclick: () => { filter = f; render(); } },
      DOTS[f] ? h("span", { class: "dot", "aria-hidden": "true", style: `background:${DOTS[f]}` }) : null,
      name, h("span", { class: "count", text: String(count(f)) }))));
  const typing = renaming && document.activeElement && document.activeElement.classList.contains("rename-input");
  const pos = typing ? [document.activeElement.selectionStart, document.activeElement.selectionEnd] : null;
  const keys = Object.keys(ROWS).filter(key => data.clips.some(c => rowOf(view(c)) === key));
  const skey = "clips-rows:" + (data.job || ""), opened = store.get(skey) || { [keys[0]]: true };
  document.getElementById("grid").replaceChildren(...keys.map(key => {
    const inRow = data.clips.filter(c => rowOf(view(c)) === key);
    const kept = inRow.map(view).filter(c => !c.hidden);
    const n = kept.length, secs = Math.round(kept.reduce((a, c) => a + (c.duration || 0), 0));
    const head = `${ROWS[key]} · ${n} ${n === 1 ? "shot" : "shots"} · ${footage(secs)} of footage`;
    const open = !NARROW.matches || !!opened[key];
    return h("section", { class: "row", "data-row": key, hidden: !inRow.map(view).some(shows) },
      NARROW.matches
        ? h("h2", { class: "rowhead" }, h("button", { type: "button", "aria-expanded": String(open),
            onclick: () => { store.set(skey, { ...opened, [key]: !open }); render(); } }, head))
        : h("h2", { class: "rowhead", text: head }),
      h("ul", { class: "grid", hidden: !open }, inRow.map(c => card(view(c), c))));
  }));
  if (typing) {
    const i = document.querySelector(".clips .rename-input");
    if (i) { i.focus(); i.setSelectionRange(...pos); }
  }
  const nr = data.clips.filter(c => c.state === "not_reviewed").length;
  document.getElementById("banner").textContent = nr ? `${nr} ${nr === 1 ? "clip" : "clips"} not reviewed yet. In the chat, say: review my clips` : "";
  const n = edits.size;
  const save = document.getElementById("save");
  save.textContent = n ? `Save changes (${n})` : "Save changes";
  save.disabled = !n || busy;
  document.getElementById("undo").disabled = !data.can_undo || busy;
  const note = document.getElementById("note");
  note.textContent = message || (n ? `${n} ${n === 1 ? "change" : "changes"} not saved yet.` : "");
  note.className = message ? "done" : n ? "pending" : "";
  unsaved(n);
}

async function load() {
  const r = await fetch(q("/api/clips"));
  if (!r.ok) throw new Error(r.status);
  data = await r.json();
}

async function post(body) {
  busy = true; render();
  try {
    const r = await fetch(q("/feedback"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    await load();
    return r.ok;
  } catch { return false; }
  finally { busy = false; }
}

async function save() {
  const byId = Object.fromEntries(data.clips.map(c => [c.id, c]));
  const changes = [...edits].map(([key, v]) => {
    const [kind, id] = [key.slice(0, key.indexOf(":")), key.slice(key.indexOf(":") + 1)];
    if (kind === "label") return { type: "relabel", clip: id, to: v };
    if (kind === "name") return { type: "rename", clip: id, to: v };
    return { type: v ? "hide" : "show", clip: id };
  }).filter(c => byId[c.clip]);
  const n = changes.length;
  if (await post(changes)) {
    edits.clear();
    message = `${n} ${n === 1 ? "change" : "changes"} saved. Claude picks them up when you answer in the chat.`;
  } else message = "Those changes could not be saved. Try again, or tell Claude in the chat.";
  render();
}

async function undo() {
  message = (await post([{ type: "undo" }])) ? "Last batch undone." : "Nothing to undo.";
  render();
}

function play(c) {
  if (!c.video) return;
  document.getElementById("ptitle").textContent = c.name;
  vid.src = q("/job/" + c.video.split("/").map(encodeURIComponent).join("/"));
  dlg.showModal();
}

async function mount(root, ctx) {
  ({ h, q, unsaved } = ctx);
  root.append(h("section", { class: "clips" },
    h("div", { class: "wrap" },
      h("div", {},
        h("h1", { text: "Here's what we found" }),
        h("p", { class: "lede", text: "Every clip, named and sorted into rows. Fix anything that's wrong. Saved changes go to Claude when you answer in the chat." })),
      h("p", { id: "banner", role: "status" }),
      h("div", { class: "bar" },
        h("div", { class: "pills", role: "group", "aria-label": "Filter clips", id: "pills" }),
        h("div", { class: "actions" },
          h("button", { type: "button", id: "undo", disabled: true, onclick: undo }, "Undo last batch"),
          h("button", { type: "button", id: "save", disabled: true, onclick: save }, "Save changes"))),
      h("p", { id: "note", role: "status" }),
      h("div", { class: "rows", id: "grid" })),
    dlg = h("dialog", { id: "preview", "aria-labelledby": "ptitle" },
      h("div", { class: "dhead" }, h("span", { id: "ptitle" }), h("button", { type: "button", id: "pclose", onclick: () => dlg.close() }, "Close")),
      vid = h("video", { controls: true, playsinline: true, preload: "auto" }))));
  dlg.addEventListener("close", () => { vid.pause(); vid.removeAttribute("src"); vid.load(); });
  NARROW.addEventListener("change", () => render());
  try { await load(); } catch { message = "The editor is not reachable. Ask Claude to open it again."; }
  render();
}

async function refresh() {
  if (busy) return;
  await load();
  render();
}

export default { css, mount, refresh, running: () => !!data.running };
