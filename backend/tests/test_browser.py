import os
import threading

import pytest
from werkzeug.serving import make_server

from app import demo
from app.engine import Engine
from app.store import ROOT
from app.web import create_app

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def page(tmp_path):
    if not (ROOT / "frontend/dist/index.html").exists():
        pytest.skip("Build the frontend first")
    engine = Engine(tmp_path / "browser.db")
    demo.reset(engine, True)
    server = make_server("127.0.0.1", 0, create_app(engine))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with playwright.sync_playwright() as pw:
            chromium = pw.chromium
            path = os.getenv("CHROMIUM_PATH", chromium.executable_path)
            if not os.path.isfile(path):
                pytest.skip("Install Chromium with playwright install chromium")
            browser = chromium.launch(executable_path=path)
            tab = browser.new_page()
            errors = []
            tab.on("pageerror", lambda exc: errors.append(str(exc)))
            tab.goto(f"http://127.0.0.1:{server.server_port}")
            yield tab
            browser.close()
            assert not errors
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_review_and_history(page):
    expect = playwright.expect
    expect(page.locator(".row")).to_have_count(9)
    page.get_by_role("button", name="Confirm payment").click()
    page.locator("dialog").get_by_role("button", name="Confirm payment").click()
    expect(page.locator(".row")).to_have_count(8)
    page.get_by_role("button", name="All invoices").click()
    expect(page.locator("button.tr")).to_have_count(43)
    invoice = page.locator("button.tr").filter(has_text="INV-104")
    expect(invoice).to_contain_text("Paid")
    invoice.click()
    page.get_by_role("button", name="View activity").click()
    expect(page.locator(".event").first).to_contain_text("Payment confirmed")
    page.set_viewport_size({"width": 375, "height": 820})
    assert page.evaluate("document.body.scrollWidth <= innerWidth")


def test_financial_review(page):
    expect = playwright.expect
    page.locator(".row").filter(has_text="INV-119").click()
    page.get_by_role("button", name="Confirm payment").click()
    dialog = page.locator("dialog")
    expect(dialog.get_by_label("Received (INR)")).to_have_value("40670")
    expect(dialog.get_by_label("Verified deduction (INR)")).to_have_value("830")
    dialog.get_by_label("Deduction note").fill("Verified TDS")
    dialog.get_by_role("button", name="Confirm payment").click()
    expect(dialog).to_have_count(0)
    page.goto(page.url.rstrip("/") + "/invoices")
    expect(page.locator("button.tr").filter(has_text="INV-119")).to_contain_text("Paid")
    page.locator("button.tr").filter(has_text="INV-143").click()
    page.get_by_role("button", name="Record payment").click()
    dialog.get_by_label("Received (INR)").fill("50000")
    dialog.get_by_role("button", name="Record payment").click()
    expect(page.locator(".settlement")).to_contain_text("₹36,610")
    expect(page.locator(".fact").first).to_contain_text("Fulfilled")
    page.set_viewport_size({"width": 375, "height": 810})
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    page.goto(page.url.replace("/invoices", "/activity"))
    expect(page.locator(".event").first).to_contain_text("Partial payment verified")
