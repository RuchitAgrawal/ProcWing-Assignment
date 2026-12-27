import csv
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from string import Formatter
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
IST = ZoneInfo("Asia/Kolkata")
DAY = 86400
DEMO_START = datetime(2026, 12, 14, 9, tzinfo=IST).timestamp()


def local(ts):
    return datetime.fromtimestamp(ts, IST)


def samples():
    lines = (DATA / "sample_replies.md").read_text().splitlines()
    return [line.strip()[2:] for line in lines if line.strip().startswith("> ")]


def playbook(path=DATA / "playbook.json"):
    steps = json.loads(path.read_text())["steps"]
    for i, s in enumerate(steps):
        if (
            s["step"] != i + 1
            or not s["name"]
            or not isinstance(s["day"], int)
            or (s["day"] <= steps[i - 1]["day"] if i else s["day"] != 0)
        ):
            raise ValueError("Invalid step order")
        if "\n" in s["subject"] or "\r" in s["subject"]:
            raise ValueError("Invalid subject")
        for field in ("subject", "body"):
            if not s[field] or any(
                name is not None
                and name not in {"invoice_no", "amount_inr", "contact_name", "due_date"}
                for _, name, _, _ in Formatter().parse(s[field])
            ):
                raise ValueError("Invalid template")
    if not steps:
        raise ValueError("No steps")
    return steps


@contextmanager
def connect(path, write=True):
    db = sqlite3.connect(path, timeout=25)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("begin immediate" if write else "begin")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def initialize(db):
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS mailbox(
        account TEXT PRIMARY KEY, validity TEXT NOT NULL, last_uid INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS requests(
        id INTEGER PRIMARY KEY, invoice TEXT REFERENCES invoices(invoice_no), body TEXT,
        kind TEXT, resolved INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS settlements(
        id INTEGER PRIMARY KEY, invoice TEXT REFERENCES invoices(invoice_no), at REAL,
        cash INTEGER CHECK(cash>=0), deduction INTEGER CHECK(deduction>=0),
        claim TEXT, note TEXT);
    CREATE INDEX IF NOT EXISTS settlements_invoice ON settlements(invoice);
    CREATE TABLE IF NOT EXISTS clock (id INTEGER PRIMARY KEY, base REAL, updated REAL, running INTEGER);
    CREATE TABLE IF NOT EXISTS invoices(
      invoice_no TEXT PRIMARY KEY, customer TEXT, contact_name TEXT, contact_email TEXT,
      invoice_date TEXT, due_date TEXT, amount_inr INTEGER, status TEXT DEFAULT 'ready',
      version INTEGER DEFAULT 0, cycle INTEGER DEFAULT 0, step INTEGER DEFAULT 0,
      due REAL, replied INTEGER DEFAULT 0, reply TEXT, facts TEXT, changed REAL,
      reason TEXT, failures INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS events(
      id INTEGER PRIMARY KEY, invoice TEXT REFERENCES invoices(invoice_no), at REAL, actor TEXT,
      title TEXT, reason TEXT, body TEXT, old TEXT, status TEXT);
    CREATE TABLE IF NOT EXISTS outgoing(
      message_id TEXT PRIMARY KEY, invoice TEXT REFERENCES invoices(invoice_no),
      cycle INTEGER, step INTEGER, recipient TEXT, subject TEXT, body TEXT, state TEXT,
      UNIQUE(invoice,cycle,step));
    CREATE TABLE IF NOT EXISTS incoming(
      message_id TEXT PRIMARY KEY, sender TEXT, subject TEXT, body TEXT, received REAL,
      links TEXT, issue TEXT);
    CREATE TABLE IF NOT EXISTS blocked(address TEXT PRIMARY KEY);
    """)
    db.execute("begin immediate")
    # Prior versions only allowed full settlement.
    db.execute("""insert into settlements(invoice,at,cash,deduction,note)
        select invoice_no,changed,amount_inr*100,0,'Migrated full settlement'
        from invoices where status='paid' and not exists
        (select 1 from settlements where invoice=invoice_no)""")
    db.execute("insert or ignore into clock values (1,?,?,0)", (DEMO_START, time.time()))


def load(db, path=DATA / "invoices.csv"):
    fields = (
        "invoice_no customer contact_name contact_email invoice_date due_date amount_inr".split()
    )
    with path.open(encoding="utf-8-sig", newline="") as f:
        for line, row in enumerate(csv.DictReader(f), 2):
            try:
                values = [row[k].strip() for k in fields]
                no, _, _, email, start, due, amount = values
                if (
                    not all(values)
                    or not re.fullmatch(r"INV-\d+", no)
                    or not re.fullmatch(r"[^@\s]+@[^@\s]+", email)
                    or date.fromisoformat(due) < date.fromisoformat(start)
                    or int(amount) <= 0
                ):
                    raise ValueError
                values[-1] = int(amount)
                old = db.execute(
                    "select " + ",".join(fields) + " from invoices where invoice_no=?", (no,)
                ).fetchone()
                if old and list(old) != values:
                    raise ValueError
                db.execute(
                    "insert or ignore into invoices("
                    + ",".join(fields)
                    + ") values (?,?,?,?,?,?,?)",
                    values,
                )
            except (ValueError, AttributeError, KeyError) as e:
                raise ValueError(f"Invalid or conflicting invoice on line {line}") from e


def get(db, no):
    row = db.execute("select * from invoices where invoice_no=?", (no,)).fetchone()
    if not row:
        raise ValueError("Unknown invoice")
    return dict(row)


def event(db, no, ts, title, reason, actor="Agent", body=None, old=None, status=None):
    db.execute(
        "insert into events(invoice,at,actor,title,reason,body,old,status) values(?,?,?,?,?,?,?,?)",
        (no, ts, actor, title, reason, body, old, status),
    )


def change(db, row, ts, title, reason, actor="Agent", body=None, **fields):
    status = fields.get("status", row["status"])
    fields.update(changed=ts, version=row["version"] + 1, reason=reason)
    columns = ",".join(k + "=?" for k in fields)
    db.execute(
        f"update invoices set {columns} where invoice_no=?", (*fields.values(), row["invoice_no"])
    )
    event(db, row["invoice_no"], ts, title, reason, actor, body, row["status"], status)
