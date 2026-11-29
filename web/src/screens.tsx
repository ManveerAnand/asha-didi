import { useEffect, useState, type MouseEventHandler, type ReactNode } from "react";
import { api, type HisaabData, type Today } from "./api";
import { TodayTriage } from "./today";
import { AnimatedMoney, claimVisitType, Icon, money, Notice, SampleRate, shortDate, Status, visitTypeInfo } from "./ui";
import { VoiceOrb, type VoicePhase } from "./voice-orb";

let lastHomeAmount = 0;

export function Header({ anm, onHome }: { anm: boolean; onHome: MouseEventHandler<HTMLAnchorElement> }) {
  return <header className="app-header">
    <a className="brand" href="#/" onClick={onHome}>
      <img src="/icons/favicon.svg" width="38" height="38" alt="" />
      <span>ASHA Didi</span>
    </a>
    <a className="role-switch" href={anm ? "#/" : "#/anm"}>{anm ? "ASHA view" : "ANM view"}<Icon name="arrow" size={18} /></a>
  </header>;
}

export function Home({ today, earned, highlighted, offline, failed, onRetry, onSpeak, onHisaab, busy, confirmedHousehold, actions }: {
  today: Today | null; earned: number | null; highlighted: boolean;
  offline: boolean; failed: boolean; onRetry: () => void; onSpeak: () => void; onHisaab: () => void; busy: boolean;
  confirmedHousehold: number | null; actions?: ReactNode;
}) {
  const hour = new Date().getHours();
  const salutation = hour < 11 ? "Suprabhat" : hour < 17 ? "Namaste" : "Shubh sandhya";
  useEffect(() => {
    if (earned !== null) lastHomeAmount = earned;
  }, [earned]);
  return <main className="home">
    <section className="greeting">
      {today && <div className="greeting-date"><Icon name="sun" size={20} /> {shortDate(today.date)}</div>}
      <h1>{salutation}<br />Meena didi</h1>
      <p>Bakraur, Bihar</p>
      <a className="earned-chip" href="#/hisaab" onClick={(event) => {
        if (offline || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        if (!busy) onHisaab();
      }}>
        <div className="earned-icon"><Icon name="purse" size={27} /></div>
        <div className="earned-main">
          <span>Is mahine ki kamai</span>
          {earned === null ? <strong>Hisaab dekhein</strong> : <AnimatedMoney amount={earned} initialAmount={lastHomeAmount} />}
          {earned !== null && <SampleRate />}
        </div>
        <Icon name="arrow" size={23} />
      </a>
    </section>
    {actions}
    {failed && !offline && <Notice onRetry={onRetry}>Abhi jankari nahi aa rahi.</Notice>}
    <TodayTriage today={today} offline={offline} failed={failed} busy={busy} highlighted={highlighted}
      confirmedHousehold={confirmedHousehold} onSpeak={onSpeak} />
  </main>;
}

export function VoiceDock({ phase, waiting, partial, spoken, prompt, message, offline, failure, onMic, onSamples, onType }: {
  phase: VoicePhase; waiting: boolean; partial: string; spoken: string; prompt: string; message: string;
  offline: boolean; failure: { text: string; retry: () => void } | null;
  onMic: () => void; onSamples: () => void; onType: () => void;
}) {
  const [idleVisible, setIdleVisible] = useState(true);
  const listening = phase === "listening";
  const speaking = phase === "speaking";
  const processing = waiting || phase === "transcribing";
  const idle = phase === "idle" && !processing;
  const hint = message || (offline ? "Offline visit" : prompt || "Bolo didi");
  useEffect(() => {
    if (!idle) return;
    setIdleVisible(true);
    const timeout = window.setTimeout(() => setIdleVisible(false), 4000);
    return () => window.clearTimeout(timeout);
  }, [idle, hint]);
  const caption = listening ? partial || "Sun rahi hoon…" : speaking ? spoken : processing ? "Ek pal…" : hint;
  const label = offline ? "Offline visit" : listening ? "Sun rahi hoon. Rokane ke liye dabayein"
    : speaking ? "Didi bol rahi hai. Beech mein bolein" : "Bolo didi";
  const showCaption = !idle || idleVisible;
  return <div className="voice-dock">
    {idle && failure ? <button className="voice-caption voice-caption--retry" onClick={failure.retry}
      aria-label={`${failure.text} Phir koshish karein`}>
      <span>{failure.text}</span><Icon name="retry" size={20} />
    </button> : <p className={`voice-caption voice-caption--${phase}${showCaption ? "" : " voice-caption--faded"}`}
      role="status" aria-hidden={!showCaption}>
      {speaking && <Icon name="speaker" size={17} />}
      <span>{caption}</span>
    </p>}
    <div className="voice-controls">
      <button className="icon-button voice-side" onClick={onType} disabled={processing || offline} aria-label="Likhein">
        <Icon name="keyboard" size={26} />
      </button>
      <button className={`mic-button mic-button--${phase}`} onClick={onMic} disabled={processing}
        aria-pressed={listening} aria-label={label}>
        <VoiceOrb phase={phase} offline={offline} />
      </button>
      <button className="icon-button voice-side" onClick={onSamples} disabled={processing || offline} aria-label="Sample sunein">
        <Icon name="sample" size={25} />
      </button>
    </div>
  </div>;
}

export function Hisaab({ data, failed, onRetry, onSpeak, busy }: {
  data: HisaabData | null; failed: boolean; onRetry: () => void; onSpeak: () => void; busy: boolean;
}) {
  const [copyStatus, setCopyStatus] = useState("");
  if (!data) return <main className="stack secondary">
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
    <div className="section-heading">
      <h1>Mera hisaab</h1>
      <button className="icon-button" onClick={onSpeak} aria-label="Hisaab sunein" disabled={busy}><Icon name="speaker" /></button>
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
