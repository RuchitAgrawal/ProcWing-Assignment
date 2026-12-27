import smtplib

import pytest

from app import demo, mail
from app.engine import Engine
from app.store import DATA, DAY, DEMO_START, connect, get, load, samples
from app.web import create_app


@pytest.fixture
def engine(tmp_path):
    return Engine(tmp_path / "test.sqlite3")


def snapshot(engine, no="INV-101"):
    with connect(engine.path, False) as db:
        return get(db, no)


def start(engine, *numbers):
    with connect(engine.path) as db:
        for n in numbers:
            engine.start(db, f"INV-{n}", engine.now(db))
    engine.tick()


def advance(engine, days):
    with connect(engine.path) as db:
        db.execute("update clock set base=base+?", (DAY * days,))
    engine.tick()


def reply(engine, body, no="INV-101"):
    with connect(engine.path) as db:
        demo.reply(engine, db, no, body, engine.now(db))
    engine.tick()


def decide(engine, action, no="INV-101", note=""):
    with connect(engine.path) as db:
        engine.decide(db, get(db, no), engine.now(db), action, note)
    engine.tick()


def test_import_restart_and_templates(engine, tmp_path):
    start(engine, 101)
    with connect(engine.path) as db:
        load(db)
        assert tuple(
            db.execute("select count(*),count(distinct customer) from invoices").fetchone()
        ) == (43, 20)
        msg = db.execute("select * from outgoing").fetchone()
        assert msg["subject"] == "Payment reminder: INV-101"
        assert all(s in msg["body"] for s in ("Rakesh Sharma", "75090", "2026-11-30"))
        bad = tmp_path / "bad.csv"
        bad.write_text((DATA / "invoices.csv").read_text().replace("75090", "1"))
        with pytest.raises(ValueError):
            load(db, bad)
    other = Engine(engine.path)
    other.tick()
    assert snapshot(other)["step"] == 1


def test_silence_and_close(engine):
    start(engine, 101)
    advance(engine, 2)
    assert snapshot(engine)["step"] == 1
    advance(engine, 1)
    assert snapshot(engine)["step"] == 2
    advance(engine, 4)
    assert snapshot(engine)["step"] == 3
    assert snapshot(engine)["status"] == "chasing"
    advance(engine, 1)
    assert snapshot(engine)["status"] == "silent"
    with pytest.raises(ValueError):
        decide(engine, "close")
    decide(engine, "close", note="Waived")
    advance(engine, 20)
    assert snapshot(engine)["status"] == "closed"
    with connect(engine.path) as db:
        assert db.execute("select count(*) from outgoing").fetchone()[0] == 3


@pytest.mark.parametrize(
    "message,days,state,action,after",
    [
        ("Paid.", 0, "verification", "confirm", "paid"),
        ("Paid.", 0, "verification", "reject", "chasing"),
        ("Wrong amount.", 0, "dispute", "resolve", "chasing"),
        ("Wrong amount.", 0, "dispute", "close", "closed"),
        ("We will pay tomorrow.", 2, "missed", "resume", "chasing"),
        ("We will pay tomorrow.", 2, "missed", "close", "closed"),
        ("", 8, "silent", "resume", "chasing"),
        ("", 8, "silent", "close", "closed"),
    ],
)
def test_operator_actions(engine, message, days, state, action, after):
    start(engine, 101)
    if message:
        reply(engine, message)
    advance(engine, days)
    assert snapshot(engine)["status"] == state
    decide(engine, action, note="Checked bank statement")
    assert snapshot(engine)["status"] == after
    advance(engine, 3)
    assert snapshot(engine)["step"] == (2 if after == "chasing" else 3 if not message else 1)


def test_newer_reply_and_cancelled_deadline(engine):
    start(engine, 101)
    reply(engine, "We will pay tomorrow")
    reply(engine, "We will pay on 30th December")
    advance(engine, 5)
    assert snapshot(engine)["status"] == "promised"
    reply(engine, "Paid. UTR ABCDEF123")
    advance(engine, 20)
    assert snapshot(engine)["status"] == "verification"
    assert snapshot(engine)["step"] == 1


def test_acknowledgment_does_not_count_as_silence(engine):
    start(engine, 101)
    reply(engine, "Thanks")
    advance(engine, 8)
    assert snapshot(engine)["status"] == "exhausted"


def test_matching_and_replay(engine):
    start(engine, 101, 102, 109, 110, 111)
    with connect(engine.path) as db:
        mid = db.execute("select message_id from outgoing where invoice='INV-101'").fetchone()[0]
        sender = get(db, "INV-101")["contact_email"]
        for _ in range(2):
            engine.receive(db, "1", sender, "Re: Reminder", "Paid.", [mid], DEMO_START)
        assert get(db, "INV-101")["status"] == "verification"
        assert get(db, "INV-102")["status"] == "chasing"
        assert (
            db.execute("select count(*) from events where title='Payment reported'").fetchone()[0]
            == 1
        )
        engine.receive(db, "2", sender, "", "Paid INV-102", [mid], DEMO_START)
        engine.receive(db, "3", "wrong@test.org", "", "Paid.", [mid], DEMO_START)
        engine.receive(db, "4", sender, "", "Paid INV-102 and INV-110", [], DEMO_START)
        assert (
            db.execute("select count(*) from incoming where issue is not null").fetchone()[0] == 3
        )
    reply(engine, samples()[10], "INV-109")
    assert all(snapshot(engine, f"INV-{n}")["status"] == "promised" for n in [109, 110, 111])


