from datetime import date

import pytest

from app.replies import classify

CASES = {
    "paid": [
        "No dispute on the invoice, paid today.",
        "Accounts wired the funds on Monday.",
        "The transfer is complete.",
        "This was settled last week.",
        "Our office has already remitted this.",
        "The payment was processed at noon.",
        "We transferred ₹1,200 through the bank.",
        "Full amount debited this morning.",
        "Payment successful, kindly reconcile.",
        "We haven't paid the other one. This invoice was paid.",
        "Deposited the funds at your branch.",
        "No damage here, payment has been made.",
    ],
    "promise": [
        "Sorry for the incorrect delay, will pay Friday.",
        "We haven't paid yet, but our accounts team has scheduled the transfer for Friday.",
        "I shall remit it by Thursday.",
        "We intend to settle on 2 January.",
        "We plan to transfer INR 4,000 within 3 days.",
        "I'll pay the rest tomorrow.",
        "We are going to wire it on the 31st.",
        "Paying on 2027-01-02.",
        "No dispute here. We will clear it on Tuesday.",
        "Kal payment kar denge.",
        "Will pay the day after tomorrow.",
        "We can settle on Monday.",
        "We will send the payment by month end.",
        "We expect to pay next Wednesday.",
    ],
    "dispute": [
        "We were billed twice this cycle.",
        "Part of the shipment is defective.",
        "Wrong quantity on the bill.",
        "Your invoice has incorrect charges.",
        "We dispute the tax component but can pay the base amount.",
        "This is a duplicate invoice.",
        "There was a short delivery.",
        "The billing error is still unresolved.",
        "The amount does not match what we agreed.",
        "A carton arrived damaged. We cannot pay yet.",
    ],
    "other": [
        "The cheque has not been paid.",
        "Our team is looking into it.",
        "Could we get another ten days?",
        "We will not pay this week.",
        "We cannot pay by Friday.",
        "Please forward the statement.",
        "Please contact our accountant.",
        "The transfer has not been completed.",
        "Thank you for your patience.",
        "This is an automated reply.",
        "The team will send an update on Monday.",
        "No dispute, still waiting on approval.",
    ],
    "opt_out": ["Please remove me from this list.", "Do not email again."],
}


@pytest.mark.parametrize("expected,reply", [(k, msg) for k, v in CASES.items() for msg in v])
def test_additional_language(expected, reply):
    assert classify(reply, date(2026, 12, 22), 5000)["intent"] == expected
