import { useEffect, useState, type FormEvent } from "react";
import { api, type ClaimWithVisit, type HisaabData, type Today } from "./api";
import { claimVisitType, Icon, money, Notice, SampleRate, shortDate, Status, visitTypeInfo } from "./ui";
import { Waveform } from "./visit";

export function Header({ anm }: { anm: boolean }) {
  return <header className="app-header">
    <a className="brand" href="#/">
      <img src="/icons/asha.svg" width="38" height="38" alt="" />
      <span>ASHA Didi</span>
    </a>
    <a className="role-switch" href={anm ? "#/" : "#/anm"}>{anm ? "ASHA view" : "ANM view"}<Icon name="arrow" size={18} /></a>
  </header>;
}

export function Home({ today, earned, earnedDelta, highlighted, offline, failed, onRetry, onSpeak }: {
  today: Today | null; earned: number | null; earnedDelta: number; highlighted: boolean;
  offline: boolean; failed: boolean; onRetry: () => void; onSpeak: () => void;
}) {
  const items = [...(today?.items ?? [])].sort((a, b) => Number(b.priority === "red") - Number(a.priority === "red"));
  return <main className="home">
    <section className="greeting">
      <div className="greeting-date"><Icon name="sun" size={20} /> {today ? `Aaj, ${shortDate(today.date)}` : "Aaj se shuru karein"}</div>
      <h1>Namaste<br />Meena didi</h1>
      <p>Bakraur, Bihar</p>
      <a className="earned-chip" href="#/hisaab">
        <div className="earned-icon"><Icon name="purse" size={27} /></div>
        <div className="earned-main">
          <span>Is mahine ki kamai</span>
          <strong>{earned === null ? "Hisaab dekhein" : money(earned)}</strong>
          {earned !== null && <SampleRate />}
        </div>
        <Icon name="arrow" size={23} />
      </a>
    </section>
    {failed && !offline && <Notice onRetry={onRetry}>Abhi jankari nahi aa rahi.</Notice>}
    <section className={`today-list${highlighted ? " today-list--speaking" : ""}`} aria-labelledby="today-title">
      <div className="section-heading">
        <div>
          <h2 id="today-title">Aaj ki visits</h2>
          {today && <p>{items.length === 1 ? "Ek ghar jaana hai" : items.length ? `${items.length} gharon mein jaana hai` : "Aaj koi visit baaki nahi hai."}</p>}
        </div>
        {today && <button className="icon-button" aria-label="Aaj ki visits sunein" onClick={onSpeak}><Icon name="speaker" /></button>}
      </div>
      {!today && !failed && !offline && <p role="status" className="loading-text">Aaj ki visits aa rahi hain…</p>}
      {!today && offline && <Notice>Visit jodne ke liye neeche ka button dabayein.</Notice>}
      <ul className="today-items">
        {items.map((item) => {
          const info = visitTypeInfo[item.kind];
          const red = item.priority === "red";
          return <li className={`visit-item card visit-item--${red ? "red" : item.kind.toLowerCase()}`}
            key={`${item.household_id}-${item.kind}-${item.priority}`}>
            <span className="tile-icon"><Icon name={info.icon} size={26} /></span>
            <div>
              <h3>{item.name}</h3>
              <p>{item.reason_text}</p>
            </div>
            {red && <Icon name="warning" size={23} />}
          </li>;
        })}
      </ul>
    </section>
    {earnedDelta > 0 && <div className="earn-toast" role="status">+{money(earnedDelta)} · SAMPLE rate</div>}
  </main>;
}

export function VoiceDock({ listening, waiting, partial, message, offline, mode, onMic, onSamples, onType }: {
  listening: boolean; waiting: boolean; partial: string; message: string; offline: boolean; mode: string;
  onMic: () => void; onSamples: () => void; onType: () => void;
}) {
  return <div className="voice-dock">
    {message && <p className="voice-message" role="status">{message}</p>}
    {waiting && !listening && <p className="voice-message" role="status">Ek pal…</p>}
    {listening && <p className="live-transcript" lang="hi" aria-live="polite">{partial || "Sun rahe hain…"}</p>}
    <button className={`mic-button${listening ? " mic-button--listening" : ""}`} onClick={onMic} disabled={waiting && !listening}
      aria-pressed={listening}>
      {listening ? <Waveform /> : <Icon name={offline ? "offline" : "mic"} size={30} />}
      <span>{listening ? "Sun liya" : offline ? "Offline visit" : "Bolo"}</span>
      {listening && <Icon name="stop" size={21} />}
    </button>
    <div className="dock-actions">
      <button className="text-button" onClick={onSamples} disabled={waiting || listening || offline}>Sample bolo</button>
      <span className="voice-mode">Awaaz: {mode}</span>
      <button className="text-button" onClick={onType} disabled={waiting || listening || offline}>Likhein</button>
    </div>
  </div>;
}

