// The Promises desk (#4): what was promised to clients and leads, soonest first. The agent fills the
// list; the dates are watched here. Marking one kept, moved or "not a promise" only changes this list.
const PromisesDesk = (() => {
  let data = null, failed = "", view = "now", open = null, said = null, dating = null, changed = false;
  let redraw = () => {};
  const load = () => deskGet("/api/promises", "the promise list").then(d => { data = d; failed = ""; }, e => { failed = e.message; }).then(() => redraw());
  const day = d => new Date(d + "T00:00").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
  const n = (c, w) => `${c} ${w}${c === 1 ? "" : "s"}`;
  const when = p => p.status === "kept" ? "kept ✓" : p.status === "dropped" ? "not a promise" : p.left === null ? "no date" : p.left < 0 ? `${n(-p.left, "day")} late` : p.left === 0 ? "today" : day(p.due);

  function row(p) {
    let s = `<div class="cd-t"><button class="it" data-pk="open" data-id="${esc(p.id)}"><span class="chip">${esc(p.to)}</span><span class="m">${esc(p.what)}</span><span class="w ${p.group === "late" ? "late" : ""}">${when(p)}</span></button>
      <div class="cd-s">${[p.by && `by ${p.by}`, p.owner && p.owner !== p.by && `with ${p.owner}`, `made ${day(p.made)}`, p.was && p.was !== p.due && `was due ${day(p.was)}`].filter(Boolean).map(esc).join(" · ")}</div>`;
    if (open !== p.id) return s + "</div>";
    s += `<div class="cd-d"><div class="actions">${p.status === "open" ? `<button class="go" data-pk="ask" data-text="${esc("/promise-keeper nudge " + p.id)}">Ask #4 for a nudge</button><button class="btn2" data-pk="kept" data-id="${esc(p.id)}">Kept ✓</button><button class="btn2" data-pk="dating" data-id="${esc(p.id)}">New date</button><button class="btn2" data-pk="dropped" data-id="${esc(p.id)}">Not a promise</button>`
      : `<button class="btn2" data-pk="reopen" data-id="${esc(p.id)}">Put back</button>`}</div>
      ${dating === p.id ? `<div class="actions"><input type="date" id="pk-date" value="${esc(p.due || "")}" aria-label="New date"><button class="go" data-pk="date" data-id="${esc(p.id)}">Save date</button></div>` : ""}
      <div class="cd-x">${esc(p.what)}</div>${p.note ? `<div class="cd-n">${esc(p.note)}</div>` : ""}
      <div class="cd-n"><span class="muted">Where it was said:</span> ${p.url ? `<a href="${safeUrl(p.url)}" target="_blank">${esc(p.source)}</a>` : esc(p.source)}${p.ticket ? ` · #${esc(p.ticket)}` : ""}</div></div>`;
    return s + "</div>";
  }
  const part = (title, list, empty) => list.length || empty ? `<h4>${title}</h4>${list.map(row).join("") || `<div class="muted">${empty}</div>`}` : "";

  function html() {
    if (!data && !failed) { load(); return '<div class="muted">Reading your promise list…</div>'; }
    if (failed) return `<div class="muted">${esc(failed)}</div>`;
    const P = data.promises, g = k => P.filter(p => p.group === k), late = g("late"), soon = g("soon"), later = g("later"), none = g("nodate"), done = [...g("kept"), ...g("dropped")];
    let s = `<div class="cd-tabs">${[["now", `Now ${late.length + soon.length}`], ["later", `Later ${later.length}`], ["nodate", `No date ${none.length}`], ["done", "Settled"]].map(([k, l]) => `<button class="${view === k ? "on" : ""}" data-pk="view" data-id="${k}">${l}</button>`).join("")}</div>`;
    if (said) s += `<div class="hr-msg ${said.ok ? "good" : "bad"}">${esc(said.text)}</div>`;
    s += `<div class="actions" style="margin-bottom:6px"><button class="go" data-pk="ask" data-text="/promise-keeper run">Ask #4 to look for new ones</button></div>`;
    if (!P.length) return s + '<div class="muted">No promises listed yet. #4 fills this in on its first run.</div>';
    if (view === "now") s += part("Overdue", late, "None. Every dated promise is on time.") + part("Due in the next 3 days", soon);
    else if (view === "later") s += part("Coming up", later, "None.");
    else if (view === "nodate") s += part("Promised without a date", none, "None.") + '<div class="note">These slip most easily. Give each a date, or ask #4 for a nudge.</div>';
    else s += part("Settled", done, "None yet.");
    const ran = data.ranAt ? new Date(data.ranAt) : null;
    return s + `<div class="note">${ran ? `#4 last looked ${ran.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })} at ${hhmm(data.ranAt)}.` : "#4 hasn't looked yet."} Choices here change only this list, not Helpdesk or the CRM.</div>`;
  }

  function decide(id, action, due) {
    const p = data.promises.find(p => p.id === id);
    fetch("/api/promises/decide", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id, action, due }) })
      .then(r => { if (!r.ok) throw new Error(); changed = true; dating = null; said = { ok: true, text: `${p.to}: ${{ kept: "marked kept.", dropped: "taken off the list.", reopen: "back on the list.", date: `now due ${day(due)}.` }[action]}` }; })
      .catch(() => { said = { ok: false, text: "That didn't save. Try again." }; }).then(load);
  }
  function act(el) {
    const b = el.closest("[data-pk]");
    if (!b) return false;
    const kind = b.dataset.pk, id = b.dataset.id;
    if (kind === "ask") { askAgent(4, b.dataset.text).then(m => { said = { ok: true, text: m }; redraw(); }); return true; }
    if (kind === "date") {
      const due = document.getElementById("pk-date").value;
      if (due) decide(id, "date", due);
      return true;
    }
    if (["kept", "dropped", "reopen"].includes(kind)) { decide(id, kind); return true; }
    said = null;
    if (kind === "view") view = id;
    else if (kind === "open") { open = open === id ? null : id; dating = null; }
    else if (kind === "dating") dating = dating === id ? null : id;
    redraw();
    return true;
  }
  return { html, act, onChange: fn => { redraw = fn; }, close() { const was = changed; data = null; failed = ""; open = dating = said = null; changed = false; return was; } };
})();
