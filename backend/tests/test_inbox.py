from unittest.mock import MagicMock

from app import mail, replies, sync
from app.engine import Engine
from app.store import DEMO_START, connect, get
from app.web import create_app


def thread(tmp_path):
    engine = Engine(tmp_path / "mail.db")
    with connect(engine.path) as db:
        for no in ("INV-101", "INV-102"):
            engine.start(db, no, DEMO_START)
    engine.tick()
    with connect(engine.path, False) as db:
        ref = db.execute("select message_id from outgoing where invoice='INV-101'").fetchone()[0]
    return engine, dict(
        mid="msg",
        sender="sharma.traders@example.com",
        subject="Re: INV-101",
        body="Both invoices will be paid tomorrow.",
        refs=[ref],
        received=DEMO_START,
    )


def test_one_model_call_per_message(tmp_path, monkeypatch):
    engine, msg = thread(tmp_path)
    for key in ["MAIL_USER", "IMAP_HOST", "OPENAI_API_KEY"]:
        monkeypatch.setenv(key, "test")
    msg["body"] = "Both invoices are in dispute."

    def predict(body, day, context):
        assert set(context) == {"INV-101", "INV-102"}
        with connect(engine.path) as db:
            assert db.execute("pragma journal_mode").fetchone()[0] == "wal"
        return {"default": ("paid", None), "INV-102": ("promise", "2026-12-25")}

    model = MagicMock(side_effect=predict)
    monkeypatch.setattr(replies, "interpret_with_model", model)
    monkeypatch.setattr(mail, "fetch", lambda *args: [("1", 1, msg), ("1", 2, msg)])
    sync.poll(engine)
    assert model.call_count == 1
    with connect(engine.path) as db:
        assert get(db, "INV-101")["status"] == "verification"
        assert get(db, "INV-102")["status"] == "promised"
        assert db.execute("select last_uid from mailbox").fetchone()[0] == 2


def test_forwarded_reply_requires_approval(tmp_path):
    engine, msg = thread(tmp_path)
    msg.update(sender="finance@local.test", body="Paid")
    with connect(engine.path) as db:
        engine.receive(db, **msg)
        assert get(db, "INV-101")["status"] == "chasing"
    client = create_app(engine).test_client()
    for verified, no, code in [
        (False, "INV-101", 400),
        (True, "INV-102", 400),
        (True, "INV-101", 200),
    ]:
        response = client.post(
            "/api/action",
            headers={"X-Workspace": "1"},
            json={"kind": "link", "mid": "msg", "invoice": no, "verified": verified},
        )
        assert response.status_code == code
    with connect(engine.path) as db:
        assert get(db, "INV-101")["status"] == "verification"
        assert get(db, "INV-102")["status"] == "chasing"


def test_large_message_reads_only_text():
    imap = MagicMock()

    def section(_, uid, query):
        part = {
            "(BODY.PEEK[1.MIME])": b"Content-Type: application/pdf\r\nContent-Disposition: attachment\r\n",
            "(BODY.PEEK[2.MIME])": b"Content-Type: text/plain\r\n",
            "(BODY.PEEK[2]<0.65536>)": b"Payment done.",
        }[query]
        return "OK", [(b"", part)]

    imap.uid.side_effect = section
    reply = mail.read_message(
        imap,
        b"1",
        "key",
        DEMO_START,
        15_000_000,
        b"From: sender@local.test\r\nSubject: INV-123\r\n",
    )
    assert reply["body"] == "Payment done."
    assert reply["subject"] == "INV-123"


def test_incremental_search_and_mailbox_reset(monkeypatch):
    for key in ["MAIL_USER", "MAIL_PASSWORD", "IMAP_HOST"]:
        monkeypatch.setenv(key, "test")
    server = MagicMock()
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", server)
    imap = server.return_value.__enter__.return_value
    imap.select.return_value = ("OK", [])
    imap.uid.return_value = ("OK", [b""])
    for validity, expected in [(b"1", "UID"), (b"2", "SINCE")]:
        imap.response.return_value = ("UIDVALIDITY", [validity])
        list(mail.fetch(DEMO_START, set(), set(), {"validity": "1", "last_uid": 20}))
        assert imap.uid.call_args.args[2] == expected
        if expected == "UID":
            assert imap.uid.call_args.args[3] == "21:*"
