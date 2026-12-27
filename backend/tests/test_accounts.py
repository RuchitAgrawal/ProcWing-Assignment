import json

import pytest

from app import accounts, demo
from app.engine import Engine
from app.store import DAY, DEMO_START, connect, get, samples
from app.web import create_app


@pytest.fixture
def engine(tmp_path):
    return Engine(tmp_path / "records.db")


def open_case(engine, number, case=None):
    no = f"INV-{number}"
    with connect(engine.path) as db:
        engine.start(db, no, engine.now(db))
    engine.tick()
    if case:
        with connect(engine.path) as db:
            demo.reply(engine, db, no, samples()[case - 1], engine.now(db))
    return no


def settle(engine, no, payment, deduction=0, note=""):
    with connect(engine.path) as db:
        row = get(db, no)
        engine.decide(
            db,
            row,
            engine.now(db),
            "confirm" if row["status"] == "verification" else "record",
            note,
            payment,
            deduction,
        )
        return get(db, no)


def test_tds_needs_verification(engine):
    no = open_case(engine, 119, 19)
    client = create_app(engine).test_client()
    row = next(r for r in client.get("/api/workspace").json["invoices"] if r["invoice_no"] == no)
    assert (row["suggested"], row["suggested_deduction"]) == (40670, 830)
    assert row["amount_paid"] == 0 and row["remaining_balance"] == 41500
    with pytest.raises(ValueError):
        settle(engine, no, 40670, 830)
    assert settle(engine, no, 40670, 830, "TDS verified")["status"] == "paid"
    with connect(engine.path) as db:
        assert accounts.totals(db, get(db, no)) == (4067000, 83000, 0)


def test_unverified_deduction_keeps_balance(engine):
    no = open_case(engine, 119, 19)
    assert settle(engine, no, 40670)["status"] == "partially_paid"
    with connect(engine.path) as db:
        db.execute("update clock set base=base+?", (3 * DAY,))
    engine.tick()
    with connect(engine.path) as db:
        email = db.execute("select body from outgoing where step=1").fetchone()[0]
        assert "Rs 830," in email
    assert settle(engine, no, 830)["status"] == "paid"


def test_installment_progress_survives_restart(engine):
    no = open_case(engine, 143, 41)
    first = settle(engine, no, "49999.95")
    assert json.loads(first["facts"])["schedule"][0]["remaining"] == 0.05
    second = settle(engine, no, "0.05")
    assert second["due"] - first["due"] == 13 * DAY
    assert second["status"] == "promised"
    reopen = Engine(engine.path)
    with connect(reopen.path) as db:
        db.execute("update clock set base=?", (second["due"],))
    reopen.tick()
    with connect(reopen.path) as db:
        assert get(db, no)["status"] == "missed"
    assert settle(reopen, no, 36610)["status"] == "paid"


def test_payment_claim_keeps_existing_installments(engine):
    no = open_case(engine, 143, 41)
    with connect(engine.path) as db:
        demo.reply(engine, db, no, "Paid Rs 50,000", engine.now(db))
    row = settle(engine, no, 50000)
    current = accounts.next_part(json.loads(row["facts"]))
    assert current["date"] == "2027-01-10" and current["remaining"] == 36610


def test_mixed_claim_and_promise(engine):
    no = open_case(engine, 121, 21)
    row = settle(engine, no, 200000)
    assert row["status"] == "promised"
    assert accounts.next_part(json.loads(row["facts"]))["remaining"] == 170900
    assert settle(engine, no, 170900)["status"] == "paid"


def test_rejection_keeps_promise_timer(engine):
    no = open_case(engine, 121, 21)
    with connect(engine.path) as db:
        engine.decide(db, get(db, no), engine.now(db), "reject", "")
        row = get(db, no)
        assert row["status"] == "chasing"
        assert accounts.totals(db, row)[2] == 37090000
        due = accounts.next_part(json.loads(row["facts"]))["due"]
        db.execute("update clock set base=?", (due,))
    engine.tick()
    with connect(engine.path) as db:
        assert get(db, no)["status"] == "missed"