export function Hisaab({ data, failed, onRetry, onSpeak }: {
  data: HisaabData | null; failed: boolean; onRetry: () => void; onSpeak: () => void;
}) {
  const [copyStatus, setCopyStatus] = useState("");
  if (!data) return <main className="stack secondary">
    <a className="back-link" href="#/"><Icon name="back" /> Aaj</a>
    <h1>Mera hisaab</h1>
    {failed ? <Notice onRetry={onRetry}>Hisaab abhi nahi aa raha.</Notice> : <p role="status">Hisaab aa raha hai…</p>}
  </main>;
  const month = new Date(`${data.month}-01T00:00:00`).toLocaleDateString("en-IN", { month: "long", year: "numeric" });
  const summary = `Meena Devi · ${month}\nKul kamai: ${money(data.earned)}\nManzoor: ${money(data.approved)}\nANM ke paas: ${money(data.awaiting_anm)}\nFollow-up baaki: ${money(data.pending_followup_total)}\nSAMPLE rates`;
  async function copy() {
    try {
      await navigator.clipboard.writeText(summary);
      setCopyStatus("Copy ho gaya");
    } catch {
      setCopyStatus("Text select karke copy karein.");
    }
  }
  return <main className="stack secondary">
    <a className="back-link" href="#/"><Icon name="back" /> Aaj</a>
    <div className="section-heading">
      <h1>Mera hisaab</h1>
      <button className="icon-button" onClick={onSpeak} aria-label="Hisaab sunein"><Icon name="speaker" /></button>
    </div>
    {failed && <Notice onRetry={onRetry}>Naya hisaab abhi nahi aa raha.</Notice>}
    <section className="hisaab-hero">
      <p>{month} · Kul kamai</p>
      <h2>{money(data.earned)}</h2>
      <SampleRate />
    </section>
    <div className="money-split">
      <div className="card stat stat--ok"><span>Manzoor</span><strong>{money(data.approved)}</strong><SampleRate /></div>
      <div className="card stat"><span>ANM ke paas</span><strong>{money(data.awaiting_anm)}</strong><SampleRate /></div>
    </div>
    {data.pending_followup.length > 0 && <section className="follow-up card">
      <div className="tile-icon"><Icon name="family" size={28} /></div>
      <h2>Follow-up karke {money(data.pending_followup_total)} aur</h2>
      <SampleRate />
      <ul>{data.pending_followup.map((line) => <li key={line.id}>{line.name}</li>)}</ul>
    </section>}
    <a className="button button--gold" href={api.claimForm(data.month)} target="_blank" rel="noreferrer">
      <Icon name="paper" /> ANM ko bhejo
    </a>
    <section className="card summary">
      <h2>WhatsApp summary</h2>
      <textarea aria-label="WhatsApp summary" readOnly value={summary} rows={6} />
      <button className="button button--outline" onClick={() => void copy()}><Icon name="copy" /> Copy karein</button>
      {copyStatus && <p role="status">{copyStatus}</p>}
    </section>
    <section className="card">
      <header className="claim-list-heading">
        <h2>Visit ka hisaab</h2>
        <SampleRate />
      </header>
      <ul className="claim-list">
        {data.lines.map((line) => <li key={line.id}>
          <div><strong>{line.name}</strong><p>{visitTypeInfo[claimVisitType[line.code]].label}</p><Status status={line.status} /></div>
          <strong className="line-amount">{money(line.amount)}</strong>
        </li>)}
        {!data.lines.length && <li>Is mahine ki koi visit abhi tak nahi judi.</li>}
      </ul>
    </section>
  </main>;
}

