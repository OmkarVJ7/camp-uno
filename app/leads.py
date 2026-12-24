"""Lead Follow-ups (agent #9): which leads are due a message, read from Frappe CRM.

Reading only, and no Claude: it picks and orders the leads. The agent's own chat decides with Omkar
who gets a message, and drafts it by his outreach rules.
"""
import json
import re
import urllib.parse
from datetime import date

import collectors
from clientdesk import plain

TODAY_COUNT = 10             # reconnects a day, from Omkar's outreach rules
FIELDS = ["name", "company_name", "lead_name", "custom_contact_person", "custom_pipeline_stage", "custom_next_followup_date",
          "custom_next_action_note", "custom_last_activity_date", "email_id", "mobile_no", "whatsapp_no", "city"]
LEAD_ID = re.compile(r"[A-Z]+-LEAD-\d{4}-\d{3,6}")


def due_leads():
    """Every active lead whose follow-up date has come, closest to a deal first, then most recently due.
    The first ten are today's: recent ones before old ones, because a thread two days cold beats one two months cold."""
    today = date.today()
    rows = collectors.frappe_get("/api/resource/Lead", {
        "fields": json.dumps(FIELDS), "order_by": "custom_next_followup_date desc", "limit_page_length": 0,
        "filters": json.dumps([["custom_next_followup_date", "is", "set"], ["custom_next_followup_date", "<=", today.isoformat()]])}, timeout=20)
    out = []
    for r in rows:
        stage = r["custom_pipeline_stage"] or ""
        if stage not in collectors.STAGES or stage == "Customer":   # closed, or a client: the Client Desk's job
            continue
        try:
            late = (today - date.fromisoformat(r["custom_next_followup_date"])).days
        except (ValueError, TypeError):   # one odd record mustn't hide the rest
            continue
        who = r["custom_contact_person"] or r["lead_name"] or ""
        firm = r["company_name"] or who or r["name"]
        out.append({"id": r["name"], "firm": firm, "who": who if who != firm else "", "stage": stage or "No stage", "rank": collectors.STAGES[stage][2],
                    "late": late, "old": late > collectors.BACKLOG_DAYS, "next": r["custom_next_action_note"] or "", "last": r["custom_last_activity_date"],
                    "email": bool(r["email_id"]), "phone": bool(r["mobile_no"] or r["whatsapp_no"]), "city": r["city"] or "",
                    "url": f"{collectors.FRAPPE}/app/lead/{urllib.parse.quote(r['name'])}"})
    out.sort(key=lambda l: (l["old"], l["rank"], l["late"]))
    for i, l in enumerate(out):
        l["today"] = i < TODAY_COUNT and not l["old"]
    return out


def lead(name):
    """One lead's latest CRM notes, newest first."""
    name = str(name)
    if not LEAD_ID.fullmatch(name):
        raise ValueError("not a lead number")
    doc = collectors.frappe_get(f"/api/resource/Lead/{name}", {}, timeout=20)
    notes = sorted(doc.get("notes") or [], key=lambda n: str(n.get("added_on") or n.get("creation") or ""), reverse=True)
    return {"id": name, "notes": [{"when": str(n.get("added_on") or n.get("creation") or "")[:10], "text": plain(n.get("note"), 600)} for n in notes[:4]]}
