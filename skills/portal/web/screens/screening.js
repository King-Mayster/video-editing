// Screening room (lane C): takes, the player with timecoded notes and keep ranges, how the cut was built, plan changes,
// and transcripts that become captions. The page records; Claude decides at the chat gate.
const css = `
.screening .takes{display:flex;gap:8px;flex-wrap:wrap}
.screening .takes button{min-height:44px;padding:0 18px;border-radius:999px;border:1px solid #D6D6DC;background:#FFFFFF;font-weight:600;cursor:pointer;font-variant-numeric:tabular-nums}
.screening .takes button[aria-pressed=true]{background:var(--ink);border-color:var(--ink);color:#FFFFFF}
.screening .hist{margin:6px 0 0;padding:0;list-style:none;font-size:13px;color:var(--muted);display:flex;flex-direction:column;gap:2px}
.screening .hist b{color:var(--ink);font-weight:600}
.screening .stage{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:20px;align-items:start}
.screening .player{display:flex;flex-direction:column;gap:10px;padding:8px;border-radius:22px;background:var(--soft)}
.screening video{display:block;width:100%;max-height:68vh;border-radius:16px;background:#0F0F12}
.screening .strip{position:relative;height:44px;border-radius:10px;overflow:hidden;background:#FFFFFF;cursor:crosshair}
.screening .seg{position:absolute;top:0;bottom:0;border-right:2px solid #FFFFFF;background:#E1E6F2;overflow:hidden;font-size:11px;color:#4A4A55;text-align:left;text-indent:6px;white-space:nowrap}
.screening .seg:nth-child(2n){background:#D3DBEE}
.screening .pin{position:absolute;top:0;width:3px;height:100%;background:var(--accent);pointer-events:none}
.screening .kept{position:absolute;bottom:0;height:6px;background:var(--ok);pointer-events:none}
.screening .head{position:absolute;top:0;width:2px;height:100%;background:var(--ink);pointer-events:none}
.screening .ctl{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.screening .ctl button,.screening .box button,.screening .tcard button{min-height:44px;padding:0 16px;border-radius:999px;border:1px solid #D6D6DC;background:#FFFFFF;font-size:14px;font-weight:500;cursor:pointer;transition:transform .2s cubic-bezier(.32,.72,0,1)}
.screening button:active{transform:scale(.98)}
.screening button.primary{background:var(--accent);border-color:var(--accent);color:#FFFFFF;font-weight:600}
.screening button:disabled{opacity:.5;cursor:default}
.screening .form{display:flex;flex-direction:column;gap:8px;padding:12px;border-radius:14px;background:#FFFFFF}
.screening .form .row{display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap}
.screening textarea{width:100%;min-height:72px;padding:10px 12px;border:1px solid #B9B9C2;border-radius:12px;font:inherit;background:#FFFFFF;resize:vertical}
.screening .side{display:flex;flex-direction:column;gap:12px}
.screening .box{padding:16px;border-radius:18px;background:var(--soft);display:flex;flex-direction:column;gap:8px}
.screening .box h2{margin:0;font-size:16px}
.screening .box p{margin:0;font-size:14px;color:var(--muted)}
.screening .notes{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:6px}
.screening .notes li{display:grid;grid-template-columns:52px 1fr;gap:8px;font-size:14px;padding:8px 10px;border-radius:10px;background:#FFFFFF}
.screening .tc{font-weight:600;font-variant-numeric:tabular-nums}
.screening .ktag{display:block;font-size:12px;font-weight:600;color:var(--ok)}
.screening .ktag.cut{color:var(--warn)}
.screening .built{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:6px}
.screening .built li{display:grid;grid-template-columns:96px 1fr;gap:8px;font-size:14px}
.screening .stale,.screening .warn{padding:8px 12px;border-radius:10px;background:#FBEBDB;color:var(--warn);font-size:13px;font-weight:600}
.screening .ts-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.screening .chip{font-size:12px;font-weight:600;padding:2px 9px;border-radius:999px;background:#FBEBDB;color:var(--warn)}
.screening .chip.ok{background:#E3F1EC;color:var(--ok)}
.screening .tcard{border-radius:18px;background:var(--soft);padding:4px 14px}
.screening .tcard summary{display:flex;align-items:center;justify-content:space-between;gap:10px;min-height:52px;cursor:pointer;font-weight:600}
.screening .tlines{list-style:none;margin:0 0 10px;padding:0;display:flex;flex-direction:column;gap:6px}
.screening .tline{display:grid;grid-template-columns:52px 1fr auto;gap:8px;align-items:center}
.screening .tline textarea{width:100%;min-height:40px;padding:8px 10px;border:1px solid #D6D6DC;border-radius:10px;font:inherit;line-height:1.4;background:#FFFFFF;resize:none;overflow:hidden}
.screening .tline textarea[data-dirty=true]{border-color:var(--warn)}
.screening .tline button.tc{min-height:40px;padding:0;border:0;background:transparent;text-align:left;color:var(--ink);text-decoration:underline;text-underline-offset:3px;cursor:pointer}
.screening .fixed{font-size:11px;font-weight:600;color:var(--ok)}
.screening .tactions{display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap;padding-bottom:12px}
.screening #scr-msg{min-height:21px;margin:0;font-size:14px;font-weight:500;color:var(--ok)}
@media (max-width:860px){.screening .stage{grid-template-columns:1fr}.screening .tline{grid-template-columns:1fr}.screening .built li{grid-template-columns:1fr}}
`;

