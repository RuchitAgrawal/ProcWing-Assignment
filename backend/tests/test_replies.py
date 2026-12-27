from datetime import date
from email.message import EmailMessage

import pytest

from app.mail import parse
from app.replies import classify
from app.store import samples

TODAY = date(2026, 12, 22)

EXPECTED = {
    "promise": [1, 2, 8, 11, 14, 17, 26, 31, 36, 38, 41],
    "dispute": [3, 7, 13, 16, 23, 33, 37],
    "paid": [4, 5, 12, 19, 21, 24, 28, 30, 32, 39],
    "other": [6, 9, 10, 15, 18, 20, 25, 27, 29, 34, 35],
    "opt_out": [22, 40],
}


@pytest.mark.parametrize("idx,intent", [(i, k) for k, v in EXPECTED.items() for i in v])
def test_supplied_replies(idx, intent):
    assert classify(samples()[idx - 1], TODAY, 400000)["intent"] == intent


@pytest.mark.parametrize(
    "idx,amount,expected",
    [
        (1, 75090, [("2026-12-30", 75090)]),
        (8, 38470, [("2026-12-25", 20000), (None, 18470)]),
        (11, 449460, [("2027-01-05", 449460)]),
        (14, 505760, [("2026-12-23", 505760)]),
        (17, 492020, [("2026-12-31", 492020)]),
        (21, 370900, [("2026-12-31", 170900)]),
        (26, 595500, [(None, 595500)]),
        (31, 279770, [("2027-01-02", 279770)]),
        (32, 584590, [("2027-01-31", None)]),
        (36, 106300, [("2026-12-24", 106300)]),
        (41, 86610, [("2026-12-28", 50000), ("2027-01-10", 36610)]),
    ],
)
def test_schedule(idx, amount, expected):
    result = classify(samples()[idx - 1], TODAY, amount, shared=idx in (11, 32))
    assert [(p["date"], p["amount"]) for p in result["schedule"]] == expected


def test_quoted_html():
    msg = EmailMessage()
    msg["From"] = "A Person <A@domain.test>"
    msg["In-Reply-To"] = "<abc@domain.test>"
    msg.set_content("<p>Thank you</p><blockquote>Paid yesterday</blockquote>", subtype="html")
    parsed = parse(msg.as_bytes(), "123", 0)
    assert parsed["body"] == "Thank you"
    assert parsed["sender"] == "a@domain.test"
    assert parsed["refs"] == ["<abc@domain.test>"]


@pytest.mark.parametrize(
    "body",
    [
        "Not paid yet",
        "We have not paid",
        "Can you send the invoice?",
        "I will send it to our finance team.",
    ],
)
def test_negatives(body):
    assert classify(body, TODAY, 100)["intent"] == "other"


def test_model_failure_and_structured_result(monkeypatch):
    import io
    import json

    from app import replies

    monkeypatch.setenv("OPENAI_API_KEY", "test")

    def offline(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr(replies, "urlopen", offline)
    assert classify("We will pay tomorrow", TODAY, 600, model=True)["intent"] == "promise"

    def online(*args, **kwargs):
        content = json.dumps({"intent": "promise", "date": "2026-12-26"})
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

    monkeypatch.setattr(replies, "urlopen", online)
    prediction = classify("Funds earmarked for Boxing Day", TODAY, 600, model=True)
    assert prediction["schedule"] == [{"amount": 600, "date": "2026-12-26", "inferred": True}]


def test_avoid_amount_as_date():
    facts = classify("Will pay Rs 2025 by January 5", TODAY, 2300)
    assert facts["schedule"][0]["date"] == "2027-01-05"


def test_promised_transfer_reference_is_not_payment():
    assert classify("Will share UTR tomorrow.", TODAY, 500)["intent"] == "other"
