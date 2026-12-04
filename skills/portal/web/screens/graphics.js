// Graphics screen (lane C): a still per graphic from the newest take, in the take's format frame with the safe zone.
const css = `
.graphics .head{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;flex-wrap:wrap}
.graphics .toggle{min-height:44px;padding:0 18px;border-radius:999px;border:1px solid #D6D6DC;background:#FFFFFF;font-weight:500;cursor:pointer}
.graphics .toggle[aria-pressed=true]{background:var(--ink);border-color:var(--ink);color:#FFFFFF}
.graphics .list{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(var(--cw,220px),1fr));gap:18px}
.graphics .gcard{display:flex;flex-direction:column;gap:10px;padding:8px;border-radius:20px;background:var(--soft)}
.graphics .gcard[data-ok=true]{background:#EEF6F2}
.graphics .frame{position:relative;width:100%;aspect-ratio:var(--ar);border-radius:14px;overflow:hidden;background:#0F0F12}
.graphics .frame img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.graphics .safe{position:absolute;inset:0;pointer-events:none}
.graphics .safe .keep{position:absolute;border:1.5px dashed rgba(255,255,255,.9);box-shadow:0 0 0 999px rgba(194,59,46,.28);border-radius:4px}
.graphics .safe[hidden]{display:none}
.graphics .body{display:flex;flex-direction:column;gap:4px;padding:2px 8px 8px}
.graphics .kind{font-size:12px;font-weight:600;color:var(--muted)}
.graphics .text{font-weight:600;line-height:1.3}
.graphics .when{font-size:13px;color:var(--muted);font-variant-numeric:tabular-nums}
.graphics .tools{display:flex;gap:8px;flex-wrap:wrap;margin-top:6px}
.graphics .tools button,.graphics .noteform button{min-height:40px;padding:0 14px;border-radius:999px;border:1px solid #D6D6DC;background:#FFFFFF;font-size:14px;font-weight:500;cursor:pointer}
.graphics .tools button[aria-pressed=true]{background:var(--ok);border-color:var(--ok);color:#FFFFFF}
.graphics .noteform{display:flex;flex-direction:column;gap:8px}
.graphics textarea{width:100%;min-height:64px;padding:8px 10px;border:1px solid #B9B9C2;border-radius:12px;font:inherit;background:#FFFFFF}
.graphics .noteform .primary{background:var(--accent);border-color:var(--accent);color:#FFFFFF;font-weight:600}
.graphics .notes{margin:0;padding:0;list-style:none;font-size:13px}
.graphics .notes li{padding:6px 10px;margin-top:4px;border-radius:8px;background:#FFFFFF}
.graphics .looks{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.graphics .look{padding:16px;border-radius:16px;border:1px dashed #C9C9D1;color:var(--muted)}
.graphics .look h2{margin:0 0 4px;font-size:15px;color:var(--ink)}
.graphics .soon{display:inline-block;margin-left:6px;font-size:11px;font-weight:600;padding:1px 7px;border-radius:999px;background:var(--soft);color:#4A4A55}
.graphics #gfx-msg{min-height:21px;margin:0;font-size:14px;font-weight:500;color:var(--ok)}
@media (max-width:720px){.graphics .looks{grid-template-columns:1fr}.graphics .list{grid-template-columns:repeat(auto-fill,minmax(150px,1fr))}}
`;

let h, q, unsaved, root, data = null, showSafe = true, open = null, drafts = {}, msg = "";
const mmss = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

async function load() {
  const r = await fetch(q("/api/graphics"));
  if (!r.ok) throw new Error(r.status);
  data = await r.json();
}

