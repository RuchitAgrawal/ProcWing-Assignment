import json
import os
import time

from . import accounts, mail, replies
from .store import connect, get, local


def predict(engine, msg):
    if not os.getenv("OPENAI_API_KEY"):
        return None
    with connect(engine.path, False) as db:
        if db.execute("select 1 from incoming where message_id=?", (msg["mid"],)).fetchone():
            return None
        ids, issue = engine.match(db, msg["sender"], msg["subject"], msg["body"], msg["refs"])
        if issue:
            return None
        context = {}
        for no in ids:
            row = get(db, no)
            previous = json.loads(row["facts"] or "{}")
            context[no] = {
                "status": row["status"],
                "balance": accounts.inr(accounts.totals(db, row)[2]),
                "commitments": previous.get("schedule", []),
            }
    return replies.interpret_with_model(msg["body"], local(msg["received"]).date(), context)


def poll(engine):
    account = os.environ["MAIL_USER"] + "@" + os.environ["IMAP_HOST"]
    with connect(engine.path, False) as db:
        since = db.execute("select min(at) from events where title='Follow-up started'").fetchone()[
            0
        ]
        threads = {r[0] for r in db.execute("select message_id from outgoing")}
        cursor = db.execute("select * from mailbox where account=?", (account,)).fetchone()
    senders = {addr.lower() for addr in engine.mapping.values()}
    for validity, uid, msg in mail.fetch(since or time.time(), senders, threads, cursor):
        prediction = predict(engine, msg) if msg else None
        # A failed transaction must leave this UID eligible for the next poll.
        with connect(engine.path) as db:
            if msg:
                engine.receive(db, **msg, predictions=prediction)
            db.execute("insert or replace into mailbox values(?,?,?)", (account, validity, uid))
    engine.checked = time.time()
