// The HR desk, shown inside the HR office pop-up: mark attendance, and approve or reject leave.
// Every change is confirmed on screen first; the app then makes it in Frappe (see app/hr.py).
const HrDesk = (() => {
  let desk = null, failed = false;      // what the app last read from Frappe
  let unticked = new Set();             // backlog days left out (all are ticked to begin with)
  let open = false;                     // the backlog list is showing
  let showHidden = false;               // the hidden requests are listed
  let ask = null;                       // the change waiting for a yes: { text, yes, run }
  let busy = "", said = null;           // progress, and the last outcome: { ok, text }
  let changed = false;                  // something was saved, so the map needs fresh numbers
  let redraw = () => {};

  const day = d => new Date(d + "T00:00").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
  const span = l => l.from === l.to ? day(l.from) : `${day(l.from)} to ${day(l.to)}`;
  const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  // "Already marked Work from home on Fri, 3 Jul." when a leave day was marked as worked.
  const worked = l => {
    const days = Object.entries(l.worked || {});
    return days.length ? `Already marked ${[...new Set(days.map(d => label(d[1])))].map(esc).join(" / ")} on ${days.map(d => day(d[0])).join(", ")}.` : "";
  };
  const picked = () => desk.days.filter(d => d !== desk.today && !unticked.has(d));

  function load() {
    return fetch("/api/hr").then(r => {
      if (r.status === 404) throw new Error("old");
      if (!r.ok) throw new Error();
      return r.json();
    }).then(d => { desk = d; failed = false; }, e => { failed = e.message === "old" ? "old" : true; }).then(() => redraw());
  }
  const post = (path, body) => fetch("/api/hr/" + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .then(async r => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.error || "The app couldn't do that"); return d; },
      () => { throw new Error("The app isn't answering. Check Frappe before trying again."); });

  // Days go in small batches, so progress shows and a problem stops the rest.
  async function sendDays(path, dates, extra, done) {
    let saved = 0;
    const problems = {};
    said = null;
    try {
      for (let i = 0; i < dates.length; i += 6) {
        busy = `Saving ${Math.min(i + 6, dates.length)} of ${dates.length}…`; redraw();
        const r = await post(path, { dates: dates.slice(i, i + 6), ...extra });
        saved += r.saved.length;
        Object.assign(problems, r.problems);
        if (r.saved.length) changed = true;
        if (Object.keys(r.problems).length > 2) break;   // something is wrong; don't push on through the rest
      }
      const bad = Object.entries(problems);
      const left = dates.length - saved - bad.length;
      said = { ok: !bad.length, text: `${count(saved, "day")} ${done}.` + (bad.length ? ` ${count(bad.length, "day")} not saved: ${day(bad[0][0])}, ${bad[0][1]}` : "") + (left ? ` Stopped with ${left} not tried.` : "") };
    } catch (e) {
      said = { ok: false, text: (saved ? `${count(saved, "day")} ${done}, then: ` : "") + e.message };
    }
    busy = "";
    await load();
  }
  async function sendLeave(l, action) {
    busy = action === "Approve" ? "Approving…" : "Rejecting…"; said = null; redraw();
    try {
      await post("leave", { name: l.name, action, modified: l.modified });
      changed = true;
      said = { ok: true, text: `${l.who}'s leave ${action === "Approve" ? "approved" : "rejected"}.` };
    } catch (e) { said = { ok: false, text: e.message }; }
    busy = "";
    await load();
  }

  // Hiding only affects Camp Uno, and can be undone, so it doesn't ask first.
  async function hide(l, on) {
    busy = on ? "Hiding…" : "Putting back…"; said = null; redraw();
    try {
      await post("hide", { name: l.name, modified: l.modified, hide: on });
      changed = true;
      said = { ok: true, text: on ? `Hidden from Camp Uno. It's still open in Frappe.` : `${l.who}'s request is back.` };
    } catch (e) { said = { ok: false, text: e.message }; }
    busy = "";
    await load();
  }

  function html() {
    if (!desk && !failed) { load(); return '<div class="muted">Reading Frappe HR…</div>'; }
    if (failed === "old") return '<div class="muted">Close Camp Uno and open it again to finish updating it.</div>';
    if (failed) return '<div class="muted">Couldn\'t reach the HR desk. Close this and try again.</div>';
    const off = busy || ask ? "disabled" : "";
    let s = "";
    if (busy) s += `<div class="hr-msg">${esc(busy)}</div>`;
    else if (ask) s += `<div class="hr-ask"><b>${esc(ask.text)}</b><div class="actions"><button class="go" data-hr="yes">${esc(ask.yes)}</button><button class="btn2" data-hr="no">Cancel</button></div></div>`;
    else if (said) s += `<div class="hr-msg ${said.ok ? "good" : "bad"}">${esc(said.text)}</div>`;

    s += "<h4>Attendance</h4>";
    if (!desk.days) s += '<div class="muted">Couldn\'t read your attendance from Frappe just now.</div>';
    else {
      const today = desk.days.includes(desk.today), earlier = desk.days.length - today;
      s += today ? `<div class="hr-row"><span>Today, ${day(desk.today)}</span><button class="btn2" data-hr="today" data-v="Present" ${off}>Present</button><button class="btn2" data-hr="today" data-v="Work From Home" ${off}>From home</button></div>`
        : `<div class="hr-row muted">Nothing to mark for today ✓</div>`;
      if (earlier) {
        const n = picked().length, act = n && !off ? "" : "disabled";
        s += `<button class="hr-more" data-hr="open">${open ? "▾" : "▸"} ${count(earlier, "earlier day")} to mark</button>`;
        if (open) s += `<div class="note" style="margin:0 0 6px">Untick what doesn't apply, then choose for the ticked days. For holidays, tick only those and press Holiday / day off.</div>
          <div class="hr-pick"><button class="hr-more" data-hr="all">Tick all</button><button class="hr-more" data-hr="none">Untick all</button><span class="muted">${n} ticked</span></div>
          <div class="hr-days">${desk.days.filter(d => d !== desk.today).map(d => `<label><input type="checkbox" data-hr="tick" data-v="${d}" ${unticked.has(d) ? "" : "checked"} ${off}>${day(d)}</label>`).join("")}</div>
          <div class="actions"><button class="btn2" data-hr="days" data-v="Present" ${act}>Present</button><button class="btn2" data-hr="days" data-v="Work From Home" ${act}>From home</button><button class="btn2" data-hr="skip" ${act}>Holiday / day off</button></div>`;
      }
    }

    s += "<h4>Leave waiting on you</h4>";
    if (!desk.leaves) s += '<div class="muted">Couldn\'t read leave requests from Frappe just now.</div>';
    else if (!desk.leaves.some(l => !l.hidden)) s += '<div class="muted">None. All clear.</div>';
    else s += desk.leaves.filter(l => !l.hidden).map(l => `<div class="hr-leave"><div><b>${esc(l.who)}</b> · ${span(l)}${l.from < desk.today ? ' <span class="late">past</span>' : ""}</div>
      <div class="muted">${esc(l.type)} · ${count(l.days, "day")} · balance ${esc(l.balance)}</div>${l.reason ? `<div class="hr-why">${esc(l.reason)}</div>` : ""}
      ${worked(l) ? `<div class="hr-clash">${worked(l)} Frappe won't approve the leave until that attendance is cancelled.</div>` : ""}
      <div class="actions"><button class="btn2" data-hr="leave" data-v="Approve" data-id="${esc(l.name)}" ${worked(l) ? "disabled" : off}>Approve</button><button class="btn2" data-hr="leave" data-v="Reject" data-id="${esc(l.name)}" ${off}>Reject</button><button class="btn2" data-hr="hide" data-id="${esc(l.name)}" title="Stop showing this in Camp Uno. Frappe isn't changed." ${off}>Hide</button><a class="muted" href="${safeUrl(l.url)}" target="_blank">Frappe →</a></div></div>`).join("");
    const hidden = (desk.leaves || []).filter(l => l.hidden);
    if (hidden.length) s += `<button class="hr-more" data-hr="hidden">${showHidden ? "▾" : "▸"} ${hidden.length} hidden</button>` + (showHidden ? hidden.map(l =>
      `<div class="hr-row" style="padding:4px 0"><span class="muted">${esc(l.who)} · ${span(l)}</span><button class="btn2" data-hr="unhide" data-id="${esc(l.name)}" ${off}>Put back</button></div>`).join("") : "");
    return s + '<div class="note">Saves to Frappe HR as your work login. A record of every change is kept in data\\hr-log.md.</div>';
  }

  const label = v => v === "Work From Home" ? "Work from home" : v;
  function act(el) {
    const b = el.closest("[data-hr]");
    if (!b) return false;
    if (b.disabled || busy) return true;
    const kind = b.dataset.hr, v = b.dataset.v;
    if (kind === "yes") { const run = ask.run; ask = null; run(); return true; }
    if (kind === "no") ask = null;
    else if (kind === "open") open = !open;
    else if (kind === "hidden") showHidden = !showHidden;
    else if (kind === "hide" || kind === "unhide") { hide(desk.leaves.find(l => l.name === b.dataset.id), kind === "hide"); return true; }
    else if (kind === "all") unticked = new Set();
    else if (kind === "none") unticked = new Set(desk.days);
    else if (kind === "tick") b.checked ? unticked.delete(v) : unticked.add(v);
    else if (kind === "today") ask = { text: `Mark today, ${day(desk.today)}, as ${label(v)}?`, yes: "Yes, save to Frappe", run: () => sendDays("attendance", [desk.today], { status: v }, `marked ${label(v)}`) };
    else if (kind === "days") {
      const d = picked();
      ask = { text: `Mark ${count(d.length, "day")} (${day(d[0])}${d.length > 1 ? " to " + day(d[d.length - 1]) : ""}) as ${label(v)}? Holidays still ticked would be marked too.`, yes: "Yes, save to Frappe", run: () => sendDays("attendance", d, { status: v }, `marked ${label(v)}`) };
    } else if (kind === "skip") {
      const d = picked();
      ask = { text: `Set aside ${count(d.length, "day")} as holidays or days off? The app stops asking about them. Nothing is sent to Frappe.`, yes: "Yes, set aside", run: () => sendDays("skip", d, {}, "set aside") };
    } else if (kind === "leave") {
      const l = desk.leaves.find(l => l.name === b.dataset.id);
      ask = { text: `${v} ${l.who}'s leave, ${span(l)}?`, yes: `Yes, ${v.toLowerCase()}`, run: () => sendLeave(l, v) };
    }
    said = null;
    redraw();
    return true;
  }

  return {
    html, act,
    onChange: fn => { redraw = fn; },
    // Closing the desk forgets what was read, so it's always fresh when opened. True if anything was saved.
    close() { if (busy) return false; const was = changed; desk = null; failed = false; ask = said = null; changed = false; return was; },
  };
})();
