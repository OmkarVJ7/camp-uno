"""Promise Keeper (agent #4): the list of promises made to clients and leads, and which are slipping.

The agent finds promises in tickets, Slack, mail and CRM notes and saves them here; Camp Uno watches
the dates, at no Claude cost. The list is data\\promises.json on this PC. Nothing is sent or changed
anywhere else. What Omkar decides on screen (kept, new date, not a promise) is never undone by the agent.

For the agent, from the project folder:
    .venv\\Scripts\\python.exe app\\promises.py list
    .venv\\Scripts\\python.exe app\\promises.py save <file.json>
"""
import json
import re
import sys
import uuid
from datetime import date, datetime
from pathlib import Path

import collectors

FILE = collectors.DATA / "promises.json"
TEXT = {"to": 80, "what": 240, "by": 60, "owner": 60, "note": 400, "source": 160, "ticket": 40}   # field: max length
STATUSES = ("open", "kept", "dropped")
SOON_DAYS = 3


def read():
    try:
        saved = json.loads(FILE.read_text(encoding="utf-8"))
        return {"ranAt": saved.get("ranAt"), "promises": list(saved["promises"])}
    except FileNotFoundError:
        return {"ranAt": None, "promises": []}


def write(data):
    collectors.write_atomic(FILE, json.dumps(data, indent=1, ensure_ascii=False))


def a_date(value, name):
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise ValueError(f"{name} must look like 2026-12-28, not {value!r}") from None


def clean(entry):
    """One promise from the agent, checked. It must say to whom, what, when it was made, and where that's written."""
    if not isinstance(entry, dict):
        raise ValueError("each promise must be an object")
    out = {k: " ".join(str(entry.get(k) or "").split())[:n] for k, n in TEXT.items()}
    missing = [k for k in ("to", "what", "source") if not out[k]]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")
    out["made"], out["due"] = a_date(entry.get("made"), "made"), a_date(entry.get("due"), "due")
    if not out["made"]:
        raise ValueError("missing made (the date of the promise)")
    out["url"] = entry["url"] if re.fullmatch(r"https?://\S+", str(entry.get("url") or "")) else ""
    out["status"] = entry.get("status") or "open"
    if out["status"] not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    if out["status"] != "open" and not out["note"]:
        raise ValueError("a promise is only kept or dropped with a note saying how you know")
    return out


def save_run(entries):
    """Adds the agent's new promises and updates the ones it names by id. Checks everything before saving anything."""
    if not isinstance(entries, list):
        raise ValueError("expected a list of promises")
    data, counts = read(), {"added": 0, "updated": 0, "left as Omkar set them": 0}
    known = {p["id"]: p for p in data["promises"]}
    checked = []
    for i, entry in enumerate(entries, 1):
        try:
            checked.append((clean(entry), entry.get("id")))
        except ValueError as e:
            raise ValueError(f"promise {i}: {e}") from None
        if checked[-1][1] and checked[-1][1] not in known:
            raise ValueError(f"promise {i}: no promise has the id {checked[-1][1]!r}")
    for new, id in checked:
        if not id:
            data["promises"].append({"id": uuid.uuid4().hex[:8], **new})
            counts["added"] += 1
        elif known[id].get("decided"):
            counts["left as Omkar set them"] += 1
        else:
            if known[id]["due"] and new["due"] and new["due"] > known[id]["due"]:   # a promise that moved is worth seeing
                new["was"] = known[id].get("was") or known[id]["due"]
            known[id].update(new)
            counts["updated"] += 1
    data["ranAt"] = datetime.now().isoformat(timespec="minutes")
    write(data)
    return counts


def decide(id, action, due=None):
    """Omkar's own call, from the desk. It stands: the agent can't change it back."""
    data = read()
    p = next((p for p in data["promises"] if p["id"] == id), None)
    if not p:
        raise ValueError("that promise is gone")
    if action in ("kept", "dropped"):
        p.update(status=action, decided=date.today().isoformat())
    elif action == "reopen":
        p["status"] = "open"
        p.pop("decided", None)
    elif action == "date":
        new = a_date(due, "due")
        if not new:
            raise ValueError("pick a date")
        p["was"] = p.get("was") or p["due"]
        p["due"] = new
    else:
        raise ValueError("unknown choice")
    write(data)


def for_page():
    today = date.today()
    data = read()
    for p in data["promises"]:
        left = (date.fromisoformat(p["due"]) - today).days if p["due"] else None
        p["left"] = left
        p["group"] = p["status"] if p["status"] != "open" else "nodate" if left is None else "late" if left < 0 else "soon" if left <= SOON_DAYS else "later"
    data["promises"].sort(key=lambda p: (p["due"] or p["made"], p["to"]))
    return data


def summary_item():
    """One line for today's track, when something is late or due today."""
    found = [p for p in for_page()["promises"] if p["status"] == "open" and p["left"] is not None and p["left"] <= 0]
    if not found:
        return []
    late = sorted((p for p in found if p["left"] < 0), key=lambda p: p["left"])
    names = list(dict.fromkeys(p["to"] for p in late or found))
    return [{"id": "promises", "stamp": today_stamp(found), "area": "product", "stage": "Promises", "src": "promises",
             "title": f"{collectors.plural(len(late), 'promise')} overdue" if late else f"{collectors.plural(len(found), 'promise')} due today",
             "sub": ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else ""),
             "when": f"{collectors.plural(-late[0]['left'], 'day')} late" if late else "Today", "due": "overdue" if late else "today",
             "late": -late[0]["left"] if late else 0, "priority": 1.3, "done": False, "url": None}]


def today_stamp(found):
    # Changes with the day and with the promises in it, so an earlier "done" mark can't hide a new one.
    return date.today().isoformat() + ":" + ",".join(sorted(p["id"] for p in found))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if sys.argv[1:] == ["list"]:
            print(json.dumps(read(), indent=1, ensure_ascii=False))
        elif len(sys.argv) == 3 and sys.argv[1] == "save":
            print(json.dumps(save_run(json.loads(Path(sys.argv[2]).read_text(encoding="utf-8-sig")))))
        else:
            sys.exit(__doc__)
    except (ValueError, OSError) as e:
        sys.exit(f"Nothing saved: {e}")
