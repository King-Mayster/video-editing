// Portal shell (frozen: screens are added as web/screens/<id>.js, this file is not edited).
const T = new URLSearchParams(location.search).get("t") || "";
const q = p => `${p}?t=${encodeURIComponent(T)}`;
const STEPS = [["video", "Your video"], ["clips", "Clips"], ["plan", "Plan"], ["graphics", "Graphics"], ["screening", "Screening room"], ["send", "Send"]];
const LINKS = [["stuff", "Your stuff"], ["videos", "Your videos"]];
const WORDS = { waiting_ok: "Waiting for your OK", your_turn: "Your turn", running: "In progress", done: "Done" };

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "text") el.textContent = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c != null && c !== false) el.append(c);
  return el;
}

const unsaved = new Map();
let reported = -1, screens = [], cur = null, curId = null, timer = null;
const styled = new Set();

function report() {
  const n = [...unsaved.values()].reduce((a, b) => a + b, 0);
  if (n === reported) return;
  reported = n;
  fetch(q("/unsaved"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ unsaved: n }) }).catch(() => {});
}

function bar() {
  const by = Object.fromEntries(screens.map(s => [s.id, s]));
  document.getElementById("steps").parentElement.hidden = !STEPS.some(s => s[0] === curId);
  document.getElementById("steps").replaceChildren(...STEPS.map(([id, name], i) => {
    const s = by[id], kids = [h("span", { class: "n", text: String(i + 1) }), name,
      s ? (s.state ? h("span", { class: "st", "data-state": s.state, text: WORDS[s.state] }) : null) : h("span", { class: "soon", text: "Soon" })];
    return h("li", { "data-step": id }, s ? h("a", { href: "#" + id, "aria-current": id === curId ? "page" : null }, kids) : h("span", { class: "step" }, kids));
  }));
  document.getElementById("links").replaceChildren(...LINKS.map(([id, name]) => by[id]
    ? h("a", { href: "#" + id, "data-link": id, "aria-current": id === curId ? "page" : null, text: name })
    : h("span", { class: "off", "data-link": id, text: name + " (soon)" })));
}

async function loadScreens() {
  const r = await fetch(q("/api/screens"));
  if (!r.ok) throw new Error(r.status);
  screens = (await r.json()).screens;
}

function pick() {
  const ids = screens.map(s => s.id), want = location.hash.slice(1);
  if (ids.includes(want)) return want;
  return STEPS.map(s => s[0]).find(id => ids.includes(id)) || ids[0] || null;
}

async function show() {
  const id = pick();
  if (id === curId) return;
  if (cur && cur.unmount) cur.unmount();
  cur = null; curId = id;
  bar();
  const root = document.getElementById("screen");
  root.replaceChildren();
  if (!id) return;
  const mod = (await import(q(`/web/screens/${id}.js`))).default;
  if (curId !== id) return;
  if (mod.css && !styled.has(id)) { document.head.append(h("style", { text: mod.css })); styled.add(id); }
  cur = mod;
  await mod.mount(root, { h, q, unsaved: n => { unsaved.set(id, n); report(); } });
  schedule();
}

async function tick() {
  try { await loadScreens(); bar(); } catch {}
  if (cur && cur.refresh) { try { await cur.refresh(); } catch {} }
}

function schedule() {
  clearTimeout(timer);
  timer = setTimeout(async () => { await tick(); schedule(); }, cur && cur.running && cur.running() ? 3000 : 30000);
}

addEventListener("hashchange", () => show().catch(() => {}));
addEventListener("focus", () => tick().then(schedule));
loadScreens().then(() => { report(); return show(); }).catch(() => {
  document.getElementById("screen").replaceChildren(h("div", { class: "wrap" },
    h("p", { class: "lede", text: "The editor is not reachable. Ask Claude to open it again." })));
});
