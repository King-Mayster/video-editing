// Send screen (lane C): what was exported, read only. The choice is made in the chat.
const css = `
.send .cards{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}
.send .card{display:flex;flex-direction:column;gap:8px;padding:20px;border-radius:20px;background:var(--soft)}
.send .card[data-state=ready]{background:#EEF6F2}
.send .card[data-state=failed]{background:#FBEBDB}
.send .card[data-state=later]{background:#FFFFFF;border:1px dashed #C9C9D1}
.send .card h2{margin:0;font:400 22px/1.2 ui-serif,"New York",Georgia,serif}
.send .best{margin:0;font-size:14px;color:var(--muted)}
.send .status{font-size:13px;font-weight:600;padding:2px 9px;border-radius:999px;align-self:flex-start;background:#FFFFFF;color:#4A4A55}
.send .card[data-state=ready] .status{color:var(--ok)}
.send .card[data-state=failed] .status{color:var(--warn)}
.send .facts{margin:0;padding:0;list-style:none;font-size:14px;display:flex;flex-direction:column;gap:4px}
@media (max-width:860px){.send .cards{grid-template-columns:1fr}}
`;

let h, q, root, data = null;
const mb = n => n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(n / 1e6))} MB`;
const mmss = s => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;

async function load() {
  const r = await fetch(q("/api/send"));
  if (!r.ok) throw new Error(r.status);
  data = await r.json();
}

function capcut(c) {
  const status = c.state === "ready" ? "Ready in CapCut" : c.state === "failed" ? "Didn't pass its check" : "Not made yet";
  return h("article", { class: "card", "data-card": "capcut", "data-state": c.state },
    h("h2", { text: "CapCut draft" }), h("p", { class: "best", text: "Best if you want to tweak it yourself. Every piece is its own layer." }),
    h("span", { class: "status", text: status }),
    c.state === "ready" ? h("ul", { class: "facts" }, h("li", { text: `In your CapCut drafts as "${c.name}"` }),
      c.take ? h("li", { text: `Made from take ${c.take}` }) : null, h("li", { text: "Captions stay as words you can retype." })) : null,
    c.state === "failed" ? h("p", { class: "best", text: "Claude checked the draft and something didn't open right. Ask Claude to make it again." }) : null);
}

function mp4(m) {
  const shape = m.shape === "vertical" ? "vertical 9:16" : "YouTube 16:9";
  return h("article", { class: "card", "data-card": "mp4", "data-state": m.state },
    h("h2", { text: "Ready to post video" }), h("p", { class: "best", text: "Best if you're happy and want to post now." }),
    h("span", { class: "status", text: m.state === "ready" ? "Ready" : "Not made yet" }),
    m.state === "ready" ? h("ul", { class: "facts" },
      h("li", { "data-fact": "shape", text: `Sized for ${shape} (${m.w} × ${m.h})` }),
      h("li", { text: `${mmss(m.duration)} long, ${mb(m.size)}` }),
      h("li", { text: `Saved in this video's folder as ${m.name}` })) : null);
}

function render() {
  const sec = root.querySelector(".send .wrap");
  sec.replaceChildren(
    h("div", {}, h("h1", { text: "Send" }),
      h("p", { class: "lede", text: "Ways to take your video out. Pick one in the chat. You can come back for another any time." })),
    data ? h("div", { class: "cards" }, capcut(data.capcut), mp4(data.mp4),
      h("article", { class: "card", "data-card": "fcpxml", "data-state": "later" },
        h("h2", { text: "Final Cut, DaVinci or Premiere" }), h("p", { class: "best", text: "Best if you or an editor use pro software." }),
        h("span", { class: "status", text: "Coming later" })))
      : h("p", { class: "lede", text: "The editor is not reachable. Ask Claude to open it again." }));
}

async function mount(el, ctx) {
  ({ h, q } = ctx);
  root = el;
  el.append(h("section", { class: "send" }, h("div", { class: "wrap" })));
  try { await load(); } catch { data = null; }
  render();
  ctx.unsaved(0);
}

async function refresh() { await load(); render(); }

export default { css, mount, refresh };
