import React, { useState, useEffect, useRef } from "react";
import {
  Check,
  ChevronDown,
  TimerReset,
  Play,
  Pause,
  RefreshCcw,
  Mail,
  CheckCheck,
  MessageSquareWarning,
  CalendarClock,
  MailQuestion,
  CircleAlert,
  Clock3,
  Send,
  Lock,
  UserRound,
  ChevronRight,
  ChevronLeft,
  ArrowLeft,
  History,
  ArrowUpRight,
  X,
  LoaderCircle,
  Reply,
  FileText,
  Undo2,
  CheckCircle2,
  CalendarDays,
} from "lucide-react";

export const money = (n) =>
  n == null ? "Unallocated" : "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 2 });
const fmt = (d, opt) =>
  new Date(typeof d === "number" ? d * 1000 : d).toLocaleString("en-GB", {
    timeZone: "Asia/Kolkata",
    ...opt,
  });
export const date = (d) => fmt(d, { day: "numeric", month: "short", year: "numeric" });
export const time = (d) => fmt(d, { hour: "numeric", minute: "2-digit", hour12: true });
export const labels = {
  verification: "Payment reported",
  dispute: "Dispute",
  missed: "Promise overdue",
  silent: "No reply",
  unclear: "Unclear promise",
  exhausted: "Follow-up ended",
  delivery: "Delivery issue",
  opt_out: "Contact stopped",
  ready: "Not started",
  partially_paid: "Partially paid",
  promised: "Promised",
  chasing: "Chasing",
  paid: "Paid",
  closed: "Closed",
};
const icons = {
  verification: CheckCheck,
  dispute: MessageSquareWarning,
  missed: CalendarClock,
  silent: MailQuestion,
  unclear: CircleAlert,
  exhausted: Clock3,
  delivery: CircleAlert,
  opt_out: Lock,
  ready: FileText,
  partially_paid: CheckCheck,
  promised: CalendarDays,
  chasing: Send,
  paid: CheckCircle2,
  closed: Lock,
};
const decisions = {
  record: "Record payment",
  confirm: "Confirm payment",
  reject: "Not received",
  resolve: "Resolve & resume",
  close: "Close invoice",
  resume: "Resume follow-up",
  skip: "Mark as sent",
  retry: "Retry delivery",
  start: "Start follow-up",
};
export const id = (r) => r.invoice_no;
export function Badge({ status }) {
  const Icon = icons[status];
  return (
    <span className={"badge " + status}>
      <Icon size={15} />
      {labels[status]}
    </span>
  );
}
export function Filter({ value, onChange, options, icon: Icon, caption }) {
  return (
    <label className="filter btn">
      <Icon size={16} />
      {options[value]}
      <ChevronDown size={15} />
      <select aria-label={caption} value={value} onChange={(e) => onChange(e.target.value)}>
        {Object.entries(options).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  );
}
export function Modal({ title, children, close }) {
  const ref = useRef();
  useEffect(() => {
    const d = ref.current;
    d.showModal();
    return () => d.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <div className="modal">
        <div className="spread">
          <h2>{title}</h2>
          <button aria-label="Cancel" onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
export function Clock({ data, act, busy }) {
  const [show, setShow] = useState(false),
    [confirm, setConfirm] = useState("");
  const close = () => {
    setShow(false);
    setConfirm("");
  };
  const go = async (kind, params) => {
    if (await act(kind, params)) {
      setConfirm("");
      if (["reset", "seed", "start_all"].includes(kind)) close();
    }
  };
  return (
    <>
      <button className="mode" onClick={() => setShow(true)}>
        {(data.live || data.error) && <i className={data.error ? "red" : ""} />}
        {data.accelerated ? "Live test" : data.live ? "Live mail" : "Demo mode"}
        <ChevronDown size={14} />
      </button>
      {show && (
        <Modal title={data.live ? "Mail connection" : "Demo controls"} close={close}>
          <div className="clock">
            <Clock3 />
            {date(data.now)} · {time(data.now)} IST
          </div>
          {data.live ? (
            <p>
              {data.error ||
                (data.checked ? "Inbox checked at " + time(data.checked) : "Connecting to inbox…")}
              <br />
              One playbook day lasts {data.speed} seconds.{" "}
              {data.accelerated
                ? "Promises use the same accelerated clock."
                : "Promise deadlines follow the real calendar."}
            </p>
          ) : confirm ? (
            <>
              <p>
                {confirm === "start_all"
                  ? "Start follow-up on every remaining invoice?"
                  : "Replace the current demo and its entire history?"}{" "}
                This affects only the local demo.
              </p>
              <div className="actions">
                <button className="btn primary" disabled={busy} onClick={() => go(confirm)}>
                  Continue
                </button>
                <button className="btn" onClick={() => setConfirm("")}>
                  Cancel
                </button>
              </div>
            </>
          ) : (
            <>
              <p>
                Mail stays in this workspace. Open an invoice to simulate a reply. Each day lasts{" "}
                {data.speed} seconds while the clock runs.
              </p>
              <div className="actions">
                <button
                  className="btn primary"
                  disabled={busy}
                  onClick={() => go(data.running ? "pause" : "play")}
                >
                  {data.running ? <Pause /> : <Play />}
                  {data.running ? "Pause clock" : "Run clock"}
                </button>
                {[1, 3, 7].map((days) => (
                  <button
                    key={days}
                    className="btn"
                    disabled={busy}
                    onClick={() => go("advance", { days })}
                  >
                    +{days}d
                  </button>
                ))}
              </div>
              <small>Jumping forward pauses the clock.</small>
              <div className="menuList">
                {[
                  ["start_all", "Start all remaining invoices", Send],
                  ["reset", "Reset to a clean import", TimerReset],
                  ["seed", "Restore sample activity", RefreshCcw],
                ].map(([k, t, I]) => (
                  <button key={k} onClick={() => setConfirm(k)}>
                    <I />
                    {t}
                    <ChevronRight />
                  </button>
                ))}
              </div>
            </>
          )}
        </Modal>
      )}
    </>
  );
}
export function Timeline({ events, full = false, onInvoice, customers }) {
  return (
    <div className={"timeline " + (full ? "full" : "")}>
      {events.map((e) => {
        const I =
          e.actor === "Operator"
            ? UserRound
            : e.title.endsWith("sent")
              ? Send
              : e.body
                ? Mail
                : History;
        return (
          <div className="event" key={e.id}>
            <span className="pin">
              <I size={15} />
            </span>
            <div className="eventMain">
              <div className="spread">
                <strong>{e.title}</strong>
                <small>
                  {date(e.at)} · {time(e.at)}
                </small>
              </div>
              {full && e.invoice && (
                <button className="link" onClick={() => onInvoice(e.invoice)}>
                  {customers[e.invoice]} · {e.invoice} <ArrowUpRight size={14} />
                </button>
              )}
              <p>
                {e.actor} · {e.reason}
              </p>
              {e.old && e.status !== e.old && (
                <small>
                  {labels[e.old]} → {labels[e.status]}
                </small>
              )}
              {e.body && (
                <details>
                  <summary>View message</summary>
                  <div className="message">{e.body}</div>
                </details>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
export function Detail({ row: r, data, act, busy, nav, back, history }) {
  const [payment, setPayment] = useState("");
  const [deduction, setDeduction] = useState("0");
  const [version, setVersion] = useState(r.version);
  const [dialog, setDialog] = useState(""),
    [note, setNote] = useState(""),
    [error, setError] = useState("");
  const settlement = dialog === "record" || dialog === "confirm";
  const remaining =
    (Math.round(r.remaining_balance * 100) -
      Math.round(Number(payment) * 100) -
      Math.round(Number(deduction) * 100)) /
    100;
  const events = data.events.filter((e) => e.invoice === id(r));
  const f = r.facts,
    showNotes = dialog === "close",
    needsNote = showNotes && r.status !== "dispute";
  const late = Math.floor((data.now + 19800 - Date.parse(r.due_date) / 1000) / 86400);
  const open = (kind) => {
    setVersion(r.version);
    setPayment(String(r.suggested ?? ""));
    setDeduction(String(r.suggested_deduction ?? 0));
    setError("");
    setNote("");
    setDialog(kind);
  };
  const reply = dialog === "reply";
  const apply = async (e) => {
    e.preventDefault();
    const ok = await act(
      dialog,
      { invoice: id(r), version, note, body: note, payment, deduction: deduction || "0" },
      setError,
    );
    if (ok) setDialog("");
  };
  const first = r.actions[0];
  const lastReply = events.find((e) => e.body === r.reply);
  const additional = events.some(
    (e) => e.body && !e.title.endsWith("sent") && lastReply && e.id > lastReply.id,
  );
  return (
    <section className="panel detail" aria-label="Invoice details">
      <div className="spread head">
        <button className={"back " + (nav ? "mobile" : "")} onClick={back}>
          <ArrowLeft size={17} />
          Back
        </button>
        <span className="invoice">
          <FileText size={16} />
          {id(r)}
        </span>
        {nav && (
          <div className="pager">
            <small>
              {nav.index + 1} of {nav.length}
            </small>
            <button
              aria-label="Previous invoice"
              disabled={!nav.index}
              onClick={() => nav.move(-1)}
            >
              <ChevronLeft />
            </button>
            <button
              aria-label="Next invoice"
              disabled={nav.index === nav.length - 1}
              onClick={() => nav.move(1)}
            >
              <ChevronRight />
            </button>
          </div>
        )}
      </div>
      <div className="spread title">
        <h2>{r.customer}</h2>
        <Badge status={r.status} />
      </div>
      <div className="contact">
        <span>{r.contact_name}</span>
        <b>·</b>
        {r.recipient || r.contact_email}
      </div>
      <div className="metrics">
        {[
          ["Invoice amount", money(r.amount_inr)],
          ["Due date", date(r.due_date)],
          ["paid", "closed"].includes(r.status)
            ? ["Status", labels[r.status]]
            : [
                late >= 0 ? "Overdue by" : "Due in",
                Math.abs(late) + (Math.abs(late) === 1 ? " day" : " days"),
              ],
        ].map(([label, val]) => (
          <div key={label}>
            <small>{label}</small>
            <strong>{val}</strong>
          </div>
        ))}
      </div>
      {(r.amount_paid > 0 || r.deductions > 0) && (
        <div className="settlement">
          <div>
            <small>Received</small>
            <strong>{money(r.amount_paid)}</strong>
          </div>
          <div>
            <small>Deductions</small>
            <strong>{money(r.deductions)}</strong>
          </div>
          <div>
            <small>Outstanding</small>
            <strong>{money(r.remaining_balance)}</strong>
          </div>
        </div>
      )}
      {r.reply ? (
        <div className="quote">
          <div className="spread">
            <strong>
              <Mail size={16} />
              Customer reply
            </strong>
            {lastReply && (
              <small>
                {date(lastReply.at)} · {time(lastReply.at)}
              </small>
            )}
          </div>
          <p>{r.reply}</p>
        </div>
      ) : (
        r.status === "silent" && (
          <div className="quote">The customer did not reply to any of the {r.step} emails.</div>
        )
      )}
      {additional && (
        <button className="link" onClick={history}>
          More recent replies in activity <ArrowUpRight />
        </button>
      )}
      {f?.schedule?.map((p, i) => (
        <div className="fact" key={i}>
          Promise {i + 1} · {p.date ? date(p.date) : "Date unclear"} · {money(p.amount)}
          {p.inferred && p.amount ? " (inferred)" : ""}
          {p.remaining === 0
            ? " · Fulfilled"
            : p.remaining != null && p.remaining !== p.amount
              ? " · " + money(p.remaining) + " left"
              : ""}
          {f.related && " · Linked to " + f.related}
        </div>
      ))}
      {f?.intent === "paid" && f.amounts.length > 0 && (
        <div className="fact">
          {f.rejected ? "Unverified claim" : "Reported"} {money(f.amounts[0])}
          {f.shared ? " across multiple invoices" : ""}
        </div>
      )}
      {r.due && (
        <p className="muted">
          {r.status === "promised" ? "Check promise" : data.steps[r.step] || "Check for reply"} ·{" "}
          {date(r.due)} at {time(r.due)} IST
        </p>
      )}
      {["promised", "missed", "unclear", "partially_paid"].includes(r.status) && (
        <button className="btn record" disabled={busy} onClick={() => open("record")}>
          <CheckCircle2 />
          Record payment
        </button>
      )}
      {first && (
        <div className="decision">
          <h3>
            {{
              verification: "Was the payment received?",
              dispute: "How should we handle this dispute?",
              missed: "The promised date has passed.",
              silent: "Resume follow-up or close this invoice?",
            }[r.status] || "Review required"}
          </h3>
          {!["verification", "dispute", "missed", "silent"].includes(r.status) ||
          f?.shared ||
          (f?.schedule?.length && r.status === "verification") ? (
            <p>{r.reason}</p>
          ) : null}
          <div className="actions">
            {r.actions.map((a) => (
              <button
                key={a}
                disabled={busy}
                className={"btn " + (a === first ? "primary" : "")}
                onClick={() => open(a)}
              >
                {a === "confirm" ? (
                  <Check />
                ) : a === "reject" ? (
                  <X />
                ) : a === "close" ? (
                  <Lock />
                ) : (
                  <Undo2 />
                )}
                {decisions[a]}
              </button>
            ))}
          </div>
        </div>
      )}
      {r.status === "ready" &&
        (r.eligible ? (
          <button className="btn primary" onClick={() => open("start")}>
            <Send />
            Start follow-up
          </button>
        ) : (
          <p>Requires an overdue invoice and an approved test inbox.</p>
        ))}
      <div className="foot spread">
        <button onClick={history}>
          <History />
          View activity
        </button>
        {!data.live && r.step > 0 && !["closed", "paid", "opt_out"].includes(r.status) && (
          <button onClick={() => open("reply")}>
            <Reply />
            Simulate reply
          </button>
        )}
      </div>
      {dialog && (
        <Modal title={reply ? "Simulate reply" : decisions[dialog]} close={() => setDialog("")}>
          <form onSubmit={apply}>
            <p>
              {r.customer} · {id(r)} · {money(r.amount_inr)}
            </p>
            {settlement && (
              <>
                <p>
                  Enter only the amount verified for this invoice. Outstanding balance{" "}
                  {money(r.remaining_balance)}.
                </p>
                <div className="fields">
                  <label>
                    Received (INR)
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      max={r.remaining_balance}
                      required
                      value={payment}
                      onChange={(e) => setPayment(e.target.value)}
                    />
                  </label>
                  <label>
                    Verified deduction (INR)
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      max={r.remaining_balance}
                      value={deduction}
                      onChange={(e) => setDeduction(e.target.value)}
                    />
                  </label>
                </div>
                {Number(deduction) > 0 && (
                  <label>
                    Deduction note
                    <textarea
                      required
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      placeholder="Record the basis for this deduction"
                    />
                  </label>
                )}
                <div className="quote">
                  {remaining < 0
                    ? "Amount exceeds balance"
                    : remaining === 0
                      ? "This settles the invoice."
                      : "Remaining balance " + money(remaining)}
                </div>
              </>
            )}
            {dialog === "start" && (
              <p>
                Send the first reminder to {r.recipient}{" "}
                {data.live ? "using live email" : "in the local demo"}?
              </p>
            )}
            {["reject", "resolve", "resume"].includes(dialog) && (
              <p>
                {dialog === "reject" && f?.schedule?.length
                  ? "Follow-up will resume. The remaining promise will still be tracked."
                  : "Chasing will resume at the next step, or restart if the sequence ended."}
              </p>
            )}
            {dialog === "retry" && (
              <p>Check your sent mail first. Retrying could deliver a duplicate.</p>
            )}
            {(showNotes || reply) && (
              <label>
                {reply
                  ? "Customer message"
                  : needsNote
                    ? "Closing note"
                    : "Closing note (optional)"}
                <textarea
                  autoFocus
                  value={note}
                  rows="4"
                  maxLength={6000}
                  required={reply || needsNote}
                  onChange={(e) => setNote(e.target.value)}
                />
              </label>
            )}
            {version !== r.version && (
              <p role="alert">This invoice changed. Reopen the decision to review it.</p>
            )}
            {error && <p role="alert">{error}</p>}
            <div className="actions">
              <button
                className="btn primary"
                disabled={
                  busy ||
                  (settlement &&
                    (payment === "" || remaining < 0 || remaining >= r.remaining_balance)) ||
                  version !== r.version ||
                  ((needsNote || reply) && !note.trim())
                }
              >
                {busy ? <LoaderCircle /> : null}
                {reply ? "Submit reply" : decisions[dialog]}
              </button>
              <button className="btn" type="button" onClick={() => setDialog("")}>
                Cancel
              </button>
            </div>
          </form>
        </Modal>
      )}
    </section>
  );
}
