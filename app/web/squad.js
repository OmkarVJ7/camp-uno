// The squad: Omkar's agents on the training ground, and the Client Desk (#10) that shows which client
// tickets need him. Reading tickets uses no Claude. "Ask" copies a request and opens that agent's chat.
const SQUAD = [
  { n: 10, name: "Client Desk", job: "Explains a client issue, drafts the WhatsApp and Slack messages", live: true },
  { n: 2, name: "AI Client Ops: Helpdesk Intake", job: "Turns WhatsApp, Slack and mail into tickets", live: true,
    ask: "Do a run on WhatsApp, Slack and Gmail since the last run, then update the Helpdesk tickets as needed. Show me the list before changing anything." },
  { n: 3, name: "Query Desk", job: "Finds the cause of a ticket", live: true },
  { n: 11, name: "Migration Tracker", job: "Where each client stands on V1 to V2, until mid-January", live: true },
  { n: 4, name: "Promise Keeper", job: "Keeps the list of promises to clients and leads, and drafts the nudge", live: true },
  { n: 9, name: "Lead Follow-ups", job: "Sorts who to chase, wait on or park, and drafts the message", live: true },
  { n: 7, name: "Prospect Research", job: "One page on a new RIA or MFD" },
  { n: 5, name: "Proposals", job: "Drafts proposals and deal emails" },
  { n: 8, name: "Content Desk", job: "YouTube titles, scheduling, content calendar" },
  { n: 6, name: "Daily Brief", job: "Morning brief and end-of-day wrap" },
  { n: 1, name: "Night Watch", job: "Checks the other agents ran, and what they used" },
];

// The agents with a desk of their own in the app.
const DESKS = {
  10: { kind: "desk", title: "Client Desk", get panel() { return ClientDesk; } },
  9: { kind: "leads", title: "Lead Follow-ups", get panel() { return LeadsDesk; } },
  4: { kind: "promises", title: "Promise Keeper", get panel() { return PromisesDesk; } },
};
const deskOf = kind => Object.keys(DESKS).find(n => DESKS[n].kind === kind);

// Reads one of the app's desks, with a plain message when it can't.
const deskGet = (path, what) => fetch(path).then(r => {
  if (r.status === 404) throw new Error("Close Camp Uno and open it again to finish updating it.");
  if (!r.ok) throw new Error(`Couldn't read ${what} just now. Close this and try again.`);
  return r.json();
}, () => { throw new Error("The app isn't answering."); });

