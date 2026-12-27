import json
import logging
import os
import threading
import time
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory

from . import accounts, demo
from .engine import ACTIONS, Engine
from .store import DAY, ROOT, connect, event, get, local
from .sync import poll


def configure():
    load_dotenv(ROOT / ".env")
    mode = os.getenv("MODE", "demo")
    if mode not in ("demo", "live", "live_test"):
        raise ValueError("MODE must be demo, live or live_test")
    live = mode != "demo"
    mapping = {}
    if live:
        for name in ("MAIL_USER", "MAIL_PASSWORD", "SMTP_HOST", "IMAP_HOST"):
            if not os.getenv(name):
                raise ValueError(f"Set {name} in live mode")
        mapping = json.loads(os.environ["RECIPIENTS"])
        if (
            not mapping
            or not isinstance(mapping, dict)
            or not all(isinstance(v, str) for v in mapping.values())
            or len({v.lower() for v in mapping.values()}) != len(mapping)
        ):
            raise ValueError("Map each customer to a distinct test inbox")
    folder = Path(os.getenv("STATE_DIR", ROOT / "state"))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (mode + ".sqlite3")
    first = not path.exists()
    engine = Engine(
        path,
        live,
        mapping,
        int(os.getenv("DAY_SECONDS") or (DAY if mode == "live" else 60)),
        float(os.getenv("GRACE_DAYS", "1")),
        accelerated=mode == "live_test",
    )
    if first and not live:
        demo.reset(engine, True)
    return engine


def create_app(engine, worker=False):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 16384
    lock = threading.Lock()
    wake = threading.Event()

    def run():
        while True:
            wake.clear()
            try:
                if engine.live:
                    poll(engine)
                with lock:
                    engine.tick()
                    engine.error = None
            except Exception as err:
                logging.error("Worker paused (%s)", type(err).__name__)
                engine.error = "Sync paused. Check the inbox connection and worker logs."
            wake.wait(min(10, max(1, engine.speed / 4)) if engine.live else 1)

    if worker:
        threading.Thread(target=run, daemon=True).start()

    @app.get("/api/workspace")
    def workspace():
        with connect(engine.path, False) as db:
            rows = []
            now = engine.now(db)
            blocked = {r[0] for r in db.execute("select address from blocked")}
            ledger = {
                r[0]: r[1:]
                for r in db.execute(
                    "select invoice,sum(cash),sum(deduction) from settlements group by invoice"
                )
            }
            for row in db.execute("select * from invoices order by invoice_no"):
                inv = dict(row)
                inv["actions"] = ACTIONS.get(inv["status"], [])
                inv["facts"] = json.loads(inv["facts"] or "null")
                paid, deduction = ledger.get(row["invoice_no"], (0, 0))
                balance = row["amount_inr"] * 100 - paid - deduction
                inv.update(
                    amount_paid=accounts.inr(paid),
                    deductions=accounts.inr(deduction),
                    remaining_balance=accounts.inr(balance),
                )
                if inv["status"] == "verification":
                    inv["suggested"], inv["suggested_deduction"] = accounts.suggestions(
                        row, inv["facts"], balance
                    )
                dest = engine.recipient(row)
                inv["recipient"] = dest
                inv["eligible"] = bool(
                    dest and dest not in blocked and inv["due_date"] < local(now).date().isoformat()
                )
                rows.append(inv)
            entries = [dict(r) for r in db.execute("select * from events order by at desc,id desc")]
            issues = [dict(r) for r in db.execute("select * from incoming where issue is not null")]
            requests = [dict(r) for r in db.execute("select * from requests where resolved=0")]
            running = db.execute("select running from clock").fetchone()[0]
        return jsonify(
            invoices=rows,
            events=entries,
            issues=issues,
            requests=requests,
            accelerated=engine.accelerated,
            live=engine.live,
            now=now,
            running=bool(running),
            speed=engine.speed,
            checked=engine.checked,
            error=engine.error,
            steps=[s["name"] for s in engine.steps],
        )

    @app.errorhandler(ValueError)
    def invalid(err):
        return jsonify(error=str(err)), 400

    @app.post("/api/action")
    def action():
        if request.headers.get("X-Workspace") != "1" or not request.is_json:
            return jsonify(error="Expected a workspace request"), 403
        args = request.get_json()
        if not isinstance(args, dict):
            raise ValueError("Invalid request")
        kind = args.get("kind")
        no = args.get("invoice")
        with lock:
            if kind in ("reset", "seed") and not engine.live:
                demo.reset(engine, kind == "seed")
            else:
                with connect(engine.path) as db:
                    ts = engine.now(db)
                    if kind in ("play", "pause", "advance") and not engine.live:
                        running = kind == "play"
                        if kind == "advance":
                            days = args.get("days", 1)
                            if days not in (1, 3, 7):
                                raise ValueError("Invalid clock increment")
                            ts += DAY * days
                        db.execute(
                            "update clock set base=?,updated=?,running=?",
                            (ts, time.time(), running),
                        )
                    elif kind == "start_all" and not engine.live:
                        for row in db.execute(
                            "select * from invoices where status='ready'"
                        ).fetchall():
                            engine.start(db, row["invoice_no"], ts)
                    elif kind == "handled":
                        item = db.execute(
                            "select * from requests where id=? and resolved=0",
                            (args.get("requestId"),),
                        ).fetchone()
                        if not item:
                            raise ValueError("Request already handled.")
                        db.execute("update requests set resolved=1 where id=?", (item["id"],))
                        event(
                            db,
                            item["invoice"],
                            ts,
                            "Request reviewed",
                            item["kind"],
                            "Operator",
                            item["body"],
                        )
                    elif kind in ("link", "dismiss"):
                        msg = db.execute(
                            "select * from incoming where message_id=? and issue is not null",
                            (args.get("mid"),),
                        ).fetchone()
                        if not msg:
                            raise ValueError("Reply already handled")
                        if kind == "dismiss":
                            db.execute(
                                "update incoming set issue=null where message_id=?",
                                (msg["message_id"],),
                            )
                            event(db, None, ts, "Reply dismissed", msg["issue"], "Operator")
                            return jsonify(ok=True)
                        verified = msg["issue"] == "Unverified sender"
                        if verified and (no != msg["links"] or args.get("verified") is not True):
                            raise ValueError("Verify the sender and the original thread first.")
                        engine.receive(
                            db,
                            msg["message_id"],
                            msg["sender"],
                            msg["subject"],
                            msg["body"],
                            [],
                            msg["received"],
                            no,
                            verified=verified,
                        )
                    else:
                        row = get(db, no)
                        if args.get("version") != row["version"]:
                            raise ValueError("This invoice changed. Refresh before deciding.")
                        if kind == "start":
                            engine.start(db, no, ts)
                        elif kind == "reply" and not engine.live:
                            body = str(args.get("body", "")).strip()
                            if not body or len(body) > 6000:
                                raise ValueError("Enter a reply up to 6000 characters.")
                            demo.reply(engine, db, no, body, ts)
                        else:
                            engine.decide(
                                db,
                                row,
                                ts,
                                kind,
                                str(args.get("note", "")).strip(),
                                args.get("payment"),
                                args.get("deduction", 0),
                            )
                if not engine.live:
                    engine.tick()
            wake.set()
        return jsonify(ok=True)

    @app.get("/")
    @app.get("/<path:path>")
    def ui(path="index.html"):
        if path.rstrip("/") in ("attention", "invoices", "activity"):
            path = "index.html"
        return send_from_directory(ROOT / "frontend/dist", path)

    return app