async function post(path, body) {
  const r = await fetch(q(path), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return r.ok;
}

function safeBox() {
  const f = data.format;
  if (!f) return null;
  const [t, b, l, r] = f.safe;
  return h("div", { class: "safe", hidden: !showSafe, "aria-hidden": "true" },
    h("span", { class: "keep", style: `top:${t * 100}%;bottom:${b * 100}%;left:${l * 100}%;right:${r * 100}%` }));
}

function card(g) {
  const form = open === g.id ? h("div", { class: "noteform" },
    h("textarea", { id: `gfx-note-${g.id}`, "aria-label": "Your note on this graphic", maxlength: "2000",
      oninput: e => { drafts[g.id] = e.target.value; unsaved(Object.values(drafts).filter(Boolean).length); } }, drafts[g.id] || ""),
    h("div", { class: "tools" },
      h("button", { type: "button", onclick: () => { open = null; delete drafts[g.id]; unsaved(Object.keys(drafts).length); render(); } }, "Cancel"),
      h("button", { type: "button", class: "primary", onclick: async () => {
        const text = (drafts[g.id] || "").trim();
        if (!text) return;
        msg = (await post("/api/graphics/note", { segment: g.id, text })) ? "Note saved. Claude reads it when you answer in the chat." : "Could not save. Try again.";
        delete drafts[g.id]; open = null; unsaved(Object.keys(drafts).length);
        await load(); render();
      } }, "Save note"))) : null;
  return h("li", { class: "gcard", "data-gfx": g.id, "data-ok": String(g.ok) },
    h("div", { class: "frame" },
      h("img", { alt: g.text ? `${g.kind}: ${g.text}` : g.kind, loading: "lazy", src: q(`/api/graphics/still/${encodeURIComponent(g.id)}`) }),
      safeBox()),
    h("div", { class: "body" },
      h("span", { class: "kind", text: g.kind }),
      g.text ? h("span", { class: "text", text: g.text }) : null,
      h("span", { class: "when", text: `${mmss(g.t)} to ${mmss(g.t + g.dur)}` }),
      g.notes.length ? h("ul", { class: "notes" }, g.notes.map(n => h("li", { text: n }))) : null,
      form,
      h("div", { class: "tools" },
        h("button", { type: "button", class: "ok", "aria-pressed": String(g.ok), disabled: g.ok, onclick: async () => {
          msg = (await post("/api/graphics/ok", { segment: g.id })) ? "" : "Could not save. Try again.";
          await load(); render();
        } }, g.ok ? "Marked right" : "Looks right"),
        open === g.id ? null : h("button", { type: "button", class: "addnote", onclick: () => { open = g.id; render(); document.getElementById(`gfx-note-${g.id}`).focus(); } }, "Add a note"))));
}

function render() {
  const sec = root.querySelector(".graphics .wrap");
  const head = h("div", {}, h("h1", { text: "How it will look" }),
    h("p", { class: "lede", text: data && data.take ? `Stills from take ${data.take}, in the format it was made for. Check what's on screen and where it sits.` : "No take yet. Stills show up here once Claude makes the first take." }));
  if (!data || !data.take) { sec.replaceChildren(head); return; }
  const wide = data.width > data.height;
  sec.replaceChildren(
    h("div", { class: "head" }, head,
      data.format ? h("button", { type: "button", class: "toggle", "aria-pressed": String(showSafe), onclick: () => { showSafe = !showSafe; render(); } },
        showSafe ? "Hide the safe zone" : "Show the safe zone") : null),
    data.format ? h("p", { class: "lede", text: `${data.format.name === "vertical" ? "Vertical 9:16" : "YouTube 16:9"}. The shaded edges are where the app's buttons and captions sit; keep text inside the dashed box.` }) : null,
    h("p", { id: "gfx-msg", role: "status", text: msg }),
    data.graphics.length
      ? h("ul", { class: "list", style: `--ar:${data.width}/${data.height};--cw:${wide ? 320 : 200}px` }, data.graphics.map(card))
      : h("p", { class: "lede", text: "This take has no graphics." }),
    h("div", { class: "looks" },
      h("div", { class: "look", "data-look": "title" }, h("h2", {}, "Title look", h("span", { class: "soon", text: "Coming later" })),
        "Pick a different style for titles."),
      h("div", { class: "look", "data-look": "caption" }, h("h2", {}, "Caption look", h("span", { class: "soon", text: "Coming later" })),
        "Pick a different style for captions.")));
}

async function mount(el, ctx) {
  ({ h, q, unsaved } = ctx);
  root = el;
  el.append(h("section", { class: "graphics" }, h("div", { class: "wrap" })));
  try { await load(); } catch { data = null; }
  render();
  unsaved(0);
}

async function refresh() {
  const a = document.activeElement;
  if (a && root.contains(a) && a.tagName === "TEXTAREA") return;
  await load();
  render();
}

export default { css, mount, refresh };
