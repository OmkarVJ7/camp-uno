"""The HR desk: the only part of the app that changes anything in Frappe.

It can do exactly two things, and only when Omkar clicks and confirms in the HR office:
  1. mark his own attendance (Present or Work From Home) for days that aren't marked yet;
  2. approve or reject an open leave request that was sent to him, through Frappe's own workflow.
Before each change it reads the record again, and afterwards it reads it back, so "saved" means
Frappe has it. Everything is noted in data\\hr-log.md.
"""
import html
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime

import collectors

STATUSES = ("Present", "Work From Home")
ACTIONS = {"Approve": "Approved", "Reject": "Rejected"}   # workflow action: the state it leads to
WAITING = "Pending For Approval"
LOG_FILE = collectors.DATA / "hr-log.md"
one_at_a_time = threading.Lock()   # a double click can't save the same thing twice


class Refused(Exception):
    """Something the page should show as it is. `where` is the step in Frappe that refused, for the log."""
    where = ""


def frappe_post(path, body, timeout=30):
    import keyring
    key, secret = (keyring.get_password(collectors.KEYRING_SERVICE, k) for k in ("api_key", "api_secret"))
    if not (key and secret):
        raise Refused("Frappe key not found in the Windows key store")
    req = urllib.request.Request(collectors.FRAPPE + path, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Authorization": f"token {key}:{secret}", "Accept": "application/json", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        refused = Refused(reason(e, body := e.read()))
        refused.where = where(body)
        raise refused from e


def where(body):
    """The last steps Frappe took before refusing, from its error report: "file:line function > ..."."""
    try:
        trace = "".join(json.loads(json.loads(body)["exc"]))
    except (ValueError, TypeError, KeyError):
        return ""
    steps = re.findall(r'File "(?:.*/)?([^"/]+)", line (\d+), in (\w+)', trace)
    return " > ".join(f"{f}:{n} {fn}" for f, n, fn in steps[-6:])


def reason(error, body):
    """Frappe's own explanation, as plain text."""
    try:
        body = json.loads(body)
        texts = [json.loads(m).get("message", "") for m in json.loads(body.get("_server_messages") or "[]")]
        text = " ".join(t for t in texts if t) or body.get("exception") or ""
    except (ValueError, TypeError, AttributeError, OSError):
        text = ""
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())
    return f"Frappe said: {text[:200]}" if text else f"Frappe refused it (code {error.code})"


def log(text):
    new = not LOG_FILE.exists()
    with LOG_FILE.open("a", encoding="utf-8") as f:
        if new:
            f.write("# HR desk log\n\n_Every change Camp Uno made in Frappe HR, newest at the bottom._\n\n")
        f.write(f"- **{datetime.now():%a %d %b %Y, %H:%M}** · {text}\n")


def worked_days(leaves):
    """{request: {day: status}} for leave days already marked as worked. Frappe won't approve leave over those."""
    if not leaves:
        return {}
    rows = collectors.frappe_get("/api/resource/Attendance", {
        "fields": json.dumps(["employee", "attendance_date", "status"]),
        "filters": json.dumps([["employee", "in", sorted({r["employee"] for r in leaves})], ["docstatus", "=", 1],
                               ["status", "in", list(STATUSES)],
                               ["attendance_date", ">=", min(r["from_date"] for r in leaves)],
                               ["attendance_date", "<=", max(r["to_date"] for r in leaves)]]),
        "order_by": "attendance_date asc", "limit_page_length": 0}, timeout=15)
    return {r["name"]: {a["attendance_date"]: a["status"] for a in rows
                        if a["employee"] == r["employee"] and r["from_date"] <= a["attendance_date"] <= r["to_date"]}
            for r in leaves}


def desk():
    """What the HR office shows: the days still to mark, and the leave requests waiting on Omkar."""
    today, leaves, approver = date.today(), collectors.open_leaves(), collectors.hr_settings().get("approver")
    out = {"today": today.isoformat(), "days": None, "last": None, "leaves": None}
    try:
        marked, days = collectors.attendance_days(today, leaves)
        out["days"], out["last"] = [d.isoformat() for d in days], max(marked, default=None)
    except Exception:   # offline or refused: the page says it couldn't be read
        pass
    if leaves is not None and approver:
        showing, hidden = collectors.my_leaves(leaves)
        mine, hidden = showing + hidden, {r["name"] for r in hidden}
        try:
            worked = worked_days(mine)
        except Exception:   # only a warning is lost; Frappe still checks for itself
            worked = {}
        out["leaves"] = [{"name": r["name"], "who": r["employee_name"], "type": r["leave_type"], "from": r["from_date"],
                          "to": r["to_date"], "days": r["total_leave_days"], "balance": r["leave_balance"],
                          "reason": r["description"] or "", "modified": r["modified"], "worked": worked.get(r["name"], {}),
                          "hidden": r["name"] in hidden,
                          "url": f"{collectors.FRAPPE}/app/leave-application/{urllib.parse.quote(r['name'])}"}
                         for r in mine]
    return out


def clean_dates(dates):
    if not isinstance(dates, list) or not 0 < len(dates) <= 100:
        raise Refused("Pick at least one day")
    return sorted({date.fromisoformat(str(d)) for d in dates})


