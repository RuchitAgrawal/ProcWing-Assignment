import time
import uuid

from .store import DAY, DEMO_START, connect, get, load, samples


def reply(engine, db, no, body, when):
    row = get(db, no)
    out = db.execute(
        "select * from outgoing where invoice=? and state='sent' order by rowid desc limit 1", (no,)
    ).fetchone()
    if not out:
        raise ValueError("Start follow-up first.")
    engine.receive(
        db,
        str(uuid.uuid4()),
        row["contact_email"],
        "Re: " + out["subject"],
        body,
        [out["message_id"]],
        when,
    )


def reset(engine, seed):
    if engine.live:
        raise ValueError("Demo only")
    with connect(engine.path) as db:
        for table in (
            "requests",
            "settlements",
            "events",
            "outgoing",
            "incoming",
            "blocked",
            "invoices",
        ):
            db.execute(f"delete from {table}")
        load(db)
        db.execute("update clock set base=?,running=0,updated=?", (DEMO_START, time.time()))
    if not seed:
        return
    cases = samples()

    def at(days, starts=(), responses=()):
        when = DEMO_START + days * DAY
        with connect(engine.path) as db:
            db.execute("update clock set base=?", (when,))
            for n in starts:
                engine.start(db, f"INV-{n}", when)
        engine.tick()
        with connect(engine.path) as db:
            for n, message in responses:
                reply(
                    engine,
                    db,
                    f"INV-{n}",
                    cases[message - 1] if isinstance(message, int) else message,
                    when,
                )

    at(0, [108, 117, 125, 114, 127])
    at(1, responses=[(114, 14)])
    at(3, [101, 102, 109, 110, 111, 120, 126, 131, 133, 134, 135, 138, 140, 143])
    at(3.1, responses=[(101, 1), (109, 11), (131, 31), (138, 36), (143, 41)])
    at(5, [103, 104, 106, 112, 115, 119, 123, 128, 129, 132, 137, 139, 141])
    at(5.15, responses=[(106, 7), (112, 12)])
    at(6.2, responses=[(119, 19), (123, 23)])
    at(7.2, responses=[(117, 17), (127, 27), (128, 28), (139, 37)])
    at(8)
    at(8.02, responses=[(103, 3)])
    at(8.055, responses=[(104, 5)])
    at(8.07)
    with connect(engine.path) as db:
        for no, action in [(112, "confirm"), (128, "confirm"), (123, "resolve")]:
            engine.decide(db, get(db, f"INV-{no}"), engine.now(db), action, "")
