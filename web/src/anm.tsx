import { useEffect, useState, type ReactNode } from "react";
import { api, type ClaimWithVisit, type Household, type Line } from "./api";
import { Icon, money, Notice, SampleRate, shortDate, Status, symptomLabels, visitTypeInfo } from "./ui";

const filters = [["all", "Sab"], ["danger", "Danger"], ["pending", "Baaki"], ["approved", "Manzoor"]] as const;
type Filter = (typeof filters)[number][0];
const quickNotes = ["Date galat", "Visit dobara check karein", "Document chahiye"];
const totals = [["Manzoor", "approved"], ["Baaki", "awaiting_anm"], ["Follow-up", "pending_followup"]] as const;

function ClaimCard({ line, summary, children }: { line: ClaimWithVisit; summary?: string; children?: ReactNode }) {
  const visit = visitTypeInfo[line.visit.visit_type];
  return <article className={`card anm-card${line.alerts.length ? " anm-card--danger" : ""}`}>
    <div className="anm-card-head">
      <span className="tile-icon"><Icon name={visit.icon} size={24} /></span>
      <div className="anm-card-name">
        <h3>{line.name}</h3>
        {summary && summary !== line.name && <p>{summary}</p>}
      </div>
    </div>
    <div className="anm-visit">
      <span>{visit.label}</span><span>{shortDate(line.visit.visit_date)}</span>
    </div>
    {line.visit.symptoms.length > 0 && <div className="tags" aria-label="Lakshan">
      {line.visit.symptoms.map((symptom) => <span key={symptom} className="tag tag--symptom">{symptomLabels[symptom]}</span>)}
    </div>}
    <div className="anm-card-tally">
      <div className="tags">
        {line.alerts.length > 0 && <span className="status status--flag"><Icon name="warning" size={16} /> Danger</span>}
        <Status status={line.status} />
      </div>
      <div className="anm-card-money"><strong>{money(line.amount)}</strong><SampleRate /></div>
    </div>
    {line.note && <p className="claim-note">{line.note}</p>}
    {children}
  </article>;
}

export function Anm({ households }: { households: Household[] }) {
  const [lines, setLines] = useState<ClaimWithVisit[] | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [problem, setProblem] = useState("");
  const [message, setMessage] = useState("");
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
    setProblem("");
    setMessage("");
    setBusy(true);
    try {
      update(action === "approve" ? await api.approve(id) : await api.query(id, note.trim()));
      setEditing(null);
      setNote("");
      setMessage(action === "approve" ? "Claim manzoor ho gaya." : "Sawaal bhej diya.");
    } catch {
      setProblem("Badlav save nahi hua. Phir koshish karein.");
    } finally {
      setBusy(false);
    }
  }

  const newestFirst = [...(lines ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id);
  const routine = newestFirst.filter((line) => line.status === "awaiting_anm" && !line.alerts.length);
  const summaries = new Map(households.map((household) => [household.id, household.summary_text]));
  const visible = newestFirst.filter((line) => {
    if (filter === "danger") return !!line.alerts.length;
    if (filter === "pending") return line.status === "awaiting_anm" || line.status === "pending_followup";
    if (filter === "approved") return line.status === "approved";
    return true;
  });
  const unflagged = visible.filter((line) => !line.alerts.length);
  const groups = [
    { title: "Danger wale visits", items: visible.filter((line) => line.alerts.length), danger: true },
    { title: "Aapki manzoori chahiye", items: unflagged.filter((line) => line.status === "awaiting_anm") },
    { title: "Query bheji", items: unflagged.filter((line) => line.status === "queried") },
    { title: "Follow-up baaki", items: unflagged.filter((line) => line.status === "pending_followup") },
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
      setMessage(`${done} routine visits manzoor ho gayi.`);
    } catch {
      setProblem(`${done} visits manzoor hui. Baaki ke liye phir koshish karein.`);
    } finally {
      setBusy(false);
    }
  }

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
    {!lines && (problem ? <Notice onRetry={() => void load()}>{problem}</Notice> : <p role="status">Claims aa rahe hain…</p>)}
    {lines && <>
      <div className="anm-sticky card">
        <div className="anm-totals">
          {totals.map(([label, status]) => <div key={status}>
            <span>{label}</span><strong>{money(lines.filter((line) => line.status === status).reduce((sum, line) => sum + line.amount, 0))}</strong>
          </div>)}
        </div>
        <SampleRate />
        {routine.length > 0 && (bulkConfirm ? <div className="anm-confirm">
          <p>{routine.length} routine visits manzoor karein?</p>
          <div className="anm-actions">
            <button className="button button--ok" disabled={busy} onClick={() => void approveRoutine()}>Haan, manzoor</button>
            <button className="button button--outline" onClick={() => setBulkConfirm(false)}>Radd karein</button>
          </div>
        </div> : <button className="button button--ink anm-bulk" disabled={busy} onClick={() => setBulkConfirm(true)}>
          Sab routine visits manzoor karein ({routine.length})
        </button>)}
        {problem && <p className="anm-feedback anm-feedback--problem" role="status">{problem}</p>}
        {message && <p className="anm-feedback" role="status">{message}</p>}
      </div>
      <div className="anm-filters" role="group" aria-label="Claims chunein">
        {filters.map(([value, label]) => <button key={value} className="button button--outline" aria-pressed={filter === value}
          onClick={() => { setFilter(value); setEditing(null); setBulkConfirm(false); }}>{label}</button>)}
      </div>
      {!visible.length && <Notice>Is list mein koi claim nahi hai.</Notice>}
      {groups.map(({ title, items, danger, collapsed }) => {
        if (!items.length) return null;
        const cards = <div className="anm-cards">
          {items.map((line) => <ClaimCard key={line.id} line={line} summary={line.summary_text ?? summaries.get(line.household_id)}>
            {line.status === "awaiting_anm" && (editing === line.id ? <form className="query-form" onSubmit={(event) => {
              event.preventDefault();
              if (!busy && note.trim()) void change(line.id, "query");
            }}>
              <label htmlFor={`query-${line.id}`}>{line.name} ke liye sawaal</label>
              <textarea id={`query-${line.id}`} rows={2} value={note} onChange={(event) => setNote(event.target.value)} required />
              <div className="quick-notes">
                {quickNotes.map((text) => <button key={text} type="button" className="button button--outline" disabled={busy}
                  onClick={() => setNote(text)}>{text}</button>)}
              </div>
              <div className="anm-actions">
                <button className="button button--ink" disabled={busy || !note.trim()}>Bhejein</button>
                <button type="button" className="button button--outline" disabled={busy} onClick={() => setEditing(null)}>Radd karein</button>
              </div>
            </form> : <div className="anm-actions">
              <button className="button button--ok" disabled={busy} onClick={() => void change(line.id, "approve")}>
                <Icon name="check" /> Approve
              </button>
              <button className="button button--outline" disabled={busy} onClick={() => { setEditing(line.id); setNote(""); }}>Query</button>
            </div>)}
          </ClaimCard>)}
        </div>;
        if (collapsed) return <details className="anm-approved card" key={`${title}-${filter}`} open={filter === "approved" || undefined}>
          <summary>{title} ({items.length})</summary>
          {cards}
        </details>;
        return <section className={`anm-group${danger ? " anm-group--danger" : ""}`} key={title}>
          <h2>{title}</h2>
          {cards}
        </section>;
      })}
    </>}
  </main>;
}
