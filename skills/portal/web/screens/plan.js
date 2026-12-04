// Plan screen (lane C): every beat of the plan with the clips it uses; Looks right / a note per beat.
const css = `
.plan .beats{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:12px}
.plan .beat{display:grid;grid-template-columns:108px 1fr;gap:14px;padding:16px;border-radius:16px;background:var(--soft)}
.plan .beat[data-ok=true]{background:#EEF6F2}
.plan .num{font:600 13px/1.4 system-ui;color:var(--muted);font-variant-numeric:tabular-nums}
.plan .how{display:inline-block;margin-top:6px;font-size:12px;font-weight:600;padding:2px 8px;border-radius:999px;background:#FFFFFF;color:#4A4A55}
.plan .line{margin:0;font:400 19px/1.35 ui-serif,"New York",Georgia,serif}
.plan .line.quiet{font:400 15px/1.45 system-ui;color:var(--muted)}
.plan .why{margin:4px 0 0;font-size:13px;color:var(--muted)}
.plan .thumbs{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}
.plan .thumb{display:flex;flex-direction:column;gap:3px;width:84px;font-size:11px;color:var(--muted)}
.plan .thumb img,.plan .thumb .ph{width:84px;height:84px;object-fit:cover;border-radius:10px;background:linear-gradient(180deg,#E9E9EC,#DADADF)}
.plan .thumb span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.plan .tools{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
.plan .tools button{min-height:40px;padding:0 16px;border-radius:999px;border:1px solid #D6D6DC;background:#FFFFFF;font-size:14px;font-weight:500;cursor:pointer;transition:transform .2s cubic-bezier(.32,.72,0,1)}
.plan .tools button:active{transform:scale(.98)}
.plan .tools button[aria-pressed=true]{background:var(--ok);border-color:var(--ok);color:#FFFFFF}
.plan .noteform{display:flex;flex-direction:column;gap:8px;margin-top:10px}
.plan textarea{width:100%;min-height:72px;padding:10px 12px;border:1px solid #B9B9C2;border-radius:12px;font:inherit;resize:vertical;background:#FFFFFF}
.plan .noteform .row{display:flex;gap:8px;justify-content:flex-end}
.plan .noteform button{min-height:40px;padding:0 16px;border-radius:999px;border:0;font-weight:600;cursor:pointer}
.plan .noteform .primary{background:var(--accent);color:#FFFFFF}
.plan .noteform .ghost{background:transparent;text-decoration:underline}
.plan .notes{margin:10px 0 0;padding:0;list-style:none;display:flex;flex-direction:column;gap:6px}
.plan .notes li{padding:8px 12px;border-radius:10px;background:#FFFFFF;font-size:14px}
.plan .notes .old{display:block;font-size:12px;font-weight:600;color:var(--warn)}
.plan .sum{display:flex;align-items:center;gap:10px;font-size:14px;color:var(--muted)}
.plan .sum b{color:var(--ink)}
.plan #plan-msg{min-height:21px;margin:0;font-size:14px;font-weight:500;color:var(--ok)}
@media (max-width:720px){.plan .beat{grid-template-columns:1fr;gap:6px}.plan .line{font-size:17px}}
`;

let h, q, unsaved, root, data = null, names = {}, open = null, drafts = {}, msg = "";

async function load() {
  const r = await fetch(q("/api/plan"));
  if (!r.ok) throw new Error(r.status);
  data = await r.json();
  try {
    const c = await (await fetch(q("/api/clips"))).json();
    names = Object.fromEntries((c.clips || []).map(x => [x.id, x.name]));
  } catch { names = {}; }
}

