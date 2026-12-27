# ProcWing Follow-Up Agent

Track overdue invoices, send reminders and handle replies from one accounts receivable workspace. The supplied dataset contains 43 invoices for 20 customers.

## Run the demo

With Docker Compose 2.24 or newer, run this from the project root.

```sh
docker compose up --build
```

Open [localhost:3000](http://localhost:3000). The demo starts with sample activity and a paused clock. It stores outgoing messages locally and requires no credentials.

1. In **Needs attention**, open Patel Packaging and review the payment claim. Choose **Not received**, then search for INV-104 in **Activity**.
2. In **All invoices**, open INV-105 and select **Start follow-up**. Use **Simulate reply** to enter “We will pay tomorrow.”
3. In **Demo mode**, advance three days. The missed promise now appears in the review queue.
4. To test silence, reset to a clean import, start an invoice and advance seven days, then one more. Check the three sent messages in **Activity**.
5. Restore sample activity and open INV-143 in **All invoices**. Record ₹50,000. The next commitment is ₹36,610 on 10 January. For a TDS example, open INV-119 and check the proposed deduction against the payment claim.

The demo menu also lets you run the clock, start all remaining invoices or restore the original sample activity. Resetting replaces only demo data.

## Run without Docker

Use Python 3.12 and Node.js 22.12 or later. From the project root on macOS or Linux, run the following commands. On Windows, activate the environment with `.venv\Scripts\Activate.ps1`.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
python backend/run.py
```

For frontend development, keep the backend running and run `npm --prefix frontend run dev` in another terminal. Vite proxies API requests to port 3000.

## Test with real email

Use a dedicated sender account that supports authenticated SMTP and IMAP over TLS. Copy `.env.example` to `.env` and set these values, replacing the sample addresses with inboxes you control.

```dotenv
MODE=live_test
MAIL_USER=sender@your-domain.test
MAIL_PASSWORD=your-app-password
SMTP_HOST=smtp.gmail.com
SMTP_PORT=465
IMAP_HOST=imap.gmail.com
IMAP_PORT=993
RECIPIENTS='{"sharma.traders@example.com":"recipient@your-domain.test"}'
DAY_SECONDS=60
GRACE_DAYS=1
```

Use your provider's hosts and an app password where required. Set `MAIL_LOGIN` only when the login differs from the sender address. Port 465 uses implicit TLS. Other SMTP ports use STARTTLS unless you set `SMTP_SECURITY=ssl`.

Map each CSV email to a distinct test address. The example mapping enables INV-101 and INV-102. Restart the app, open **All invoices** and start an overdue invoice. Reply from the mapped address in the original email thread. The worker checks the inbox before sending and pauses if it cannot read mail. Allow about ten seconds for polling.

Each mode has a separate SQLite database. Only overdue invoices can start.

| MODE | Delivery | Default seconds per day | Promise checks |
|---|---|---:|---|
| `demo` | Local | 60 | Follow the simulated clock |
| `live_test` | SMTP | 60 | Scale the time from receipt to the end of the promised day |
| `live` | SMTP | 86,400 | Use real dates in Asia/Kolkata |

At 60 seconds per day, reminders are due at minutes 0, 3 and 7. The default response window ends at minute 8. In `live_test`, “tomorrow” expires in 60 to 120 seconds depending on the time of receipt. Leave `DAY_SECONDS` blank for normal timing in `live`. Restart after changing settings. Existing deadlines keep their recorded times.

## How it works

Flask serves the React workspace and runs a single background worker. SQLite keeps invoice state, message IDs, scheduled deadlines and the activity log in `state/` or the Compose volume. Run one process per database. This local workspace has no authentication, so keep it on a trusted machine.

- **Scheduling.** The worker reads `data/playbook.json`. Each invoice has its own sequence. A unique send record guards each step. Uncertain delivery requires review before retrying.
- **Matching.** The agent checks sender, thread headers and invoice references. Conflicting references go to manual review. One reply can cover several invoices from the same customer.
- **Decisions.** A promise pauses follow-up through the promised date. A dispute or payment claim goes straight to review. Only an operator can confirm full settlement. Other replies leave the schedule in place. Explicit opt-outs block further email to that address.
- **Resuming.** Follow-up continues at the next unsent step after its usual delay. Resuming a completed sequence starts a new cycle. An acknowledgment without a decision stays distinct from complete silence.
- **Payments.** The ledger stores verified receipts and deductions in paise. Check both fields before confirming. A deduction needs a note. Verified amounts reduce the balance and cover installments in order. An unclear date goes to review. A shared payment needs explicit allocation.
- **Mail.** The worker remembers the last processed IMAP UID and detects mailbox resets. An unfamiliar sender on a known thread needs independent verification. Document requests, referrals and address changes appear in the queue. Review the request separately and update `RECIPIENTS` only after verifying a new destination.
- **Limits.** The app does not reconcile bank statements, verify attachments or send requested documents. Explicit opt-outs remain blocked.

Local rules handle the supplied examples. In either SMTP mode, setting `OPENAI_API_KEY` enables one classification request per matched reply. This shares reply text, linked invoice numbers, statuses, balances and commitments with OpenAI. Leave the key blank for local processing. The worker validates model output and falls back to local rules if the response is invalid or unavailable.

## Tests

With the virtual environment active, run the suite from the project root.

```sh
python -m pip install -r backend/requirements-dev.txt
cd backend
python -m pytest -q
```

The suite exercises all 41 supplied replies, 50 additional language cases, timing, thread matching, duplicate delivery, recovery and operator actions. Tests use temporary databases and do not contact external services.

For the optional browser tests, build the frontend, install `playwright` in the Python environment and run `playwright install chromium`. Run pytest again to include the review, payment and history workflows.
