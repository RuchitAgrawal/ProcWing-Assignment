import json
import re
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .store import DAY, IST, change


def paise(value):
    if not re.fullmatch(r"\d{1,12}(?:\.\d{1,2})?", str(value)):
        raise ValueError("Enter a nonnegative INR amount with up to two decimal places.")
    return int(Decimal(str(value)) * 100)


def inr(value):
    return value // 100 if value % 100 == 0 else value / 100


def totals(db, row):
    cash, discount = db.execute(
        "select coalesce(sum(cash),0),coalesce(sum(deduction),0) from settlements where invoice=?",
        (row["invoice_no"],),
    ).fetchone()
    return cash, discount, row["amount_inr"] * 100 - cash - discount


def suggestions(row, facts, balance):
    amounts = facts.get("amounts", [])
    shared = facts.get("shared")
    deduction = 0
    rate = re.search(
        r"\btds(?:\s+of|\s+at|\s*@)?\s*(\d{1,2}(?:\.\d{1,2})?)\s*%", row["reply"] or "", re.I
    )
    if rate and amounts and not shared:
        proposed = int((Decimal(rate[1]) * row["amount_inr"]).quantize(Decimal("1"), ROUND_HALF_UP))
        if proposed + paise(amounts[0]) == balance:
            deduction = proposed
    unspecified_partial = re.search(
        r"\b(partial(?:ly)?|part payment|advance|installment|balance (?:will|due))\b",
        row["reply"] or "",
        re.I,
    )
    payment = (
        None
        if shared or (unspecified_partial and not amounts)
        else amounts[0]
        if amounts
        else inr(balance)
    )
    return payment, inr(deduction)


def deadline(day, received, unit):
    end = (datetime.fromisoformat(day).replace(tzinfo=IST) + timedelta(days=1)).timestamp()
    return received + (end - received) * unit / DAY


def plan(facts, received, unit):
    for part in facts["schedule"]:
        part["remaining"] = part["amount"]
        part["due"] = deadline(part["date"], received, unit) if part["date"] else None


def next_part(facts):
    return next(
        (part for part in facts.get("schedule", []) if part.get("remaining", part["amount"]) != 0),
        None,
    )


def promise_state(facts, balance):
    part = next_part(facts)
    if not part:
        if facts.get("intent") == "promise" and not facts.get("verified"):
            return {"status": "unclear", "due": None, "reason": "Check the installment values."}
        return None
    total = sum(paise(p.get("remaining", p["amount"]) or 0) for p in facts["schedule"])
    dates = [p["date"] for p in facts["schedule"] if p["date"]]
    if (
        dates != sorted(dates)
        or not part.get("due")
        or not part.get("remaining")
        or total > balance
        or (facts["shared"] and facts["amounts"])
    ):
        return {
            "status": "unclear",
            "due": None,
            "reason": "Check the commitment dates and amounts.",
        }
    return {
        "status": "promised",
        "due": part["due"],
        "reason": f"Payment promised by {part['date']}.",
    }


def allocate(facts, credit, balance):
    # A claim that also promises the balance already excludes the claimed payment.
    if not balance:
        for part in facts.get("schedule", []):
            part["remaining"] = 0
        return
    if facts.pop("balance_promise", False):
        schedule = facts["schedule"]
        if len(schedule) == 1 and schedule[0]["inferred"] and not facts["shared"]:
            schedule[0]["amount"] = schedule[0]["remaining"] = inr(balance)
        return
    for part in facts.get("schedule", []):
        remaining = part.get("remaining", part["amount"])
        if remaining is None:
            break
        amount = paise(remaining)
        used = min(amount, credit)
        part["remaining"] = inr(amount - used)
        credit -= used


def settle(db, row, ts, note, payment, deduction, unit, wait):
    no = row["invoice_no"]
    facts = json.loads(row["facts"] or "{}")
    balance = totals(db, row)[2]
    if payment is None:
        if row["status"] != "verification" or facts.get("shared"):
            raise ValueError("Enter the amount verified for this invoice.")
        payment = suggestions(row, facts, balance)[0]
    cash = paise(payment)
    adjustment = paise(deduction)
    if cash + adjustment <= 0 or cash + adjustment > balance:
        raise ValueError(
            "The settlement must be positive and cannot exceed the outstanding balance."
        )
    if adjustment and not note:
        raise ValueError("Add a note for the verified deduction.")
    claim = facts.get("claim") if row["status"] == "verification" else None
    if claim and facts.get("shared") and facts["amounts"]:
        allocated = db.execute(
            "select coalesce(sum(cash),0) from settlements where claim=?", (claim,)
        ).fetchone()[0]
        if allocated + cash > paise(facts["amounts"][0]):
            raise ValueError("This exceeds the unallocated amount of the shared payment.")
    db.execute(
        "insert into settlements(invoice,at,cash,deduction,claim,note) values(?,?,?,?,?,?)",
        (no, ts, cash, adjustment, claim, note),
    )
    balance -= cash + adjustment
    facts["verified"] = True
    allocate(facts, cash + adjustment, balance)
    decision = {"status": "paid", "due": None}
    if balance:
        decision = promise_state(facts, balance) or {
            "status": "partially_paid",
            "due": ts + unit * wait,
        }
        if decision["status"] == "promised" and decision["due"] <= ts:
            decision = {"status": "missed", "due": None}
    reason = f"Received ₹{inr(cash):,.2f}. Deduction ₹{inr(adjustment):,.2f}. Outstanding ₹{inr(balance):,.2f}."
    if decision.get("reason"):
        reason += " " + decision.pop("reason")
    change(
        db,
        row,
        ts,
        "Payment confirmed" if not balance else "Partial payment verified",
        (reason + " " + note).strip(),
        "Operator",
        facts=json.dumps(facts),
        **decision,
    )