@pytest.mark.parametrize("amount", [-5, "1.999", "0", "3e3", "NaN", 90000])
def test_settlement_validation(engine, amount):
    no = open_case(engine, 101)
    with connect(engine.path) as db:
        demo.reply(engine, db, no, "Paid", engine.now(db))
    with pytest.raises(ValueError):
        settle(engine, no, amount)


def test_unknown_second_deadline(engine):
    no = open_case(engine, 107, 8)
    assert settle(engine, no, 20000)["status"] == "unclear"


def test_shared_claim_has_one_allocation_limit(engine):
    numbers = [open_case(engine, i) for i in (132, 133, 134)]
    with connect(engine.path) as db:
        row = get(db, numbers[0])
        engine.receive(
            db,
            "release",
            row["contact_email"],
            " ".join(numbers),
            samples()[31],
            [],
            engine.now(db),
        )
    with pytest.raises(ValueError):
        settle(engine, numbers[0], None)
    assert settle(engine, numbers[1], 35950)["status"] == "paid"
    assert settle(engine, numbers[2], 131660)["status"] == "paid"
    with pytest.raises(ValueError):
        settle(engine, numbers[0], 1)


def test_related_promise(engine):
    open_case(engine, 101, 1)
    no = open_case(engine, 102, 2)
    with connect(engine.path) as db:
        row = get(db, no)
        assert row["due"] == get(db, "INV-101")["due"]
        assert json.loads(row["facts"])["related"] == "INV-101"


def test_ambiguous_promise(engine):
    no = open_case(engine, 102, 2)
    with connect(engine.path) as db:
        assert get(db, no)["status"] == "unclear"


def test_live_test_scales_only_explicitly(tmp_path):
    for accelerated in [True, False]:
        engine = Engine(
            tmp_path / str(accelerated),
            True,
            {"sharma.traders@example.com": "customer@local.test"},
            speed=60,
            accelerated=accelerated,
        )
        with connect(engine.path) as db:
            engine.start(db, "INV-101", DEMO_START)
            engine.receive(
                db, "one", "customer@local.test", "INV-101", "We will pay tomorrow.", [], DEMO_START
            )
            interval = get(db, "INV-101")["due"] - DEMO_START
            assert interval == pytest.approx((2 - 9 / 24) * (60 if accelerated else DAY))


def test_upgrade_preserves_settled_and_pending_invoices(engine):
    paid = open_case(engine, 104, 5)
    pending = open_case(engine, 143, 41)
    with connect(engine.path) as db:
        db.execute("update invoices set status='paid' where invoice_no=?", (paid,))
        row = get(db, pending)
        facts = json.loads(row["facts"])
        for installment in facts["schedule"]:
            del installment["remaining"], installment["due"]
        db.execute("update invoices set facts=? where invoice_no=?", (json.dumps(facts), pending))
    for _ in range(2):
        Engine(engine.path)
    with connect(engine.path) as db:
        assert accounts.totals(db, get(db, paid))[2] == 0
        assert db.execute("select count(*) from settlements").fetchone()[0] == 1
    assert settle(engine, pending, 50000)["status"] == "promised"


@pytest.mark.parametrize(
    "case,kind",
    [(6, "Document requested"), (15, "Verify contact change"), (29, "Contact referral")],
)
def test_requests_leave_schedule_and_recipient_unchanged(engine, case, kind):
    open_case(engine, 101, case)
    client = create_app(engine).test_client()
    data = client.get("/api/workspace").json
    item = data["requests"][0]
    assert item["kind"] == kind
    assert data["invoices"][0]["recipient"] == "sharma.traders@example.com"
    assert data["invoices"][0]["status"] == "chasing"
    assert (
        client.post(
            "/api/action",
            json={"kind": "handled", "requestId": item["id"]},
            headers={"X-Workspace": "1"},
        ).status_code
        == 200
    )
    assert not client.get("/api/workspace").json["requests"]


def test_both_invoices(engine):
    first = open_case(engine, 101)
    second = open_case(engine, 102)
    with connect(engine.path) as db:
        demo.reply(engine, db, first, "We will settle both invoices tomorrow.", DEMO_START)
        assert all(get(db, no)["status"] == "promised" for no in (first, second))
