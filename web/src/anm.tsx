import { useEffect, useState, type ReactNode } from "react";
import { api, type ClaimWithVisit, type Household, type Line } from "./api";
import { Icon, money, Notice, RateSource, shortDate, Status, symptomLabels, visitTypeInfo } from "./ui";

const filters = [["all", "Sab"], ["danger", "Khatra"], ["pending", "Manzoori baaki"], ["approved", "Manzoor"]] as const;
type Filter = (typeof filters)[number][0] | "routine";
const empty: Record<Filter, string> = { all: "Is mahine koi claim nahi hai.", danger: "Koi khatre wali visit nahi hai.", pending: "Koi manzoori baaki nahi hai.", approved: "Abhi koi claim manzoor nahi hua.", routine: "Koi routine claim baaki nahi hai." };
const quickNotes = ["Date galat", "Visit dobara check karein", "Document chahiye"];
const totals = [["Manzoor", "approved"], ["Baaki", "awaiting_anm"], ["Shart baaki", "condition_pending"]] as const;

function ClaimCard({ line, summary, updated, children }: { line: ClaimWithVisit; summary?: string; updated: boolean; children?: ReactNode }) {
  const visit = visitTypeInfo[line.visit.visit_type];
  return <article className={`card anm-card${line.alerts.length ? " anm-card--danger" : ""}${updated ? " anm-card--updated" : ""}`}>
    <div className="anm-card-head">
      <span className="tile-icon"><Icon name={visit.icon} size={24} /></span>
      <div className="anm-card-name">
        <h3>{line.name}</h3>
        {line.alerts.length > 0 && <p className="clinical-flag"><Icon name="warning" size={17} /> Khatre ka sanket</p>}
        {summary && summary !== line.name && <p>{summary}</p>}
      </div>
    </div>
    <div className="anm-visit">
      <span>{visit.label}</span><span>{shortDate(line.visit.visit_date)}</span>
    </div>
    {line.visit.symptoms.length > 0 && <div className="tags" aria-label="Lakshan">
      {line.visit.symptoms.map((symptom) => <span key={symptom} className="tag tag--symptom">{symptomLabels[symptom]}</span>)}
    </div>}
    {line.alerts.length > 0 && <div className="clinical-referral">
      {line.visit.referral_made ? <p>Referral darj hai.</p> : line.alerts.map((alert) => <p key={alert.rule_id}>{alert.text}</p>)}
    </div>}
    <div className="anm-card-tally">
      <div className="tags">
        <Status status={line.status} />
      </div>
      <div className="anm-card-money"><strong>{money(line.amount)}</strong><RateSource /></div>
    </div>
    {line.note && <p className="claim-note"><strong>ANM ka sawaal</strong><br />{line.note}</p>}
    {updated && <p role="status">Sawaal bhej diya.</p>}
    {children}
  </article>;
}