// Copies the request, then brings up the agent's chat in the Claude app: paste, and press Enter.
// Resolves to a line saying what happened.
function askAgent(n, text) {
  const agent = SQUAD.find(a => a.n === n);
  const opened = fetch("/api/agent/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ agent: n }) }).then(r => r.ok);
  const copied = text && navigator.clipboard ? navigator.clipboard.writeText(text).then(() => true, () => false) : Promise.resolve(false);
  return Promise.all([opened.catch(() => false), copied]).then(([o, c]) =>
    !o ? `#${n} ${agent.name} has no chat linked yet.` + (c ? ` "${text}" is copied, so you can paste it into any Claude chat.` : "")
      : c ? `Opened #${n} ${agent.name}. Its request is copied: paste it there (Ctrl + V) and press Enter.` : `Opened #${n} ${agent.name}.` + (text ? ` Ask it: ${text}` : ""));
}

const ClientDesk = (() => {
  let desk = null, failed = "", view = "you", open = null, full = {}, said = "", folded = {};
  let redraw = () => {};
  const get = path => deskGet(path, "Helpdesk");
  const load = () => get("/api/desk").then(d => { desk = d; failed = ""; }, e => { failed = e.message; }).then(() => redraw());
  const waited = t => t.still ? `${t.still} day${t.still === 1 ? "" : "s"}` : "today";
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

  // What each agent is asked, ready to paste into its chat.
  const askDesk = t => `/client-desk ${t.id}`, askQuery = t => `/resolve ${t.id}`;

  function row(t) {
    const f = full[t.id];
    let s = `<div class="cd-t"><button class="it" data-cd="open" data-id="${esc(t.id)}"><span class="chip ${t.priority === "P1" ? "p1" : ""}">${esc(t.priority)}</span><span class="m">${esc(t.title)}</span><span class="w ${t.still >= 3 ? "late" : ""}">${waited(t)}</span></button>
      <div class="cd-s">#${esc(t.id)} · ${esc(t.client)} · ${esc(t.owner)} · ${esc(t.status)}</div>`;
    if (open === t.id) s += `<div class="cd-d"><div class="actions"><button class="go" data-cd="ask" data-n="10" data-text="${esc(askDesk(t))}">Ask #10 to explain and draft</button><button class="btn2" data-cd="ask" data-n="3" data-text="${esc(askQuery(t))}">Find the cause (#3)</button><a class="muted" href="${safeUrl(t.url)}" target="_blank">Helpdesk →</a></div>${!f ? '<div class="muted">Reading…</div>' : f.error ? `<div class="muted">${esc(f.error)}</div>`
      : `<div class="cd-x">${esc(f.about)}</div>${f.notes.map(n => `<div class="cd-n"><b>${esc(n.who)}</b> <span class="muted">${esc(n.when)}</span><br>${esc(n.text)}</div>`).join("") || '<div class="muted">No notes yet.</div>'}`}</div>`;
    return s + "</div>";
  }
  function fold(key, title, list) {
    const on = folded[key];
    return `<button class="hr-more" data-cd="fold" data-id="${esc(key)}">${on ? "▾" : "▸"} ${esc(title)} <span class="muted">${list.length}</span></button>${on ? list.map(row).join("") : ""}`;
  }
  const by = (list, key) => Object.entries(list.reduce((g, t) => ((g[t[key]] = g[t[key]] || []).push(t), g), {})).sort((a, b) => b[1].length - a[1].length);

  function html() {
    if (!desk && !failed) { load(); return '<div class="muted">Reading Helpdesk…</div>'; }
    if (failed) return `<div class="muted">${esc(failed)}</div>`;
    const T = desk.tickets, yours = T.filter(t => t.why === "yours"), told = T.filter(t => t.why === "not_told"), stuck = T.filter(t => t.why === "stuck");
    const p1 = stuck.filter(t => t.priority === "P1"), rest = stuck.filter(t => t.priority !== "P1");
    let s = `<div class="cd-tabs">${[["you", "Needs you"], ["client", "By client"], ["owner", "By owner"]].map(([k, l]) => `<button class="${view === k ? "on" : ""}" data-cd="view" data-id="${k}">${l}</button>`).join("")}</div>`;
    if (said) s += `<div class="hr-msg good">${esc(said)}</div>`;
    if (view === "you") {
      s += `<h4>Assigned to you</h4>${yours.map(row).join("") || '<div class="muted">None.</div>'}`;
      if (told.length) s += `<h4>Done, but the client doesn't know</h4>${told.map(row).join("")}`;
      if (p1.length) s += `<h4>P1s that have stopped moving</h4>${p1.map(row).join("")}`;
      if (rest.length) s += `<h4>Others, no movement in 3 working days</h4>${by(rest, "owner").map(([o, l]) => fold("rest:" + o, `With ${o}`, l)).join("")}`;
    } else s += by(T, view).map(([k, l]) => fold(view + ":" + k, `${k}: ${plural(l.filter(t => t.priority === "P1").length, "P1")}, ${l.filter(t => t.why === "stuck").length} stuck`, l)).join("");
    return s + `<div class="note">${T.length} open tickets, read from Helpdesk just now. Nothing here changes a ticket.</div>`;
  }

  function squadHtml() {
    return (said ? `<div class="hr-msg good">${esc(said)}</div>` : "") + SQUAD.map(a => `<div class="sq ${a.live ? "" : "soon"}"><span class="sq-n">${a.n}</span><div><b>${esc(a.name)}</b><div class="muted">${esc(a.job)}</div></div>
      ${DESKS[a.n] ? `<button class="go" data-cd="desk" data-n="${a.n}">Open desk</button>` : ""}${a.live ? `<button class="btn2" data-cd="ask" data-n="${a.n}" data-text="${esc(a.ask || "")}">Chat</button>` : '<span class="muted">Planned</span>'}</div>`).join("") +
      '<div class="note">One more place is free now, and #11 frees up in mid-January.</div>';
  }

  function act(el) {
    const b = el.closest("[data-cd]");
    if (!b) return false;
    const kind = b.dataset.cd, id = b.dataset.id;
    if (kind === "desk") return DESKS[b.dataset.n].kind;
    if (kind === "ask") { askAgent(+b.dataset.n, b.dataset.text).then(m => { said = m; redraw(); }); return true; }
    said = "";
    if (kind === "view") view = id;
    else if (kind === "fold") folded[id] = !folded[id];
    else if (kind === "open") {
      open = open === id ? null : id;
      if (open && (!full[id] || full[id].error)) { delete full[id]; get("/api/desk/ticket?id=" + encodeURIComponent(id)).then(f => { full[id] = f; }, e => { full[id] = { error: e.message }; }).then(() => redraw()); }
    }
    redraw();
    return true;
  }
  return { html, squadHtml, act, onChange: fn => { redraw = fn; }, close() { desk = null; failed = ""; open = null; full = {}; said = ""; } };
})();
