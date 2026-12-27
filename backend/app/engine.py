import json
import os
import re
import smtplib
import time
from datetime import datetime, timedelta
from email.utils import make_msgid

from . import mail
from .replies import classify, clean
from .store import (
    DAY,
    IST,
    change,
    connect,
    event,
    get,
    initialize,
    load,
    local,
    playbook,
)

ATTENTION = {
    "verification",
    "dispute",
    "missed",
    "silent",
    "exhausted",
    "unclear",
    "delivery",
    "opt_out",
}
ACTIONS = {
    "verification": ["confirm", "reject"],
    "dispute": ["resolve", "close"],
    "delivery": ["retry", "skip", "close"],
    "opt_out": ["close"],
    **{k: ["resume", "close"] for k in ("missed", "silent", "exhausted", "unclear")},
}
CLOSED = {"paid", "closed"}


class Engine:
    def __init__(self, path, live=False, mapping=None, speed=60, grace=1):
        self.path = path
        self.live = live
        self.mapping = mapping or {}
        self.speed = speed
        self.unit = speed if live else DAY
        self.grace = grace
        self.steps = playbook()
        self.error = None
        self.checked = None
        if speed < 1 or grace <= 0:
            raise ValueError("Check day length and grace period")
        with connect(path) as db:
            initialize(db)
            load(db)
            for out in db.execute("select * from outgoing where state='sending'").fetchall():
                db.execute(
                    "update outgoing set state='uncertain' where message_id=?", (out["message_id"],)
                )
                change(
                    db,
                    get(db, out["invoice"]),
                    self.now(db),
                    "Delivery uncertain",
                    "Check the sent mailbox before retrying.",
                    status="delivery",
                    due=None,
                )

    def now(self, db):
        if self.live:
            return time.time()
        c = db.execute("select * from clock").fetchone()
        return c["base"] + c["running"] * (time.time() - c["updated"]) * DAY / self.speed

    def recipient(self, row):
        addr = row["contact_email"]
        return self.mapping.get(addr, "").lower() if self.live else addr

    def validate(self, db, row):
        addr = self.recipient(row)
        if (
            not re.fullmatch(r"[^@\s]+@[^@\s]+", addr)
            or self.live
            and (
                re.search(r"@(?:.*\.)?example\.(?:com|net|org)$", addr)
                or addr == os.getenv("MAIL_USER", "").lower()
            )
        ):
            raise ValueError("Map this customer to a controlled inbox first.")
        if db.execute("select 1 from blocked where address=?", (addr,)).fetchone():
            raise ValueError("Delivery to this address has been stopped.")

    def start(self, db, no, ts):
        row = get(db, no)
        if row["status"] != "ready" or local(ts).date().isoformat() <= row["due_date"]:
            raise ValueError("Only overdue invoices that have not started are eligible.")
        self.validate(db, row)
        change(
            db,
            row,
            ts,
            "Follow-up started",
            "Overdue invoice selected for follow-up.",
            "Operator",
            status="chasing",
            step=0,
            cycle=1,
            due=ts,
        )

    def decide(self, db, row, ts, action, note):
        status = row["status"]
        if action not in ACTIONS.get(status, []):
            raise ValueError("This action is no longer available.")
        if action == "close" and not note and status != "dispute":
            raise ValueError("Add a closing note.")
        if action in ("confirm", "close"):
            title = "Payment confirmed" if action == "confirm" else "Invoice closed"
            change(
                db,
                row,
                ts,
                title,
                note or title,
                "Operator",
                status="paid" if action == "confirm" else "closed",
                due=None,
            )
            return
        self.validate(db, row)
        titles = {
            "reject": "Payment not received",
            "resolve": "Dispute resolved",
            "resume": "Follow-up resumed",
            "retry": "Retry authorized",
            "skip": "Delivery confirmed manually",
        }
        step = row["step"]
        cycle = row["cycle"]
        if action in ("retry", "skip"):
            db.execute(
                "update outgoing set state=? where invoice=? and cycle=? and step=?",
                ("failed" if action == "retry" else "sent", row["invoice_no"], cycle, step),
            )
            step += action == "skip"
        if step == len(self.steps) and action != "skip":
            step = 0
            cycle += 1
        wait = (
            0
            if not step
            else self.grace
            if step == len(self.steps)
            else self.steps[step]["day"] - self.steps[step - 1]["day"]
        )
        change(
            db,
            row,
            ts,
            titles[action],
            note or "Continue the follow-up sequence.",
            "Operator",
            status="chasing",
            due=ts + self.unit * wait,
            step=step,
            cycle=cycle,
            replied=0,
            failures=0,
            reply=None,
            facts=None,
        )

    def match(self, db, sender, subject, body, refs):
        thread = None
        for ref in reversed(refs):
            found = db.execute("select * from outgoing where message_id=?", (ref,)).fetchone()
            if found:
                thread = found["invoice"]
                if sender != found["recipient"]:
                    return [], "Sender differs from the original recipient"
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
            if self.recipient(r) == sender
        }
        if not ids and len(eligible) == 1 and body:
            ids = set(eligible)
        if ids and subject_ids and not subject_ids.issubset(ids):
            return [], "Subject and reply reference different invoices"
        if not ids or not ids <= eligible.keys() or len({eligible[n] for n in ids}) != 1:
            return [], "Check customer and invoice references"
        if re.search(r"\ball three\b", body, re.I) and len(ids) == 1:
            group = {
                n
                for n, c in eligible.items()
                if c == eligible[next(iter(ids))] and get(db, n)["status"] not in CLOSED
            }
            if len(group) != 3:
                return [], "Cannot identify all three invoices"
            ids = group
        return sorted(ids), None

    def receive(self, db, mid, sender, subject, body, refs, received, manual=None):
        body = clean(body)
        if not manual:
            if db.execute("select 1 from incoming where message_id=?", (mid,)).fetchone():
                return
            ids, issue = self.match(db, sender, subject, body, refs)
            if not body:
                ids, issue = [], "No readable reply"
            if not ids and re.search(r"\bunsubscribe\b|stop emailing", body, re.I):
                ids = [
                    r["invoice_no"]
                    for r in db.execute("select * from invoices")
                    if self.recipient(r) == sender and r["cycle"]
                ]
                if ids:
                    issue = None
            db.execute(
                "insert into incoming values(?,?,?,?,?,?,?)",
                (mid, sender, subject, body, received, ",".join(ids), issue),
            )
            if issue:
                event(db, None, received, "Unmatched reply", issue, "Agent", body)
                return
        else:
            ids = [manual]
            if not get(db, manual)["cycle"] or self.recipient(get(db, manual)) != sender:
                raise ValueError("Sender does not match this invoice")
            db.execute("update incoming set links=?,issue=null where message_id=?", (manual, mid))
            event(
                db,
                manual,
                self.now(db),
                "Reply linked",
                "Operator verified the invoice reference.",
                "Operator",
            )
        for no in ids:
            row = get(db, no)
            facts = classify(
                body,
                local(received).date(),
                row["amount_inr"],
                shared=len(ids) > 1,
                model=self.live,
            )
            kind = facts["intent"]
            title = {
                "paid": "Payment reported",
                "dispute": "Invoice disputed",
                "promise": "Payment promised",
                "other": "Reply received",
                "opt_out": "Contact stopped",
            }[kind]
            if kind == "opt_out":
                db.execute("insert or ignore into blocked values (?)", (sender,))
                for other in db.execute(
                    "select * from invoices where status in ('chasing','ready','promised')"
                ).fetchall():
                    if other["invoice_no"] not in ids and self.recipient(other) == sender:
                        change(
                            db,
                            dict(other),
                            received,
                            title,
                            "Recipient requested no further email.",
                            status="opt_out",
                            due=None,
                            reply=body,
                        )
            if row["status"] in CLOSED:
                event(
                    db,
                    no,
                    received,
                    "Late reply",
                    "Invoice already settled or closed.",
                    "Agent",
                    body,
                )
                continue
            status = row["status"]
            due = row["due"]
            reason = "Reply logged. Current workflow continues."
            update = {}
            if kind == "other" or status == "opt_out":
                if status in ATTENTION and status != "silent":
                    event(db, no, received, title, "Kept the existing review open.", "Agent", body)
                    continue
                if status == "silent":
                    status = "exhausted"
                    reason = "Reply arrived after the last notice."
            else:
                update["facts"] = json.dumps(facts)
                due = None
                if kind == "paid":
                    status = "verification"
                    reason = "Confirm receipt before marking this invoice paid."
                    if len(ids) > 1 or facts["schedule"]:
                        reason = "Check the allocation and any remaining balance before confirming full payment."
                elif kind == "dispute":
                    status = "dispute"
                    reason = "Customer disputes the invoice. Review the reply before resuming."
                elif kind == "opt_out":
                    status = "opt_out"
                    reason = "Recipient requested no further email."
                else:
                    first = facts["schedule"][0]
                    if (
                        not first["date"]
                        or not first["amount"]
                        or first["amount"] > row["amount_inr"]
                        or (len(ids) > 1 and facts["amounts"])
                    ):
                        status = "unclear"
                        reason = "The promise needs a clear date and amount."
                    else:
                        status = "promised"
                        due = (
                            datetime.fromisoformat(first["date"]).replace(tzinfo=IST)
                            + timedelta(days=1)
                        ).timestamp()
                        reason = f"Payment promised by {first['date']}."
                update["reply"] = body
            if kind == "other" and status in ("chasing", "exhausted"):
                update["reply"] = body
            if kind == "promise" and row["status"] in ("verification", "dispute"):
                event(
                    db,
                    no,
                    received,
                    title,
                    "Existing decision still needed. Review the new commitment.",
                    body=body,
                )
                continue
            change(
                db,
                row,
                received,
                title,
                reason,
                body=body,
                status=status,
                due=due,
                replied=1,
                **update,
            )

    def prepare(self, db, row, now):
        no = row["invoice_no"]
        step = row["step"]
        if row["status"] == "promised":
            change(
                db,
                row,
                now,
                "Promise overdue",
                "Promised date passed without confirmed payment.",
                status="missed",
                due=None,
            )
            return
        if step == len(self.steps):
            if row["replied"]:
                change(
                    db,
                    row,
                    now,
                    "Review needed",
                    "Follow-ups ended without a payment decision.",
                    status="exhausted",
                    due=None,
                )
            else:
                change(
                    db,
                    row,
                    now,
                    "No reply",
                    "No response after the final notice.",
                    status="silent",
                    due=None,
                    reply=None,
                    facts=None,
                )
            return
        try:
            self.validate(db, row)
        except ValueError as err:
            change(db, row, now, "Delivery paused", str(err), status="delivery", due=None)
            return
        template = self.steps[step]
        mid = make_msgid(domain="procwing.local")
        claimed = db.execute(
            """insert into outgoing values(?,?,?,?,?,?,?,'sending')
          on conflict(invoice,cycle,step) do update set state='sending',recipient=excluded.recipient
          where outgoing.state='failed'""",
            (
                mid,
                no,
                row["cycle"],
                step,
                self.recipient(row),
                template["subject"].format(**row),
                template["body"].format(**row),
            ),
        )
        if not claimed.rowcount:
            raise RuntimeError("Duplicate send claim")
        return dict(
            db.execute(
                "select * from outgoing where invoice=? and cycle=? and step=?",
                (no, row["cycle"], step),
            ).fetchone()
        )

    def delivered(self, db, row, item, now, error=None):
        step = row["step"]
        if error:
            safe = isinstance(
                error,
                (
                    smtplib.SMTPResponseException,
                    smtplib.SMTPRecipientsRefused,
                    ConnectionRefusedError,
                ),
            )
            retry = safe and row["failures"] < 2
            db.execute(
                "update outgoing set state=? where message_id=?",
                ("failed" if safe else "uncertain", item["message_id"]),
            )
            reason = type(error).__name__ + (
                ". Retry scheduled." if retry else ". Check the sent mailbox before retrying."
            )
            change(
                db,
                row,
                now,
                "Email failed",
                reason,
                failures=row["failures"] + 1,
                status="chasing" if retry else "delivery",
                due=now + 15 * (row["failures"] + 1) if retry else None,
            )
            return
        db.execute("update outgoing set state='sent' where message_id=?", (item["message_id"],))
        last = step + 1 == len(self.steps)
        days = self.grace if last else self.steps[step + 1]["day"] - self.steps[step]["day"]
        base = now if last or self.live and now - row["due"] >= self.unit else row["due"]
        title = self.steps[step]["name"] + " sent"
        change(
            db,
            row,
            now,
            title,
            f"Step {step + 1} of {len(self.steps)} • {item['recipient']}",
            body=item["subject"] + "\n\n" + item["body"],
            step=step + 1,
            due=base + days * self.unit,
            failures=0,
        )

    def tick(self):
        while True:
            with connect(self.path) as db:
                now = self.now(db)
                due = db.execute(
                    "select * from invoices where status in ('chasing','promised') and due<=? order by due,invoice_no limit 1",
                    (now,),
                ).fetchone()
                if not due:
                    return
                row = dict(due)
                if not self.live:
                    now = row["due"]
                item = self.prepare(db, row, now)
                if not item:
                    continue
                if not self.live:
                    self.delivered(db, row, item, now)
                    continue
            error = None
            try:
                mail.send(item)
            except (OSError, ValueError, KeyError, smtplib.SMTPException) as exc:
                error = exc
            with connect(self.path) as db:
                self.delivered(db, row, item, self.now(db), error)