export function Anm({ households }: { households: Household[] }) {
  const [lines, setLines] = useState<ClaimWithVisit[] | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [problem, setProblem] = useState("");
  const [message, setMessage] = useState("");
  const [errorId, setErrorId] = useState<number | null>(null);
  const [updatedId, setUpdatedId] = useState<number | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [bulkConfirm, setBulkConfirm] = useState(false);

  async function load() {
    setProblem("");
    setBusy(true);
    try {
      setLines((await api.claims()).lines);
    } catch {
      setProblem("Claims abhi nahi aa rahe.");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => { void load(); }, []);

  function update(line: Line) {
    setLines((current) => current?.map((existing) => existing.id === line.id ? { ...existing, ...line } : existing) ?? null);
  }

  async function change(id: number, action: "approve" | "query") {
    setErrorId(null);
    setBusy(true);
    try {
      update(action === "approve" ? await api.approve(id) : await api.query(id, note.trim()));
      setEditing(null);
      setNote("");
      if (action === "query") setUpdatedId(id);
    } catch {
      setErrorId(id);
    } finally {
      setBusy(false);
    }
  }

  const newestFirst = [...(lines ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id);
  const routine = newestFirst.filter((line) => line.status === "awaiting_anm" && !line.alerts.length);
  const summaries = new Map(households.map((household) => [household.id, household.summary_text]));
  const visible = newestFirst.filter((line) => {
    if (filter === "danger") return !!line.alerts.length;
    if (filter === "pending") return line.status === "awaiting_anm";
    if (filter === "approved") return line.status === "approved";
    if (filter === "routine") return line.status === "awaiting_anm" && !line.alerts.length;
    return true;
  });
  const unflagged = visible.filter((line) => !line.alerts.length);
  const groups = [
    { title: "Danger wale visits", items: visible.filter((line) => line.alerts.length), danger: true },
    { title: `Routine baaki (${routine.length})`, items: unflagged.filter((line) => line.status === "awaiting_anm"), batch: true },
    { title: "Query bheji", items: unflagged.filter((line) => line.status === "queried") },
    { title: "Shart baaki", items: unflagged.filter((line) => line.status === "condition_pending" || line.status === "ready") },
    { title: "Manzoor", items: unflagged.filter((line) => line.status === "approved"), collapsed: true },
  ];

  async function approveRoutine() {
    setBulkConfirm(false);
    setProblem("");
    setMessage("");
    setBusy(true);
    let done = 0;
    try {
      for (const line of routine) {
        update(await api.approve(line.id));
        done += 1;
      }
      setMessage(`${done} claims manzoor hui · 0 baaki.`);
    } catch {
      setMessage(`${done} claims manzoor hui · ${routine.length - done} baaki. Dobara koshish karein.`);
    } finally {
      setBusy(false);
    }
  }

  const bulkVisible = editing === null && filter !== "danger" && filter !== "approved";
  const batchControls = bulkVisible && <>
    {routine.length > 0 && (bulkConfirm ? <div className="anm-confirm card">
      <p>{routine.length} routine claims · {money(routine.reduce((sum, line) => sum + line.amount, 0))} <RateSource /></p>
      <p>{new Date(`${routine[0].created_at.slice(0, 7)}-01T00:00:00`).toLocaleDateString("en-IN", { month: "long", year: "numeric" })}</p>
      <details><summary>Chune hue naam dekhein</summary><ul>{routine.map((line) => <li key={line.id}>{line.name}</li>)}</ul></details>
      <div className="anm-actions">
        <button className="button button--ok" disabled={busy} onClick={() => void approveRoutine()}>{routine.length} claims manzoor karein</button>
        <button className="button button--outline" onClick={() => setBulkConfirm(false)}>Radd karein</button>
      </div>
    </div> : <button className="button button--ink anm-bulk" disabled={busy} onClick={() => setBulkConfirm(true)}>
      Routine claims manzoor karein ({routine.length})
    </button>)}
    {message && <p className="anm-feedback" role="status">{message}</p>}
  </>;

  return <main className="stack anm">
    <div className="anm-heading">
      <div className="anm-heading-top">
        <p>Sushila Kumari · Bakraur</p>
        <a className="button button--outline" href={api.claimForm()} target="_blank" rel="noreferrer">
          <Icon name="paper" size={20} /> Claim form
        </a>
      </div>
      <h1>Mahine ke claims</h1>
    </div>
    {!lines && (problem ? <div className="notice" role="status" tabIndex={-1} ref={(node) => node?.focus({ preventScroll: true })}>
      <span>{problem}</span><button className="button button--outline" onClick={() => void load()}>Claims dobara laayein</button>
    </div> : <p role="status">Claims aa rahe hain…</p>)}
    {lines && <>
      <div className="anm-sticky card">
        <div className="anm-totals">
          {totals.map(([label, status]) => <div key={status}>
            <span>{label}</span><strong>{money(lines.filter((line) => line.status === status).reduce((sum, line) => sum + line.amount, 0))}</strong>
          </div>)}
        </div>
        <RateSource />
      </div>
      <div className="anm-filters" role="group" aria-label="Claims chunein">
        {filters.map(([value, label]) => <button key={value} className="button button--outline" aria-pressed={filter === value}
          onClick={() => { setFilter(value); setEditing(null); setBulkConfirm(false); }}>{label}</button>)}
      </div>
      {filter !== "danger" && filter !== "approved" && routine.length > 0 && <button className="button button--outline" onClick={() => {
        setEditing(null); setBulkConfirm(false); setFilter(filter === "routine" ? "all" : "routine");
      }} aria-pressed={filter === "routine"}>Routine baaki ({routine.length})</button>}
      {!visible.length && <div className="notice" role="status"><span>{empty[filter]}</span>{filter !== "all" &&
        <button className="button button--outline" onClick={() => setFilter("all")}>Sab claims dekhein</button>}</div>}
      {!routine.length && bulkVisible && message && <p className="anm-feedback" role="status">{message}</p>}
      {groups.map(({ title, items, danger, collapsed, batch }) => {
        if (!items.length) return null;
        const cards = <div className="anm-cards">
          {items.map((line) => <ClaimCard key={line.id} line={line} updated={line.id === updatedId} summary={line.summary_text ?? summaries.get(line.household_id)}>
            {errorId === line.id && <p className="anm-feedback--problem" role="status" tabIndex={-1} ref={(node) => node?.focus({ preventScroll: true })}>Badlav save nahi hua. Phir koshish karein.</p>}
            {line.status === "awaiting_anm" && (editing === line.id ? <form className="query-form" onSubmit={(event) => {
              event.preventDefault();
              if (!busy && note.trim()) void change(line.id, "query");
            }}>
              <label htmlFor={`query-${line.id}`}>{line.name} ke liye sawaal</label>
              <textarea id={`query-${line.id}`} rows={2} value={note} onChange={(event) => setNote(event.target.value)} required autoFocus />
              <div className="quick-notes">
                {quickNotes.map((text) => <button key={text} type="button" className="button button--outline" disabled={busy}
                  onClick={() => setNote(text)}>{text}</button>)}
              </div>
              <div className="anm-actions">
                <button className="button button--ink" disabled={busy || !note.trim()}>Sawaal bhejein</button>
                <button type="button" className="button button--outline" disabled={busy} onClick={() => setEditing(null)}>Band karein</button>
              </div>
            </form> : <div className="claim-actions"><p>Claim</p><div className="anm-actions">
              <button className="button button--ok" disabled={busy} onClick={() => void change(line.id, "approve")}>
                Claim manzoor karein
              </button>
              <button className="button button--outline" disabled={busy} onClick={() => { setEditing(line.id); setNote(""); }}>Sawaal poochhein</button>
            </div></div>)}
          </ClaimCard>)}
        </div>;
        if (collapsed) return <details className="anm-approved card" key={`${title}-${filter}`} open={filter === "approved" || undefined}>
          <summary>{title} ({items.length})</summary>
          {cards}
        </details>;
        return <section className={`anm-group${danger ? " anm-group--danger" : ""}`} key={title}>
          <h2>{title}</h2>
          {batch && batchControls}
          {cards}
        </section>;
      })}
    </>}
  </main>;
}
