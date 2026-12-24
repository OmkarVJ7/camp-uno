"""Client Desk (agent #10): the client tickets that need Omkar, read from Frappe Helpdesk.

Dhruv leads client communication and Omkar is the fallback, so a ticket only comes up here when
it's assigned to him, has stopped moving, or is done but the client hasn't been told. Reading only:
nothing here changes a ticket. It uses no Claude; the agent's own chat does the explaining and drafting.
"""
import html
import json
import os
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import collectors

HELPDESK = f"{collectors.FRAPPE}/helpdesk/tickets/"
CLOSED = ("Closed", "Resolved")
PAUSED = ("Waiting on Client", "Waiting on External", "Replied")   # someone outside has the next move
NOT_TOLD = "Done (client not told)"
STUCK_AFTER = {"P1": 1}      # working days without movement before a ticket comes to Omkar
STUCK_AFTER_OTHERS = 3
ME = "omkar"
AGENTS_FILE = collectors.DATA / "agents.json"   # {"10": the link that opens that agent's chat}; this PC only
CHAT_LINK = re.compile(r"claude://claude\.ai/epitaxy/local_[0-9a-f-]{36}")
# Assigning a ticket or liking it isn't progress on it.
NOT_MOVEMENT = ("Assigned", "Assignment Completed", "Like", "Deleted", "Shared", "Unshared", "Label")


def plain(text, limit=None):
    """Helpdesk's HTML as readable text."""
    text = re.sub(r"(?i)<(br|/p|/li|/div|/h\d)[^>]*>", "\n", text or "")
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    text = "\n".join(line for line in (" ".join(l.split()) for l in text.splitlines()) if line)
    return text[:limit].rstrip() + "…" if limit and len(text) > limit else text


def person(login):
    """The first name behind a login, near enough to recognise."""
    name = re.split(r"[.@]", login or "")[0]
    return {"neerajsingh": "Neeraj"}.get(name, name.capitalize()) or "Nobody"


def working_days(since, now):
    """Whole working days (Monday to Saturday) that have passed since a moment."""
    days, day = 0, since + timedelta(days=1)
    while day <= now:
        days += day.weekday() < 6
        day += timedelta(days=1)
    return days


def fetch(doctype, fields, filters=(), order="creation desc"):
    return collectors.frappe_get("/api/resource/" + urllib.parse.quote(doctype), {
        "fields": json.dumps(fields), "filters": json.dumps(list(filters)), "order_by": order, "limit_page_length": 0}, timeout=20)


def tickets():
    """Every open ticket with its owner, how long since it last moved, and why it needs Omkar (if it does)."""
    with ThreadPoolExecutor(4) as pool:
        open_ = pool.submit(fetch, "HD Ticket", ["name", "subject", "status", "priority", "customer", "creation", "modified"],
                            [["status", "not in", CLOSED]])
        owners = pool.submit(fetch, "ToDo", ["reference_name", "allocated_to"], [["reference_type", "=", "HD Ticket"], ["status", "=", "Open"]])
        notes = pool.submit(fetch, "Comment", ["reference_name", "creation"],
                            [["reference_doctype", "=", "HD Ticket"], ["comment_type", "not in", NOT_MOVEMENT]])
        replies = pool.submit(fetch, "HD Ticket Comment", ["reference_ticket", "creation"])
        rows, now = open_.result(), datetime.now()
        owner, moved = {}, {}
        for o in owners.result():
            owner.setdefault(o["reference_name"], []).append(o["allocated_to"])
        for name, at in [(n["reference_name"], n["creation"]) for n in notes.result()] + [(r["reference_ticket"], r["creation"]) for r in replies.result()]:
            moved[name] = max(moved.get(name, ""), at)
    out = []
    for t in rows:
        logins = sorted(owner.get(t["name"], []))
        last = datetime.fromisoformat(max(t["modified"], moved.get(t["name"], "")))
        still, mine = working_days(last, now), any(l.startswith(ME) for l in logins)
        limit = STUCK_AFTER.get(t["priority"], STUCK_AFTER_OTHERS)
        why = "yours" if mine else "not_told" if t["status"] == NOT_TOLD else "stuck" if t["status"] not in PAUSED and still >= limit else ""
        out.append({"id": t["name"], "title": t["subject"], "client": t["customer"] or "No client", "priority": t["priority"], "status": t["status"],
                    "owner": " & ".join(person(l) for l in logins) or "Nobody", "still": still, "why": why, "url": HELPDESK + urllib.parse.quote(t["name"])})
    return sorted(out, key=lambda t: (t["priority"], -t["still"]))


def summary_item(found):
    """One line on today's track for the whole desk, rather than a square per ticket."""
    mine = [t for t in found if t["why"] == "yours" and t["status"] not in PAUSED]
    urgent = [t for t in found if t["priority"] == "P1" and t["why"]]
    if not mine and not urgent:
        return []
    parts = [f"{len(mine)} assigned to you"] * bool(mine) + [f"{collectors.plural(len(urgent), 'P1')} waiting"] * bool(urgent)
    return [{"id": "client-desk", "stamp": datetime.now().date().isoformat(), "area": "product", "stage": "Clients", "src": "helpdesk",
             "title": "Client Desk", "sub": " · ".join(parts), "when": f"{len(urgent)} P1" if urgent else "Today", "due": "today",
             "late": 0, "priority": 1.4, "done": False, "url": f"{collectors.FRAPPE}/helpdesk"}]


def ticket(name):
    """One ticket in full: what it says and the latest notes on it."""
    name = str(name)
    if not re.fullmatch(r"\d{1,8}", name):
        raise ValueError("not a ticket number")
    with ThreadPoolExecutor(3) as pool:
        doc = pool.submit(collectors.frappe_get, f"/api/resource/HD%20Ticket/{name}", {}, 20)
        replies = pool.submit(fetch, "HD Ticket Comment", ["content", "commented_by", "creation"], [["reference_ticket", "=", name]])
        notes = pool.submit(fetch, "Comment", ["content", "comment_email", "creation"],
                            [["reference_doctype", "=", "HD Ticket"], ["reference_name", "=", name], ["comment_type", "=", "Comment"]])
        found = [(r["creation"], r["commented_by"], r["content"]) for r in replies.result()] + [(n["creation"], n["comment_email"], n["content"]) for n in notes.result()]
        found.sort(reverse=True)
        return {"id": name, "about": plain(doc.result().get("description"), 1800),
                "notes": [{"when": when[:16], "who": person(who), "text": plain(text, 700)} for when, who, text in found[:4]]}


# ---------- The agents' chats ----------

def agent_links():
    try:
        saved = json.loads(AGENTS_FILE.read_text(encoding="utf-8"))
        return {str(k): v for k, v in saved.items() if isinstance(v, str) and CHAT_LINK.fullmatch(v)}
    except (OSError, ValueError, AttributeError):
        return {}


def open_chat(agent):
    """Brings up an agent's chat in the Claude app. Only links saved on this PC can be opened."""
    link = agent_links().get(str(agent))
    if not link:
        raise ValueError("that agent has no chat yet")
    os.startfile(link)
