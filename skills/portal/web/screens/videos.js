// Your videos (top-bar link): one card per video, in four lanes computed by the server from files. Status only.
const css = `
.videos .lanes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;align-items:start}
.videos .lane{display:flex;flex-direction:column;gap:10px;min-width:0}
.videos .lane h2{margin:0;display:flex;align-items:center;gap:8px;font-size:13px;font-weight:600;color:var(--ink)}
.videos .lane h2 .count{font-weight:500;color:var(--muted);font-variant-numeric:tabular-nums}
.videos .lane[data-empty] h2{color:#A0A0AA}
.videos .lane .none{margin:0;font-size:13px;color:#A0A0AA;padding:14px;border:1px dashed var(--line);border-radius:14px}
.videos .vcard{display:flex;flex-direction:column;gap:6px;padding:12px;border-radius:14px;background:var(--soft);min-width:0}
.videos .vcard[data-lane=waiting_ok],.videos .vcard[data-lane=your_turn]{background:#FDF4EA}
.videos .vcard[data-lane=done]{background:#EEF6F2}
.videos .vcard[data-current]{box-shadow:0 0 0 2px var(--ink)}
.videos .thumb{width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:9px;background:#E6E6EA;display:block}
.videos .vname{margin:0;font-weight:600;font-size:15px;overflow-wrap:anywhere}
.videos .chip{align-self:flex-start;font-size:11px;font-weight:600;padding:1px 7px;border-radius:999px;background:#FFFFFF;color:#4A4A55}
.videos .vcard[data-lane=waiting_ok] .chip,.videos .vcard[data-lane=your_turn] .chip{color:var(--warn)}
.videos .vcard[data-lane=done] .chip{color:var(--ok)}
.videos .line{margin:0;font-size:14px;overflow-wrap:anywhere}
.videos .bar{height:4px;border-radius:2px;background:#FFFFFF;overflow:hidden}
.videos .bar span{display:block;height:100%;background:var(--ink)}
.videos .when{font-size:12px;color:var(--muted)}
.videos .open{align-self:flex-start;font-size:14px;font-weight:600;color:var(--accent)}
@media (max-width:900px){.videos .lanes{grid-template-columns:1fr}}
`;

const LANES = [["waiting_ok", "Waiting for your OK"], ["your_turn", "Your turn"], ["running", "In progress"], ["done", "Done"]];
let h, q, root, list, data = null;
const imgs = new Map();

function ago(ts) {
  if (typeof ts !== "number") return "";
  const s = Math.max(0, Date.now() / 1000 - ts), n = (v, w) => `${v} ${w}${v === 1 ? "" : "s"} ago`;
  if (s < 60) return "just now";
  if (s < 3600) return n(Math.floor(s / 60), "min");
  if (s < 86400) return n(Math.floor(s / 3600), "hour");
  return n(Math.floor(s / 86400), "day");
}

function thumb(c) {
  if (!c.thumb || imgs.get(c.id) === false) return null;
  if (!imgs.has(c.id)) {
    const img = h("img", { class: "thumb", alt: "", hidden: true });
    img.addEventListener("load", () => { img.hidden = false; });
    img.addEventListener("error", () => { imgs.set(c.id, false); img.remove(); });
    img.src = q(`/api/videos/thumb/${encodeURIComponent(c.id)}`);
    imgs.set(c.id, img);
  }
  return imgs.get(c.id);
}

function card(c, word) {
  const p = c.progress;
  const when = c.lane === "waiting_ok" ? `Asked ${ago(c.since)}` : c.lane === "running" ? `Started ${ago(c.since)}`
    : c.lane === "done" ? `Exported ${ago(c.since ?? c.touched)}` : ago(c.since ?? c.touched);
  return h("article", { class: "vcard", "data-job": c.id, "data-lane": c.lane, "data-current": c.current || null },
    thumb(c),
    h("p", { class: "vname", text: c.name }),
    h("span", { class: "chip", text: word }),
    h("p", { class: "line", text: c.line }),
    p && p.total ? h("div", { class: "bar", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": String(p.total), "aria-valuenow": String(p.done) },
      h("span", { style: `width:${Math.round((100 * p.done) / p.total)}%` })) : null,
    h("span", { class: "when", text: when }),
    c.current ? h("a", { class: "open", href: "#video", text: "Open" }) : null);
}

function render() {
  if (!data.root_ok) return list.replaceChildren(h("p", { class: "lede", text: "I can't find your videos folder yet." }));
  if (!data.jobs.length) return list.replaceChildren(h("p", { class: "lede", text: "No videos yet. Tell Claude about the first one." }));
  list.replaceChildren(h("div", { class: "lanes" }, LANES.map(([id, word]) => {
    const cards = data.jobs.filter(c => c.lane === id);
    return h("section", { class: "lane", "data-lane": id, "data-empty": cards.length ? null : "" },
      h("h2", {}, word, h("span", { class: "count", text: String(cards.length) })),
      cards.length ? cards.map(c => card(c, word)) : h("p", { class: "none", text: "Nothing here right now" }));
  })));
}

async function load() {
  const r = await fetch(q("/api/videos"));
  if (!r.ok) throw new Error(r.status);
  data = await r.json();
}

export default {
  css,
  async mount(el, ctx) {
    ({ h, q } = ctx);
    root = el;
    list = h("div", { class: "vlist" });
    root.append(h("section", { class: "wrap videos" },
      h("div", {}, h("h1", { text: "Your videos" }),
        h("p", { class: "lede", text: "Every video you're making, and whose move it is. To work on another one, say “open” and its name in the chat." })),
      list));
    await load();
    render();
  },
  async refresh() { await load(); render(); },
  running() { return !!data && data.jobs.some(c => c.lane === "running"); },
};
