import json
import re

from .accounts import next_part
from .store import get

COUNT = {"both": 2, "two": 2, "three": 3, "four": 4, "five": 5}


def match(db, recipient, sender, subject, body, refs):
    thread = None
    for ref in reversed(refs):
        found = db.execute(
            "select invoice,recipient from outgoing where message_id=?", (ref,)
        ).fetchone()
        if found:
            if sender != found["recipient"]:
                return [], "Unverified sender"
            thread = found["invoice"]
            break
    ids = set(re.findall(r"\bINV-\d+\b", body.upper()))
    subject_ids = set(re.findall(r"\bINV-\d+\b", subject.upper()))
    if thread and ((ids and thread not in ids) or (subject_ids and thread not in subject_ids)):
        return [], "Invoice and thread references disagree"
    if not ids:
        ids = subject_ids or ({thread} if thread else set())
    eligible = {
        r["invoice_no"]: r["customer"]
        for r in db.execute("select * from invoices where cycle>0")
        if recipient(r) == sender
    }
    if not ids and len(eligible) == 1 and body:
        ids = set(eligible)
    if ids and subject_ids and not subject_ids.issubset(ids):
        return [], "Subject and reply reference different invoices"
    group = re.search(
        r"\b(both)(?:\s+(?:the )?(?:invoices|bills))?\b|\ball\s+(?:(two|three|four|five|\d{1,2})\b|(?:the )?(?:invoices|bills)\b)",
        body,
        re.I,
    )
    if group and len(ids) <= 1:
        word = (group[1] or group[2] or "").lower()
        count = int(word) if word.isdigit() else COUNT.get(word)
        active = {n for n in eligible if get(db, n)["status"] not in ("paid", "closed", "opt_out")}
        if not ids <= active or (count and len(active) != count):
            return [], "Invoice count differs from active records"
        ids = active
    if not ids or not ids <= eligible.keys() or len({eligible[n] for n in ids}) != 1:
        return [], "Check customer and invoice references"
    return sorted(ids), None


def related_promise(db, row, body, received):
    if not re.search(r"\b(?:along with|together with|same (?:time|day|date) as)\b", body, re.I):
        return None
    others = db.execute(
        """select * from invoices where customer=? and invoice_no<>?
                       and status not in ('paid','closed','opt_out')""",
        (row["customer"], row["invoice_no"]),
    ).fetchall()
    if len(others) == 1 and others[0]["status"] == "promised" and others[0]["due"] > received:
        facts = json.loads(others[0]["facts"])
        if len(facts["schedule"]) == 1:
            return next_part(facts)["date"], others[0]["invoice_no"]
    return None