def test_stop_suppresses_related_invoices(engine):
    start(engine, 101, 102)
    reply(engine, "Unsubscribe")
    advance(engine, 4)
    assert snapshot(engine, "INV-102")["status"] == "opt_out"
    assert snapshot(engine)["step"] == 1


def test_invalid_and_duplicate_actions(engine):
    start(engine, 101)
    reply(engine, "Paid.")
    client = create_app(engine).test_client()
    args = {"kind": "confirm", "invoice": "INV-101", "version": snapshot(engine)["version"]}
    assert client.post("/api/action", json=args).status_code == 403
    for code in (200, 400):
        assert (
            client.post("/api/action", json=args, headers={"X-Workspace": "1"}).status_code == code
        )


def test_live_rejects_placeholders(engine):
    engine.live = True
    with pytest.raises(ValueError):
        start(engine, 101)


@pytest.mark.parametrize(
    "err,expected", [(smtplib.SMTPDataError(450, b"busy"), "chasing"), (TimeoutError(), "delivery")]
)
def test_delivery_recovery(engine, monkeypatch, err, expected):
    def fail(item):
        raise err

    monkeypatch.setattr(mail, "send", fail)
    monkeypatch.setattr("time.time", lambda: DEMO_START)
    engine.live = True
    engine.mapping = {"sharma.traders@example.com": "sender@local.test"}
    start(engine, 101)
    assert snapshot(engine)["status"] == expected
    sent = []
    monkeypatch.setattr(mail, "send", sent.append)
    if expected == "delivery":
        decide(engine, "retry")
    else:
        monkeypatch.setattr("time.time", lambda: DEMO_START + 16)
        engine.tick()
    assert len(sent) == 1
    assert snapshot(engine)["step"] == 1


def test_demo_is_reversible(engine):
    demo.reset(engine, True)
    with connect(engine.path) as db:
        assert db.execute("select count(*) from events").fetchone()[0] > 100
    demo.reset(engine, False)
    assert snapshot(engine)["status"] == "ready"
    with connect(engine.path) as db:
        assert db.execute("select count(*) from events").fetchone()[0] == 0


def test_promise_keeps_open_dispute(engine):
    start(engine, 101)
    reply(engine, "Wrong amount.")
    reply(engine, "Will pay tomorrow")
    advance(engine, 2)
    assert snapshot(engine)["status"] == "dispute"


def test_interrupted_send_requires_confirmation(engine):
    with connect(engine.path) as db:
        engine.start(db, "INV-101", DEMO_START)
        engine.prepare(db, get(db, "INV-101"), DEMO_START)
    restarted = Engine(engine.path)
    restarted.tick()
    assert snapshot(restarted)["status"] == "delivery"
    decide(restarted, "skip")
    advance(restarted, 3)
    assert snapshot(restarted)["step"] == 2


def test_partial_claim_does_not_allocate_sibling_balances(engine):
    import json

    start(engine, 132, 133, 134)
    with connect(engine.path) as db:
        sender = get(db, "INV-132")["contact_email"]
        engine.receive(
            db, "mixed", sender, "INV-132, INV-133, INV-134", samples()[31], [], DEMO_START
        )
    for i in (132, 133, 134):
        row = snapshot(engine, f"INV-{i}")
        assert row["status"] == "verification"
        assert json.loads(row["facts"])["schedule"][0]["amount"] is None


def test_links_only_same_customer(engine):
    start(engine, 101, 102, 103)
    with connect(engine.path) as db:
        sender = get(db, "INV-101")["contact_email"]
        engine.receive(db, "unknown", sender, "", "Paid", [], DEMO_START)
    client = create_app(engine).test_client()
    for invoice, code in [("INV-103", 400), ("INV-102", 200), ("INV-102", 400)]:
        res = client.post(
            "/api/action",
            json={"kind": "link", "invoice": invoice, "mid": "unknown"},
            headers={"X-Workspace": "1"},
        )
        assert res.status_code == code
    assert snapshot(engine, "INV-102")["status"] == "verification"


def test_same_customer_threads_are_independent(engine):
    start(engine, 101, 102)
    reply(engine, "Paid.")
    advance(engine, 8)
    assert snapshot(engine)["step"] == 1
    assert snapshot(engine, "INV-102")["status"] == "silent"


def test_manual_start_all(engine):
    client = create_app(engine).test_client()
    for kind, days in [("start_all", 0), ("advance", 7), ("advance", 1)]:
        res = client.post(
            "/api/action", headers={"X-Workspace": "1"}, json={"kind": kind, "days": days}
        )
        assert res.status_code == 200
    with connect(engine.path) as db:
        assert db.execute("select count(*) from outgoing").fetchone()[0] == 129
        assert db.execute("select count(*) from invoices where status='silent'").fetchone()[0] == 43