def mark_attendance(dates, status):
    """Marks each day in Frappe. Returns the days saved and, for any that weren't, why."""
    if status not in STATUSES:
        raise Refused("Only Present or Work From Home can be marked here")
    dates, today = clean_dates(dates), date.today()
    with one_at_a_time:
        leaves = collectors.open_leaves()
        if leaves is None:   # without them, a day he's asked off could be marked as worked
            raise Refused("Couldn't check your leave in Frappe, so nothing was marked. Try again in a moment.")
        marked, open_days = collectors.attendance_days(today, leaves)
        company = next(iter(marked.values()), None)
        problems = {}
        for d in dates:
            if d not in open_days:
                problems[d.isoformat()] = "already marked, on leave, or not a working day"
                continue
            try:
                frappe_post("/api/resource/Attendance", {"employee": collectors.EMPLOYEE, "attendance_date": d.isoformat(),
                                                         "status": status, "docstatus": 1, **({"company": company} if company else {})})
            except Refused as e:
                problems[d.isoformat()] = str(e)
            except OSError:   # no answer; the read-back below settles whether it was saved
                problems[d.isoformat()] = "no answer from Frappe"
        try:
            now_marked = collectors.attendance_days(today, leaves)[0]
        except Exception as e:
            log(f"Sent {status} for {', '.join(d.isoformat() for d in dates)}, but couldn't read it back")
            raise Refused("Sent, but couldn't read it back from Frappe. Check there before trying again.") from e
        saved = [d.isoformat() for d in dates if d in open_days and d.isoformat() in now_marked]
        problems = {d: why for d, why in problems.items() if d not in saved}
        for d in dates:
            if d.isoformat() not in saved:
                problems.setdefault(d.isoformat(), "Frappe didn't save it")
        if saved:
            log(f"Marked {status}: {', '.join(saved)}")
        for d, why in problems.items():
            log(f"Not marked {d}: {why}")
        return {"saved": saved, "problems": problems}


def skip_days(dates):
    """Holidays and days off: remembered on this PC only, so the app stops asking. Nothing goes to Frappe."""
    dates = clean_dates(dates)
    with one_at_a_time:
        settings = collectors.hr_settings()
        settings["off"] = sorted({*settings.get("off", []), *(d.isoformat() for d in dates)})
        collectors.write_atomic(collectors.HR_FILE, json.dumps(settings, indent=2))
    return {"saved": [d.isoformat() for d in dates], "problems": {}}


def hide_leave(name, modified, hide):
    """Hides a request from Camp Uno, or puts it back. Remembered on this PC only; Frappe isn't touched."""
    name = str(name)
    with one_at_a_time:
        settings = collectors.hr_settings()
        hidden = settings.setdefault("hidden", {})
        if hide:
            hidden[name] = str(modified)
        else:
            hidden.pop(name, None)
        collectors.write_atomic(collectors.HR_FILE, json.dumps(settings, indent=2))
    return {"saved": [name], "problems": {}}


def decide_leave(name, action, modified):
    """Approves or rejects one request, if it's still exactly the one shown on screen."""
    if action not in ACTIONS:
        raise Refused("Only Approve or Reject")
    path = "/api/resource/Leave%20Application/" + urllib.parse.quote(str(name), safe="")
    with one_at_a_time:
        doc = collectors.frappe_get(path, {}, timeout=15)
        approver = collectors.hr_settings().get("approver")
        if not approver or doc.get("leave_approver") != approver or doc.get("employee") == collectors.EMPLOYEE:
            raise Refused("That request isn't waiting on you")
        if doc.get("docstatus") != 0 or doc.get("workflow_state") != WAITING:
            raise Refused(f"That request is already {doc.get('workflow_state') or doc.get('status')}")
        if doc.get("modified") != modified:
            raise Refused("That request was changed in Frappe since you opened this. Check it again.")
        if action == "Approve":
            worked = worked_days([doc])[doc["name"]]
            if worked:
                raise Refused(f"{doc['employee_name']} is already marked as working on {', '.join(worked)}, so Frappe can't approve this leave. "
                              "Cancel that attendance in Frappe first, if they really were on leave.")
        problem, at = "Frappe didn't save it", ""
        try:
            frappe_post("/api/method/frappe.model.workflow.apply_workflow",
                        {"doc": json.dumps({"doctype": "Leave Application", "name": doc["name"]}), "action": action})
        except Refused as e:
            problem, at = str(e), e.where
        except OSError:
            problem = "No answer from Frappe"
        what = f"{doc['employee_name']}'s leave, {doc['from_date']} to {doc['to_date']} ({doc['name']})"
        try:
            after = collectors.frappe_get(path, {}, timeout=15)
        except Exception as e:
            log(f"Sent {action} for {what}, but couldn't read it back")
            raise Refused("Sent, but couldn't read it back from Frappe. Check there before trying again.") from e
        if after.get("workflow_state") != ACTIONS[action] or after.get("docstatus") != 1:
            log(f"Couldn't {action.lower()} {what}: {problem}" + (f" [at {at}]" if at else ""))
            raise Refused(problem)
        log(f"{ACTIONS[action]} {what}")
        return {"saved": [doc["name"]], "problems": {}}
