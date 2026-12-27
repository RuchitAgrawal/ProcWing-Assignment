import React, { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Menu,
  Inbox,
  Files,
  History,
  Search,
  SlidersHorizontal,
  ArrowDownWideNarrow,
  ChevronRight,
  ArrowLeft,
  X,
  Check,
  TriangleAlert,
  CheckCircle2,
} from "lucide-react";
import "@fontsource-variable/inter/index.css";
import "@fontsource/cormorant-garamond/500.css";
import { Clock, Detail, Timeline, Badge, Filter, date, id, labels, money } from "./ui";
import "./style.css";

const tabs = ["Needs attention", "All invoices", "Activity"];
const paths = ["attention", "invoices", "activity"];
const sortOptions = { latest: "Newest first", oldest: "Oldest first", amount: "Highest amount" };
const success = {
  confirm: "Payment confirmed",
  reject: "Follow-up resumed",
  start: "Follow-up started",
  close: "Invoice closed",
  reply: "Reply recorded",
  advance: "Clock advanced",
  resume: "Follow-up resumed",
  resolve: "Dispute resolved",
  seed: "Sample activity restored",
  reset: "Demo reset",
};
const includes = (q, ...fields) => fields.join(" ").toLowerCase().includes(q.trim().toLowerCase());

function Unmatched({ item, invoices, act }) {
  const [no, set] = useState("");
  return (
    <div className="issue">
      <strong>
        {item.issue} · {item.sender}
      </strong>
      <p>{item.subject}</p>
      <p>{item.body}</p>
      <div className="actions">
        <select value={no} onChange={(e) => set(e.target.value)} aria-label="Invoice reference">
          <option value="">Select invoice</option>
          {invoices
            .filter((r) => r.recipient === item.sender && r.cycle)
            .map((r) => (
              <option key={id(r)}>{id(r)}</option>
            ))}
        </select>
        <button
          disabled={!no}
          className="btn"
          onClick={() => act("link", { mid: item.message_id, invoice: no })}
        >
          Link reply
        </button>
      </div>
    </div>
  );
}
function App() {
  const [data, setData] = useState(null),
    [busy, setBusy] = useState(false),
    [failure, fail] = useState(""),
    [toast, flash] = useState("");
  const [page, tab] = useState(0),
    [q, search] = useState(""),
    [status, filter] = useState("all"),
    [order, sort] = useState("latest"),
    [selected, pick] = useState(""),
    [menu, toggle] = useState(false),
    [focus, open] = useState(""),
    [scope, limit] = useState("");
  const serial = useRef(0),
    timer = useRef();
  async function refresh() {
    const n = ++serial.current;
    try {
      const resp = await fetch("/api/workspace", { cache: "no-store" });
      if (!resp.ok) throw Error();
      const w = await resp.json();
      if (n === serial.current) {
        setData(w);
        fail("");
      }
    } catch {
      fail("Workspace unavailable. Retrying…");
    }
  }
  function go(i, invoice = "") {
    tab(i);
    search("");
    filter("all");
    limit(invoice);
    toggle(false);
    open("");
    pick("");
    window.scrollTo(0, 0);
  }
  useEffect(() => {
    const route = () => go(Math.max(0, paths.indexOf(location.hash.slice(1))));
    route();
    window.addEventListener("hashchange", route);
    refresh();
    const h = setInterval(refresh, 3000);
    return () => {
      clearInterval(h);
      window.removeEventListener("hashchange", route);
    };
  }, []);
  function nav(i, invoice = "") {
    window.history.replaceState(null, "", "#" + paths[i]);
    go(i, invoice);
  }
  async function act(kind, args = {}, warn = fail) {
    if (busy) return false;
    setBusy(true);
    try {
      const resp = await fetch("/api/action", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Workspace": "1" },
        body: JSON.stringify({ kind, ...args }),
      });
      const result = await resp.json();
      await refresh();
      if (!resp.ok) {
        warn(result.error);
        return false;
      }
      if (["reset", "seed"].includes(kind)) nav(kind === "seed" ? 0 : 1);
      if (["confirm", "reject", "close", "resume", "resolve", "skip", "retry"].includes(kind))
        pick("");
      clearTimeout(timer.current);
      flash(success[kind] || "Workspace updated");
      timer.current = setTimeout(() => flash(""), 2800);
      return true;
    } catch {
      warn("Could not save. Check your connection and try again.");
      return false;
    } finally {
      setBusy(false);
    }
  }
  if (!data) return <div className="empty">{failure || "Opening workspace…"}</div>;
  const { invoices, events, issues } = data;
  const customers = Object.fromEntries(invoices.map((r) => [id(r), r.customer]));
  const queue = invoices.filter((r) => r.actions.length);
  const list = page === 0 ? queue : invoices;
  const options = {
    all: page ? "All statuses" : "All reasons",
    ...Object.fromEntries(Object.entries(labels).filter(([k]) => list.some((r) => r.status === k))),
  };
  if (status !== "all") options[status] = labels[status];
  const rows = list.filter(
    (r) =>
      (status === "all" || r.status === status) &&
      includes(q, r.customer, id(r), r.contact_name, r.contact_email),
  );
  if (!page)
    rows.sort((a, b) =>
      order === "amount"
        ? b.amount_inr - a.amount_inr
        : order === "latest"
          ? b.changed - a.changed
          : a.changed - b.changed,
    );
  const current = rows.find((r) => id(r) === selected) || rows[0];
  const index = rows.indexOf(current);
  const detail = invoices.find((r) => id(r) === focus);
  const filtered = events.filter(
    (e) =>
      (!scope || e.invoice === scope) &&
      includes(q, e.invoice, customers[e.invoice], e.title, e.actor, e.reason, e.body),
  );
  const subtitle = [
    queue.length === 0
      ? "Your review queue is clear."
      : queue.length +
        " invoice" +
        (queue.length === 1 ? " needs" : "s need") +
        " your review before follow-up can continue.",
    invoices.length +
      " invoices across " +
      new Set(invoices.map((r) => r.customer)).size +
      " customers.",
    "Emails, replies and decisions across all invoices.",
  ][page];
  const props = { data, busy, act };
  return (
    <>
      <header>
        <div className="container bar">
          <button className="brand" onClick={() => nav(0)}>
            <img alt="" src="/wing.svg" />
            ProcWing
          </button>
          <nav className={menu ? "open" : ""}>
            {tabs.map((t, i) => {
              const Icon = [Inbox, Files, History][i];
              return (
                <button
                  key={t}
                  onClick={() => nav(i)}
                  aria-current={page === i ? "page" : undefined}
                >
                  <Icon />
                  {t}
                  {i === 0 && <span className="count">{queue.length}</span>}
                </button>
              );
            })}
          </nav>
          <Clock {...props} />
          <button aria-label="Toggle navigation" className="mobile" onClick={() => toggle(!menu)}>
            {menu ? <X /> : <Menu />}
          </button>
        </div>
      </header>
      <main className="container">
        {(failure || data.error) && (
          <div role="alert">
            <TriangleAlert />
            {failure || data.error}
          </div>
        )}
        <div className="heading">
          <div>
            <h1>{tabs[page]}</h1>
            <p>{subtitle}</p>
          </div>
          {!detail && (
            <div className="tools">
              <label className="search">
                <Search />
                <input
                  placeholder={page === 2 ? "Search activity" : "Search invoices"}
                  aria-label="Search"
                  value={q}
                  onChange={(e) => {
                    search(e.target.value);
                    pick("");
                  }}
                />
                {q && (
                  <button aria-label="Clear search" onClick={() => search("")}>
                    <X />
                  </button>
                )}
              </label>
              {page !== 2 && (
                <Filter
                  caption="Filter by status"
                  icon={SlidersHorizontal}
                  value={status}
                  options={options}
                  onChange={(k) => {
                    filter(k);
                    pick("");
                  }}
                />
              )}
            </div>
          )}
        </div>
        {detail ? (
          <div className="center">
            <Detail
              {...props}
              row={detail}
              key={focus}
              back={() => open("")}
              history={() => nav(2, focus)}
            />
          </div>
        ) : (
          <>
            {page === 0 &&
              issues.map((it) => (
                <Unmatched key={it.message_id} item={it} invoices={invoices} act={act} />
              ))}
            {page !== 2 && !rows.length ? (
              <div className="empty panel">
                <CheckCircle2 />
                {status === "all" && !q ? "No invoices need review." : "No matching invoices."}
                <button className="link" onClick={() => nav(status === "all" && !q ? 1 : page)}>
                  {status === "all" && !q ? "View all invoices" : "Clear filters"}
                </button>
              </div>
            ) : null}
            {page === 0 && rows.length > 0 && (
              <div className={"split " + (selected && id(current) === selected ? "chosen" : "")}>
                <div className="panel queue">
                  <div className="spread queueTitle">
                    <strong>Review queue</strong>
                    <Filter
                      caption="Sort queue"
                      icon={ArrowDownWideNarrow}
                      value={order}
                      options={sortOptions}
                      onChange={sort}
                    />
                  </div>
                  <div className="items">
                    {rows.map((r) => (
                      <button
                        className={"row " + r.status}
                        aria-pressed={id(current) === id(r)}
                        key={id(r)}
                        onClick={() => {
                          pick(id(r));
                          if (innerWidth < 900) window.scrollTo(0, 0);
                        }}
                      >
                        <div className="spread">
                          <strong>{r.customer}</strong>
                          <span>{money(r.amount_inr)}</span>
                        </div>
                        <div className="sub">
                          <span>{id(r)}</span>
                          <b>·</b>
                          <Badge status={r.status} />
                        </div>
                      </button>
                    ))}
                  </div>
                </div>
                <Detail
                  {...props}
                  key={id(current)}
                  row={current}
                  back={() => pick("")}
                  history={() => nav(2, id(current))}
                  nav={{
                    index,
                    length: rows.length,
                    move: (d) => {
                      pick(id(rows[index + d]));
                      document
                        .querySelectorAll(".row")
                        [index + d]?.scrollIntoView({ block: "nearest" });
                    },
                  }}
                />
              </div>
            )}
            {page === 1 && rows.length > 0 && (
              <div className="panel table">
                <div className="tr thead">
                  <span>Customer</span>
                  <span>Invoice</span>
                  <span>Due date</span>
                  <span>Amount</span>
                  <span>Status</span>
                  <span />
                </div>
                {rows.map((r) => (
                  <button
                    key={id(r)}
                    className="tr"
                    onClick={() => {
                      open(id(r));
                      window.scrollTo(0, 0);
                    }}
                  >
                    <strong>{r.customer}</strong>
                    <span>{id(r)}</span>
                    <span>{date(r.due_date)}</span>
                    <strong>{money(r.amount_inr)}</strong>
                    <Badge status={r.status} />
                    <ChevronRight />
                  </button>
                ))}
              </div>
            )}
            {page === 2 && (
              <div className="panel activity">
                {scope && (
                  <div className="spread">
                    <button className="link" onClick={() => open(scope)}>
                      <ArrowLeft /> {scope}
                    </button>
                    <button className="btn" onClick={() => limit("")}>
                      Show all <X />
                    </button>
                  </div>
                )}
                {filtered.length ? (
                  <Timeline full events={filtered} onInvoice={open} customers={customers} />
                ) : (
                  <div className="empty">No activity to show.</div>
                )}
              </div>
            )}
          </>
        )}
      </main>
      {toast && (
        <div className="toast" role="status">
          <Check />
          {toast}
        </div>
      )}
    </>
  );
}
createRoot(document.getElementById("root")).render(<App />);
