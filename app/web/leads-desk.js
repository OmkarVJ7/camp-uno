// The Follow-ups desk (#9): today's ten leads, then the rest by stage, and the old backlog kept apart.
const LeadsDesk = (() => {
  let leads = null, failed = "", view = "today", open = null, full = {}, said = "", folded = {};
  let redraw = () => {};
  const load = () => deskGet("/api/leads", "your leads").then(d => { leads = d.leads; failed = ""; }, e => { failed = e.message; }).then(() => redraw());
  const days = n => n ? `${n} day${n === 1 ? "" : "s"} late` : "today";

  function row(l) {
    const f = full[l.id];
    let s = `<div class="cd-t"><button class="it" data-ld="open" data-id="${esc(l.id)}"><span class="chip">${esc(l.stage)}</span><span class="m">${esc(l.firm)}</span><span class="w ${l.late > 7 ? "late" : ""}">${days(l.late)}</span></button>
      <div class="cd-s">${[l.who, l.city, l.email ? "" : "no email", l.phone ? "" : "no phone"].filter(Boolean).map(esc).join(" · ")}</div>`;
    if (open === l.id) s += `<div class="cd-d"><div class="actions"><button class="go" data-ld="ask" data-text="${esc("/lead-followups " + l.id)}">Ask #9 to draft</button><a class="muted" href="${safeUrl(l.url)}" target="_blank">Open lead →</a></div>
      ${l.next ? `<div class="cd-x"><b>Next step</b><br>${esc(l.next)}</div>` : ""}${!f ? '<div class="muted">Reading notes…</div>' : f.error ? `<div class="muted">${esc(f.error)}</div>`
      : f.notes.map(n => `<div class="cd-n"><span class="muted">${esc(n.when)}</span><br>${esc(n.text)}</div>`).join("") || '<div class="muted">No CRM notes yet.</div>'}</div>`;
    return s + "</div>";
  }
  const stages = (list, key) => Object.entries(list.reduce((g, l) => ((g[l.stage] = g[l.stage] || []).push(l), g), {})).sort((a, b) => a[1][0].rank - b[1][0].rank)
    .map(([name, l]) => { const id = key + name; return `<button class="hr-more" data-ld="fold" data-id="${esc(id)}">${folded[id] ? "▾" : "▸"} ${esc(name)} <span class="muted">${l.length}</span></button>${folded[id] ? l.map(row).join("") : ""}`; }).join("");

  function html() {
    if (!leads && !failed) { load(); return '<div class="muted">Reading your leads…</div>'; }
    if (failed) return `<div class="muted">${esc(failed)}</div>`;
    const recent = leads.filter(l => !l.old), old = leads.filter(l => l.old), today = leads.filter(l => l.today);
    let s = `<div class="cd-tabs">${[["today", `Today's ${today.length}`], ["due", `All due ${recent.length}`], ["old", `Over a month ${old.length}`]].map(([k, l]) => `<button class="${view === k ? "on" : ""}" data-ld="view" data-id="${k}">${l}</button>`).join("")}</div>`;
    if (said) s += `<div class="hr-msg good">${esc(said)}</div>`;
    if (view === "today") s += today.length ? `<div class="actions" style="margin-bottom:6px"><button class="go" data-ld="ask" data-text="/lead-followups today">Ask #9 for today's drafts</button></div>${today.map(row).join("")}` : '<div class="muted">Nobody is due. All clear.</div>';
    else if (view === "due") s += stages(recent, "due:");
    else s += `<div class="note" style="margin:0 0 6px">These went quiet. #9 can sort them with you: worth one more message, park, or close.</div><div class="actions" style="margin-bottom:6px"><button class="go" data-ld="ask" data-text="/lead-followups backlog">Sort the backlog with #9</button></div>${stages(old, "old:")}`;
    return s + '<div class="note">Read from Frappe just now. Nothing here changes a lead or sends a message.</div>';
  }

  function act(el) {
    const b = el.closest("[data-ld]");
    if (!b) return false;
    const kind = b.dataset.ld, id = b.dataset.id;
    if (kind === "ask") { askAgent(9, b.dataset.text).then(m => { said = m; redraw(); }); return true; }
    said = "";
    if (kind === "view") view = id;
    else if (kind === "fold") folded[id] = !folded[id];
    else if (kind === "open") {
      open = open === id ? null : id;
      if (open && (!full[id] || full[id].error)) { delete full[id]; deskGet("/api/leads/one?id=" + encodeURIComponent(id), "that lead").then(f => { full[id] = f; }, e => { full[id] = { error: e.message }; }).then(() => redraw()); }
    }
    redraw();
    return true;
  }
  return { html, act, onChange: fn => { redraw = fn; }, close() { leads = null; failed = ""; open = null; full = {}; said = ""; } };
})();