async function post(path, body) {
  const r = await fetch(q(path), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return r.ok;
}

function count() {
  const n = Object.values(drafts).filter(t => t.trim()).length;
  unsaved(n);
}

function beat(b, i) {
  const thumbs = b.clips.map(c => h("span", { class: "thumb" },
    h("img", { alt: "", loading: "lazy", src: q(`/frame/${encodeURIComponent(c)}/1`), onerror: e => e.target.replaceWith(h("span", { class: "ph" })) }),
    h("span", { text: names[c] || "Your clip" })));
  const form = open === b.id ? h("div", { class: "noteform" },
    h("textarea", { id: `plan-note-${b.id}`, "aria-label": `Your note on part ${i + 1}`, maxlength: "2000",
      oninput: e => { drafts[b.id] = e.target.value; count(); } }, drafts[b.id] || ""),
    h("div", { class: "row" },
      h("button", { type: "button", class: "ghost", onclick: () => { open = null; delete drafts[b.id]; count(); render(); } }, "Cancel"),
      h("button", { type: "button", class: "primary", onclick: async () => {
        const text = (drafts[b.id] || "").trim();
        if (!text) return;
        if (await post("/api/plan/note", { beat: b.id, text })) { delete drafts[b.id]; open = null; msg = "Note saved. Claude reads it when you answer in the chat."; }
        else msg = "That note could not be saved. Try again.";
        count(); await load(); render();
      } }, "Save note"))) : null;
  return h("li", { class: "beat", "data-beat": b.id, "data-ok": String(b.ok) },
    h("div", {}, h("div", { class: "num", text: `Part ${i + 1}` }), h("span", { class: "how", text: b.how })),
    h("div", {},
      b.title ? h("p", { class: "why", text: b.title }) : null,
      h("p", { class: b.line ? "line" : "line quiet", text: b.line || "No words here" }),
      b.why ? h("p", { class: "why", text: b.why }) : null,
      thumbs.length ? h("div", { class: "thumbs" }, thumbs) : null,
      b.stills ? h("p", { class: "why", text: b.stills === 1 ? "Plus 1 photo" : `Plus ${b.stills} photos` }) : null,
      b.notes.length ? h("ul", { class: "notes" }, b.notes.map(n => h("li", {},
        n.earlier ? h("span", { class: "old", text: "Sent with an earlier plan" }) : null, n.text))) : null,
      form,
      h("div", { class: "tools" },
        h("button", { type: "button", class: "ok", "aria-pressed": String(b.ok), disabled: b.ok, onclick: async () => {
          msg = (await post("/api/plan/ok", { beat: b.id })) ? "" : "Could not save. Try again.";
          await load(); render();
        } }, b.ok ? "Marked right" : "Looks right"),
        open === b.id ? null : h("button", { type: "button", class: "addnote", onclick: () => { open = b.id; render(); document.getElementById(`plan-note-${b.id}`).focus(); } }, "Add a note"))));
}

function render() {
  const sec = root.querySelector(".plan .wrap");
  if (!data || !data.ready) {
    sec.replaceChildren(h("div", {}, h("h1", { text: "The plan" }),
      h("p", { class: "lede", text: "Plan not ready yet. Claude shows it here once your clips are matched to your script." })));
    return;
  }
  const ok = data.beats.filter(b => b.ok).length;
  sec.replaceChildren(
    h("div", {}, h("h1", { text: "The plan" }),
      h("p", { class: "lede", text: "Every part of your video, with the clips Claude picked for it. Nothing renders until you say go in the chat." })),
    h("p", { class: "sum" }, h("b", { text: `${ok} of ${data.beats.length}` }), " parts marked right"),
    h("p", { id: "plan-msg", role: "status", text: msg }),
    h("ol", { class: "beats" }, data.beats.map(beat)));
}

async function mount(el, ctx) {
  ({ h, q, unsaved } = ctx);
  root = el;
  el.append(h("section", { class: "plan" }, h("div", { class: "wrap" })));
  try { await load(); } catch { data = null; }
  render();
  count();
}

async function refresh() {
  const a = document.activeElement;
  if (a && root.contains(a) && a.tagName === "TEXTAREA") return;
  await load();
  render();
}

export default { css, mount, refresh };