export function Anm() {
  const [lines, setLines] = useState<ClaimWithVisit[] | null>(null);
  const [problem, setProblem] = useState("");
  const [editing, setEditing] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    setProblem("");
    setBusy(true);
    try {
      const response = await api.claims();
      setLines(response.lines);
    } catch {
      setProblem("Claims abhi nahi aa rahe.");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => { void load(); }, []);

  async function change(id: number, action: "approve" | "query") {
    setProblem("");
    setBusy(true);
    try {
      const updated = action === "approve" ? await api.approve(id) : await api.query(id, note.trim());
      setLines((current) => current?.map((line) => line.id === id ? { ...line, ...updated } : line) ?? null);
      setEditing(null);
      setNote("");
    } catch {
      setProblem("Badlav save nahi hua. Isi row mein phir koshish karein.");
    } finally {
      setBusy(false);
    }
  }

  const categories = [["Manzoor", "approved"], ["Jaanch baaki", "awaiting_anm"], ["Follow-up baaki", "pending_followup"]] as const;
  const sortedLines = [...(lines ?? [])].sort((a, b) =>
    Number(b.alerts.length > 0) - Number(a.alerts.length > 0)
    || b.created_at.localeCompare(a.created_at)
    || b.id - a.id);
  return <main className="stack anm">
    <div className="anm-heading">
      <div><p>Sushila Kumari · Bakraur</p><h1>Mahine ke claims</h1></div>
      <a className="button button--outline" href={api.claimForm()} target="_blank" rel="noreferrer">
        <Icon name="paper" /> Claim form
      </a>
    </div>
    {problem && <Notice onRetry={lines ? undefined : () => void load()}>{problem}</Notice>}
    {!lines && busy && <p role="status">Claims aa rahe hain…</p>}
    {lines && <>
      <div className="anm-stats">{categories.map(([label, status]) => <article className="card stat" key={status}>
        <span>{label}</span><strong>{money(lines.filter((line) => line.status === status).reduce((sum, line) => sum + line.amount, 0))}</strong>
        <SampleRate />
      </article>)}</div>
      <div className="card table-wrap" tabIndex={0} role="region" aria-label="Claims ki table">
        <table>
          <thead><tr><th>Date</th><th>Beneficiary</th><th>Flag</th><th>Visit</th><th>Status</th><th>Amount <SampleRate /></th><th>Action</th></tr></thead>
          <tbody>
            {!lines.length && <tr><td colSpan={7}>Is mahine koi claim nahi hai.</td></tr>}
            {sortedLines.map((line) => <tr key={line.id}>
              <td>{shortDate(line.visit.visit_date)}</td>
              <th scope="row">{line.name}</th>
              <td>{line.alerts.length ? <span className="status status--flag"><Icon name="warning" size={16} /> Danger</span> : "—"}</td>
              <td>{visitTypeInfo[line.visit.visit_type].label}</td>
              <td><Status status={line.status} />{line.note && <p className="claim-note">{line.note}</p>}</td>
              <td className="amount-cell">{money(line.amount)}</td>
              <td>{line.status === "awaiting_anm" && (
                editing === line.id ? <form className="query-form" onSubmit={(event: FormEvent) => {
                  event.preventDefault();
                  if (note.trim()) void change(line.id, "query");
                }}>
                  <input aria-label={`${line.name} ke liye sawaal`} placeholder="Sawaal likhein" value={note}
                    onChange={(event) => setNote(event.target.value)} autoFocus required />
                  <div className="row-actions">
                    <button className="button button--ink" disabled={busy || !note.trim()}>Bhejein</button>
                    <button className="button button--outline" type="button" disabled={busy} onClick={() => setEditing(null)}>Cancel</button>
                  </div>
                </form> : <div className="row-actions">
                  <button className="button button--ok" disabled={busy} onClick={() => void change(line.id, "approve")}>Approve</button>
                  <button className="button button--outline" disabled={busy} onClick={() => {
                    setEditing(line.id);
                    setNote(line.note ?? "");
                  }}>Query</button>
                </div>
              )}</td>
            </tr>)}
          </tbody>
        </table>
      </div>
    </>}
  </main>;
}