let h, q, unsaved, root, data = null, take = null, msg = "";
let form = null;               // {kind: "note", t} | {kind: "keep", from, to}
let markFrom = null;           // keep range start while marking
const drafts = { note: "", plan: "" };
const dirty = new Map();       // "key|start" -> edited text
const mmss = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const fit = el => { el.style.height = "auto"; el.style.height = `${el.scrollHeight + 2}px`; };
const vid = () => root.querySelector(".screening video");

function count() {
  unsaved(dirty.size + (drafts.note.trim() ? 1 : 0) + (drafts.plan.trim() ? 1 : 0));
}

async function load() {
  const r = await fetch(q("/api/screening") + (take ? `&take=${take}` : ""));
  if (!r.ok) throw new Error(r.status);
  data = await r.json();
  take = data.take;
}

async function post(path, body) {
  try {
    const r = await fetch(q(path), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return { ok: r.ok, status: r.status, body: await r.json().catch(() => ({})) };
  } catch { return { ok: false, status: 0, body: {} }; }
}

function strip() {
  const L = data.length || 1;
  const pct = t => `${Math.min(100, Math.max(0, t / L * 100))}%`;
  const click = e => {
    const r = e.currentTarget.getBoundingClientRect();
    const t = Math.round((e.clientX - r.left) / r.width * L * 100) / 100;
    vid().currentTime = t;
    form = { kind: "note", t };
    render();
    root.querySelector("#scr-note").focus();
  };
  return h("div", { class: "strip", role: "group", "aria-label": "Timeline: click to leave a note at that moment", onclick: click },
    data.segments.map(s => h("span", { class: "seg", "data-seg": s.id, "aria-hidden": "true",
      style: `left:${pct(s.t)};width:${pct(s.dur)}` })),
    data.keeps.filter(k => k.take === take).map(k => h("span", { class: "kept", style: `left:${pct(k.from)};width:${pct(k.to - k.from)}` })),
    data.notes.filter(n => n.take === take).map(n => h("span", { class: "pin", style: `left:${pct(n.t)}` })),
    h("span", { class: "head", id: "scr-head", style: "left:0%" }));
}

function controls() {
  const now = () => Math.round((vid() ? vid().currentTime : 0) * 100) / 100;
  if (form && form.kind === "note") {
    return h("div", { class: "form", "data-form": "note" },
      h("label", { for: "scr-note", class: "tc", text: `New note at ${mmss(form.t)}` }),
      h("textarea", { id: "scr-note", maxlength: "2000", oninput: e => { drafts.note = e.target.value; count(); } }, drafts.note),
      h("div", { class: "row" },
        h("button", { type: "button", onclick: () => { form = null; drafts.note = ""; count(); render(); } }, "Cancel"),
        h("button", { type: "button", class: "primary", id: "scr-save-note", onclick: async () => {
          if (!drafts.note.trim()) return;
          const r = await post("/api/screening/note", { take, t: form.t, text: drafts.note });
          msg = r.ok ? "Note saved. It goes to Claude when you answer in the chat." : "That note could not be saved.";
          if (r.ok) { drafts.note = ""; form = null; }
          count(); await load(); render();
        } }, "Save note")));
  }
  if (form && form.kind === "keep") {
    return h("div", { class: "form", "data-form": "keep" },
      h("span", { class: "tc", text: `Keep this part · ${mmss(form.from)} to ${mmss(form.to)}` }),
      h("p", { text: "The next take leaves this part as it is. Claude tells you if it can't." }),
      h("div", { class: "row" },
        h("button", { type: "button", onclick: () => { form = null; render(); } }, "Cancel"),
        h("button", { type: "button", class: "primary", id: "scr-save-keep", onclick: async () => {
          const r = await post("/api/screening/keep", { take, from: form.from, to: form.to });
          msg = r.ok ? "Saved. Claude keeps that part in the next take." : "That range could not be saved.";
          form = null; await load(); render();
        } }, "Keep this part")));
  }
  return h("div", { class: "ctl" },
    h("button", { type: "button", id: "scr-add-note", onclick: () => { form = { kind: "note", t: now() }; render(); root.querySelector("#scr-note").focus(); } }, "Add a note here"),
    markFrom === null
      ? h("button", { type: "button", id: "scr-keep-from", onclick: () => { markFrom = now(); render(); } }, "Keep from here")
      : h("button", { type: "button", id: "scr-keep-to", onclick: () => {
          const t = now();
          form = { kind: "keep", from: Math.min(markFrom, t), to: Math.max(markFrom, t) };
          markFrom = null; render();
        } }, `Keep from ${mmss(markFrom)} until here`));
}

function explain() {
  const ex = data.explain;
  return h("section", { class: "box", "data-box": "explain" }, h("h2", { text: "How this cut was built" }),
    !ex ? h("p", { text: "Claude explains each take after making it." })
      : [ex.stale ? h("p", { class: "stale", text: "This explanation is for an older version of this take." }) : null,
         h("ul", { class: "built" }, ex.built.map(b => h("li", {}, h("span", { class: "tc", text: `${mmss(b.t_from)} to ${mmss(b.t_to)}` }), b.why)))]);
}

function planBox() {
  return h("section", { class: "box", "data-box": "plan" }, h("h2", { text: "Change something in the plan" }),
    h("p", { text: "Bigger than a note? Say it here and Claude updates the plan before the next take." }),
    h("textarea", { id: "scr-plan", "aria-label": "What to change in the plan", maxlength: "2000",
      oninput: e => { drafts.plan = e.target.value; count(); } }, drafts.plan),
    h("button", { type: "button", class: "primary", id: "scr-send-plan", onclick: async () => {
      if (!drafts.plan.trim()) return;
      const r = await post("/api/screening/plan", { take, text: drafts.plan });
      msg = r.ok ? "Sent to the plan. Claude reads it when you answer in the chat." : "That could not be saved.";
      if (r.ok) drafts.plan = "";
      count(); await load(); render();
    } }, "Send to the plan"));
}

function notesBox() {
  const takes = [...new Set([...data.notes.map(n => n.take), ...data.keeps.map(k => k.take)])].sort((a, b) => b - a);
  return h("section", { class: "box", "data-box": "notes" }, h("h2", { text: "Your notes" }),
    takes.length ? takes.flatMap(n => [h("p", { text: `Take ${n}` }),
      h("ul", { class: "notes", "data-take": String(n) },
        data.notes.filter(x => x.take === n).map(x => h("li", { "data-note": "" }, h("span", { class: "tc", text: mmss(x.t) }), h("span", { text: x.text }))),
        data.keeps.filter(x => x.take === n).map(x => {
          const cut = x.later.find(l => !l.kept);
          const tag = x.later.length ? (cut ? h("span", { class: "ktag cut", text: `Changed in take ${cut.take}` })
            : h("span", { class: "ktag", text: `Kept in take ${x.later[x.later.length - 1].take}` })) : null;
          return h("li", { "data-keep": "" }, h("span", { class: "tc", text: mmss(x.from) }),
            h("span", {}, `Keep this part, ${mmss(x.from)} to ${mmss(x.to)}`, tag));
        }))])
      : h("p", { text: "No notes yet. Pause anywhere and add one." }),
    data.plan_changes.length ? h("p", { text: `${data.plan_changes.length} plan ${data.plan_changes.length === 1 ? "change" : "changes"} sent` }) : null);
}

function tcard(tr) {
  const edited = tr.lines.filter(l => dirty.has(`${tr.key}|${l.start}`)).length;
  return h("details", { class: "tcard", "data-key": tr.key, open: true },
    h("summary", {}, h("span", { text: tr.label }),
      tr.approved ? h("span", { class: "chip ok", text: "Approved" }) : tr.fixes ? h("span", { class: "chip", text: `${tr.fixes} ${tr.fixes === 1 ? "word" : "words"} fixed` }) : null),
    tr.stale ? h("p", { class: "warn", text: "Your fixes were for an older transcript. They are not used. Fix the lines again." }) : null,
    h("ul", { class: "tlines" }, tr.lines.map(l => {
      const k = `${tr.key}|${l.start}`;
      return h("li", { class: "tline", "data-start": String(l.start) },
        l.t == null ? h("span", { class: "tc", text: "" })
          : h("button", { type: "button", class: "tc", "aria-label": `Play from ${mmss(l.t)}`, onclick: () => { const v = vid(); v.currentTime = l.t; v.focus(); } }, mmss(l.t)),
        h("textarea", { rows: "1", "aria-label": l.t == null ? "Line" : `Line at ${mmss(l.t)}`, "data-dirty": String(dirty.has(k)), maxlength: "2000",
          oninput: e => {
            if (e.target.value === l.text) dirty.delete(k); else dirty.set(k, e.target.value);
            e.target.dataset.dirty = String(dirty.has(k)); count(); fit(e.target);
          } }, dirty.has(k) ? dirty.get(k) : l.text),
        l.fixed ? h("span", { class: "fixed", text: "Fixed" }) : h("span", {}));
    })),
    h("div", { class: "tactions" },
      h("button", { type: "button", class: "save-fixes", onclick: async () => {
        const lines = tr.lines.filter(l => dirty.has(`${tr.key}|${l.start}`)).map(l => ({ start: l.start, n: l.n, text: dirty.get(`${tr.key}|${l.start}`) }));
        if (!lines.length) { msg = "Nothing changed in this transcript yet."; render(); return; }
        const r = await post("/api/screening/fixes", { key: tr.key, sha: tr.sha, lines });
        if (r.ok) { lines.forEach(l => dirty.delete(`${tr.key}|${l.start}`)); msg = "Fixes saved. The captions change in the next take."; }
        else msg = r.body.error || "Those fixes could not be saved.";
        count(); await load(); render();
      } }, edited ? `Save fixes (${edited})` : "Save fixes"),
      h("button", { type: "button", class: "approve", disabled: tr.approved || edited > 0, onclick: async () => {
        const r = await post("/api/screening/approve", { key: tr.key, fixes_sha: tr.fixes_sha });
        msg = r.ok ? "Transcript approved." : r.body.error || "Could not approve.";
        await load(); render();
      } }, "Approve transcript")));
}

function render() {
  const sec = root.querySelector(".screening .wrap");
  const v = vid();
  const head = h("div", {}, h("h1", { text: "Screening room" }),
    h("p", { class: "lede", text: "Watch it through. Pause anywhere and leave a note at that moment. The next take follows your notes." }));
  if (!data || !data.take) {
    sec.replaceChildren(head, h("p", { class: "lede", text: data ? "No take yet. Claude shows the first take here once it's made." : "The editor is not reachable. Ask Claude to open it again." }));
    return;
  }
  const cur = data.takes.find(t => t.n === take);
  let video = v;
  if (!video || video.dataset.take !== String(take)) {
    video = h("video", { controls: true, playsinline: true, preload: "metadata", "data-take": String(take),
      src: q("/job/" + data.video.split("/").map(encodeURIComponent).join("/")) });
    video.addEventListener("timeupdate", () => {
      const p = root.querySelector("#scr-head");
      if (p && data.length) p.style.left = `${Math.min(100, video.currentTime / data.length * 100)}%`;
    });
  }
  sec.replaceChildren(head,
    h("div", {},
      h("div", { class: "takes", role: "group", "aria-label": "Takes" }, data.takes.map(t =>
        h("button", { type: "button", "data-take": String(t.n), "aria-pressed": String(t.n === take),
          onclick: async () => { take = t.n; form = null; markFrom = null; await load(); render(); } }, `Take ${t.n}`))),
      h("ul", { class: "hist" }, data.takes.filter(t => t.n > 1 && t.changed.length).map(t =>
        h("li", {}, h("b", { text: `Take ${t.n}: ` }), t.changed.join(" · "),
          t.stale ? h("span", { class: "chip", text: "this explanation is out of date" }) : null)),
        cur && cur.answers ? h("li", { text: `Take ${cur.n} follows ${cur.answers} of your saved ${cur.answers === 1 ? "batch" : "batches"} of notes.` }) : null)),
    h("p", { id: "scr-msg", role: "status", text: msg }),
    h("div", { class: "stage" },
      h("div", { class: "player" }, video, strip(), controls()),
      h("div", { class: "side" }, explain(), planBox(), notesBox())),
    h("section", { class: "transcripts" },
      h("div", { class: "ts-head" }, h("h2", { text: "Transcripts, which become your captions" }),
        data.pending_fixes ? h("span", { class: "chip", id: "scr-pending", text: `${data.pending_fixes} ${data.pending_fixes === 1 ? "fix" : "fixes"} not yet in a take` }) : null),
      h("p", { class: "lede", text: "Fix a word and the caption changes. Timing and the cut stay the same." }),
      (data.transcript_notes || []).map(n => h("p", { class: "warn", text: n })),
      data.transcripts.length ? data.transcripts.map(tcard) : h("p", { class: "lede", text: "Nothing is said in this take." })));
  sec.querySelectorAll(".tline textarea").forEach(fit);
}

async function mount(el, ctx) {
  ({ h, q, unsaved } = ctx);
  root = el;
  el.append(h("section", { class: "screening" }, h("div", { class: "wrap" })));
  try { await load(); } catch { data = null; }
  render();
  count();
}

async function refresh() {
  const a = document.activeElement;
  if (a && root.contains(a) && (a.tagName === "TEXTAREA" || a.tagName === "INPUT")) return;
  if (form || markFrom !== null) return;
  await load();
  render();
}

export default { css, mount, refresh };
