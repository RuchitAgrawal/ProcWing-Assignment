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
  reject: "Payment claim rejected",
  record: "Payment recorded",
  start: "Follow-up started",
  close: "Invoice closed",
  reply: "Reply recorded",
  advance: "Clock advanced",
  resume: "Follow-up resumed",
  resolve: "Dispute resolved",
  seed: "Sample activity restored",
  reset: "Demo reset",
};
const includes = (query, ...fields) =>
  fields.join(" ").toLowerCase().includes(query.trim().toLowerCase());

function Unmatched({ item, invoices, act }) {
  const forwarded = item.issue === "Unverified sender";
  const [no, setInvoice] = useState(forwarded ? item.links : "");
  const [verified, setVerified] = useState(false);
  return (
    <div className="issue">
      <strong>
        {item.issue} · {item.sender}
      </strong>
      <p>{item.subject}</p>
      <p>{item.body}</p>
      <div className="actions">
        {forwarded ? (
          <label>
            <input
              type="checkbox"
              checked={verified}
              onChange={(e) => setVerified(e.target.checked)}
            />{" "}
            I verified this sender for {no} through a trusted contact
          </label>
        ) : (
          <select
            value={no}
            onChange={(e) => setInvoice(e.target.value)}
            aria-label="Invoice reference"
          >
            <option value="">Select invoice</option>
            {invoices
              .filter((r) => r.recipient === item.sender && r.cycle)
              .map((r) => (
                <option key={id(r)}>{id(r)}</option>
              ))}
          </select>
        )}
        <button
          disabled={!no || !item.body || (forwarded && !verified)}
          className="btn"
          onClick={() => act("link", { mid: item.message_id, invoice: no, verified })}
        >
          Link reply
        </button>
        <button className="btn" onClick={() => act("dismiss", { mid: item.message_id })}>
          Dismiss
        </button>
      </div>
    </div>
  );
}
function App() {
  const [data, setData] = useState(null),
    [busy, setBusy] = useState(false),
    [failure, setFailure] = useState(""),
    [toast, setToast] = useState("");
  const [page, setPage] = useState(0),
    [query, setQuery] = useState(""),
    [status, setStatus] = useState("all"),
    [order, setOrder] = useState("latest"),
    [selected, setSelected] = useState(""),
    [menu, setMenu] = useState(false),
    [focus, setFocus] = useState(""),
    [scope, setScope] = useState("");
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
        setFailure("");
      }
    } catch {
      setFailure("Workspace unavailable. Retrying…");
    }
  }
  function go(i, invoice = "") {
    setPage(i);
    setQuery("");
    setStatus("all");
    setScope(invoice);
    setMenu(false);
    setFocus("");
    setSelected("");
    window.scrollTo(0, 0);
  }
  useEffect(() => {
    const route = () =>
      go(Math.max(0, paths.indexOf(location.hash.slice(1) || location.pathname.split("/")[1])));
    route();
    window.addEventListener("hashchange", route);
    window.addEventListener("popstate", route);
    refresh();
    const h = setInterval(refresh, 3000);
    return () => {
      clearInterval(h);
      window.removeEventListener("hashchange", route);
      window.removeEventListener("popstate", route);
    };
  }, []);
  function nav(i, invoice = "") {
    if (location.pathname !== "/" + paths[i] || location.hash)
      window.history.pushState(null, "", "/" + paths[i]);
    go(i, invoice);
  }
  async function act(kind, args = {}, showError = setFailure) {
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
        showError(result.error);
        return false;
      }
      if (["reset", "seed"].includes(kind)) nav(kind === "seed" ? 0 : 1);
      if (["confirm", "reject", "close", "resume", "resolve", "skip", "retry"].includes(kind))
        setSelected("");
      clearTimeout(timer.current);
      setToast(success[kind] || "Workspace updated");
      timer.current = setTimeout(() => setToast(""), 2800);
      return true;
    } catch {
      showError("Could not save. Check your connection and try again.");
      return false;
    } finally {
      setBusy(false);
    }
  }
  if (!data) return <div className="empty">{failure || "Opening workspace…"}</div>;
  const { invoices, events, issues } = data;
  const customers = Object.fromEntries(invoices.map((r) => [id(r), r.customer]));
  const queue = invoices.filter((r) => r.actions.length);
  const count = queue.length + issues.length + data.requests.length;
  const list = page === 0 ? queue : invoices;
  const options = {
    all: page ? "All statuses" : "All reasons",
    ...Object.fromEntries(Object.entries(labels).filter(([k]) => list.some((r) => r.status === k))),
  };
  if (status !== "all") options[status] = labels[status];
  const rows = list.filter(
    (r) =>
      (status === "all" || r.status === status) &&
      includes(query, r.customer, id(r), r.contact_name, r.contact_email),
  );
  if (!page)
    rows.sort((a, b) =>
      order === "amount"
        ? b.remaining_balance - a.remaining_balance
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
      includes(query, e.invoice, customers[e.invoice], e.title, e.actor, e.reason, e.body),
  );
  const subtitle = [
    count > queue.length
      ? count + " items need your review."
      : queue.length === 0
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
                  {i === 0 && <span className="count">{count}</span>}
                </button>
              );
            })}
          </nav>
          <Clock {...props} />
          <button aria-label="Toggle navigation" className="mobile" onClick={() => setMenu(!menu)}>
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
                  value={query}
                  onChange={(e) => {
                    setQuery(e.target.value);
                    setSelected("");
                  }}
                />
                {query && (
                  <button aria-label="Clear search" onClick={() => setQuery("")}>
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
                    setStatus(k);
                    setSelected("");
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
              back={() => setFocus("")}
              history={() => nav(2, focus)}
            />
          </div>
        ) : (
          <>
            {page === 0 &&
              issues.map((it) => (
                <Unmatched key={it.message_id} item={it} invoices={invoices} act={act} />
              ))}
            {page === 0 &&
              data.requests.map((req) => (
                <section key={req.id} className="panel request">
                  <div className="spread">
                    <strong>
                      {req.kind} · {req.invoice}
                    </strong>
                    <button className="link" onClick={() => setFocus(req.invoice)}>
                      View invoice
                    </button>
                  </div>
                  <p>{req.body}</p>
                  <div className="spread">
                    <small>
                      {req.kind === "Verify contact change"
                        ? "Verify independently and update the approved mapping in settings (.env)."
                        : "The playbook continues while this request is open."}
                    </small>
                    <button className="btn" onClick={() => act("handled", { requestId: req.id })}>
                      Mark reviewed
                    </button>
                  </div>
                </section>
              ))}
            {page !== 2 && !rows.length && !(page === 0 && count && !queue.length) ? (
              <div className="empty panel">
                <CheckCircle2 />
                {status === "all" && !query ? "No invoices need review." : "No matching invoices."}
                <button className="link" onClick={() => nav(status === "all" && !query ? 1 : page)}>
                  {status === "all" && !query ? "View all invoices" : "Clear filters"}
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
                      onChange={setOrder}
                    />
                  </div>
                  <div className="items">
                    {rows.map((r) => (
                      <button
                        className={"row " + r.status}
                        aria-pressed={id(current) === id(r)}
                        key={id(r)}
                        onClick={() => {
                          setSelected(id(r));
                          if (innerWidth < 900) window.scrollTo(0, 0);
                        }}
                      >
                        <div className="spread">
                          <strong>{r.customer}</strong>
                          <span>{money(r.remaining_balance)}</span>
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
                  back={() => setSelected("")}
                  history={() => nav(2, id(current))}
                  nav={{
                    index,
                    length: rows.length,
                    move: (d) => {
                      setSelected(id(rows[index + d]));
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
                      setFocus(id(r));
                      window.scrollTo(0, 0);
                    }}
                  >
                    <strong>{r.customer}</strong>
                    <span>{id(r)}</span>
                    <span>{date(r.due_date)}</span>
                    <strong>
                      {money(r.amount_inr)}
                      {r.remaining_balance > 0 && r.remaining_balance < r.amount_inr && (
                        <small className="balance">{money(r.remaining_balance)} due</small>
                      )}
                    </strong>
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
                    <button className="link" onClick={() => setFocus(scope)}>
                      <ArrowLeft /> {scope}
                    </button>
                    <button className="btn" onClick={() => setScope("")}>
                      Show all <X />
                    </button>
                  </div>
                )}
                {filtered.length ? (
                  <Timeline full events={filtered} onInvoice={setFocus} customers={customers} />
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
