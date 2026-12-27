import json
import os
import re
import smtplib
import time
from email.utils import make_msgid

from . import accounts, mail, matching
from .replies import classify, clean
from .store import (
    DAY,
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
    def __init__(self, path, live=False, mapping=None, speed=60, grace=1, accelerated=False):
        self.path = path
        self.live = live
        self.mapping = mapping or {}
        self.speed = speed
        self.unit = speed if live else DAY
        self.promise_unit = self.unit if accelerated else DAY
        self.accelerated = accelerated
        self.grace = grace
        self.steps = playbook()
        self.error = None
        self.checked = None
        if speed < 1 or grace <= 0:
            raise ValueError("Check day length and grace period")
        with connect(path) as db:
            initialize(db)
            load(db)
            for row in db.execute("select * from invoices where facts is not null").fetchall():
                facts = json.loads(row["facts"])
                if any("due" not in part for part in facts.get("schedule", [])):
                    accounts.plan(facts, row["changed"], self.promise_unit)
                    if facts.get("intent") == "paid":
                        facts["balance_promise"] = True
                    db.execute(
                        "update invoices set facts=? where invoice_no=?",
                        (json.dumps(facts), row["invoice_no"]),
                    )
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

    def decide(self, db, row, ts, action, note, payment=None, deduction=0):
        status = row["status"]
        confirming = action == "confirm" and status == "verification"
        recording = action == "record" and status in (
            "promised",
            "missed",
            "partially_paid",
            "unclear",
        )
        if confirming or recording:
            step = row["step"]
            wait = (
                self.steps[step]["day"] - self.steps[step - 1]["day"]
                if 0 < step < len(self.steps)
                else self.grace
            )
            return accounts.settle(db, row, ts, note, payment, deduction, self.unit, wait)
        if action not in ACTIONS.get(status, []):
            raise ValueError("This action is no longer available.")
        if action == "close" and not note and status != "dispute":
            raise ValueError("Add a closing note.")
        if action == "close":
            title = "Invoice closed"
            change(
                db,
                row,
                ts,
                title,
                note or title,
                "Operator",
                status="closed",
                due=None,
            )
            return
        retained = None
        if action == "reject":
            facts = json.loads(row["facts"] or "{}")
            if accounts.next_part(facts):
                facts["rejected"] = True
                retained = json.dumps(facts)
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
            status="partially_paid"
            if accounts.totals(db, row)[2] < row["amount_inr"] * 100
            else "chasing",
            due=ts + self.unit * wait,
            step=step,
            cycle=cycle,
            replied=0,
            failures=0,
            reply=row["reply"] if retained else None,
            facts=retained,
        )

    def match(self, db, sender, subject, body, refs):
        return matching.match(db, self.recipient, sender, subject, body, refs)

    def receive(
        self,
        db,
        mid,
        sender,
        subject,
        body,
        refs,
        received,
        manual=None,
        predictions=None,
        verified=False,
    ):
        body = clean(body)
        if not manual:
            if db.execute("select 1 from incoming where message_id=?", (mid,)).fetchone():
                return
            ids, issue = self.match(db, sender, subject, body, refs)
            if not body and issue != "Unverified sender":
                ids, issue = [], "No readable reply"
            if (
                not ids
                and issue != "Unverified sender"
                and re.search(r"\bunsubscribe\b|stop emailing", body, re.I)
            ):
                ids = [
                    r["invoice_no"]
                    for r in db.execute("select * from invoices")
                    if self.recipient(r) == sender and r["cycle"]
                ]
                if ids:
                    issue = None
            if issue == "Unverified sender":
                for ref in reversed(refs):
                    candidate = db.execute(
                        "select invoice from outgoing where message_id=?", (ref,)
                    ).fetchone()
                    if candidate:
                        ids = [candidate[0]]
                        break
            db.execute(
                "insert into incoming values(?,?,?,?,?,?,?)",
                (mid, sender, subject, body, received, ",".join(ids), issue),
            )
            if issue:
                event(db, None, received, "Unmatched reply", issue, "Agent", body)
                return
        else:
            ids = [manual]
            if not get(db, manual)["cycle"] or (
                self.recipient(get(db, manual)) != sender and not verified
            ):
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
                accounts.inr(accounts.totals(db, row)[2]),
                shared=len(ids) > 1,
                prediction=predictions.get(no, predictions["default"]) if predictions else None,
            )
            kind = facts["intent"]
            if kind == "promise" and not facts["schedule"][0]["date"] and len(ids) == 1:
                linked = matching.related_promise(db, row, body, received)
                if linked:
                    facts["schedule"][0]["date"], facts["related"] = linked
            accounts.plan(facts, received, self.promise_unit)
            if kind == "paid":
                facts["claim"] = mid
                if facts["schedule"]:
                    facts["balance_promise"] = True
                elif row["facts"]:
                    previous = json.loads(row["facts"] or "{}")
                    facts["schedule"] = previous.get("schedule", [])
                    if previous.get("balance_promise"):
                        facts["balance_promise"] = True
            title = {
                "paid": "Payment reported",
                "dispute": "Invoice disputed",
                "promise": "Payment promised",
                "other": "Reply received",
                "opt_out": "Contact stopped",
            }[kind]
            if kind == "opt_out" and not verified:
                db.execute("insert or ignore into blocked values (?)", (sender,))
                for other in db.execute(
                    "select * from invoices where status in ('chasing','partially_paid','ready','promised')"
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
            if facts["request"]:
                db.execute(
                    "insert into requests(invoice,kind,body) values (?,?,?)",
                    (no, facts["request"], body),
                )
                title = facts["request"]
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
                    decision = accounts.promise_state(facts, accounts.totals(db, row)[2])
                    status, due, reason = decision["status"], decision["due"], decision["reason"]
                    if facts.get("related"):
                        reason += " Same date as " + facts["related"] + "."
                update["reply"] = body
            if kind == "other" and status in ("chasing", "partially_paid", "exhausted"):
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
        prior = json.loads(row["facts"] or "{}")
        commitment = accounts.next_part(prior)
        if row["status"] == "promised" or (
            commitment and commitment.get("due") and commitment["due"] <= now
        ):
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
            if commitment and commitment.get("due"):
                change(
                    db,
                    row,
                    now,
                    "Sequence complete",
                    "Remaining promise still pending.",
                    status="promised",
                    due=commitment["due"],
                )
                return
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
        balance = accounts.totals(db, row)[2]
        values = dict(row, amount_inr=accounts.inr(balance))
        mid = make_msgid(domain="procwing.local")
        claimed = db.execute(
            """insert into outgoing values(?,?,?,?,?,?,?,'sending')
          on conflict(invoice,cycle,step) do update set state='sending',recipient=excluded.recipient,body=excluded.body,subject=excluded.subject
          where outgoing.state='failed'""",
            (
                mid,
                no,
                row["cycle"],
                step,
                self.recipient(row),
                template["subject"].format(**values),
                template["body"].format(**values),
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
            # A disconnect after SMTP DATA can mean the server already accepted the message.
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
                status=row["status"] if retry else "delivery",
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
                # Rejected claims resume chasing, but a separate balance promise can expire first.
                for candidate in db.execute(
                    "select * from invoices where status in ('chasing','partially_paid') and facts is not null"
                ).fetchall():
                    pending = accounts.next_part(json.loads(candidate["facts"]))
                    if pending and pending.get("due") and pending["due"] < candidate["due"]:
                        db.execute(
                            "update invoices set due=? where invoice_no=?",
                            (pending["due"], candidate["invoice_no"]),
                        )
                due = db.execute(
                    "select * from invoices where status in ('chasing','partially_paid','promised') and due<=? order by due,invoice_no limit 1",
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
