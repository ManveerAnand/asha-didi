import { useEffect, useState, type MouseEventHandler } from "react";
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

export function Home({ today, earned, earnedDelta, highlighted, offline, failed, onRetry, onSpeak, onHisaab, busy, confirmedHousehold }: {
  today: Today | null; earned: number | null; earnedDelta: number; highlighted: boolean;
  offline: boolean; failed: boolean; onRetry: () => void; onSpeak: () => void; onHisaab: () => void; busy: boolean;
  confirmedHousehold: number | null;
}) {
  const hour = new Date().getHours();
  const salutation = hour < 11 ? "Suprabhat" : hour < 17 ? "Namaste" : "Shubh sandhya";
  useEffect(() => {
    if (earned !== null) lastHomeAmount = earned;
  }, [earned]);
  return <main className="home">
    <section className="greeting">
      <div className="greeting-date"><Icon name="sun" size={20} /> {today ? `Aaj, ${shortDate(today.date)}` : "Aaj se shuru karein"}</div>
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
    {failed && !offline && <Notice onRetry={onRetry}>Abhi jankari nahi aa rahi.</Notice>}
    <TodayTriage today={today} offline={offline} failed={failed} busy={busy} highlighted={highlighted}
      confirmedHousehold={confirmedHousehold} onSpeak={onSpeak} />
    {earnedDelta > 0 && <div className="earn-toast" role="status">+{money(earnedDelta)} · SAMPLE rate</div>}
  </main>;
}

export function VoiceDock({ phase, waiting, partial, message, offline, mode, brain, handsFree, onHandsFree, onMic, onSamples, onType }: {
  phase: VoicePhase; waiting: boolean; partial: string; message: string;
  offline: boolean; mode: string; brain: string | null; handsFree: boolean;
  onHandsFree: () => void; onMic: () => void; onSamples: () => void; onType: () => void;
}) {
  const listening = phase === "listening";
  const speaking = phase === "speaking" && !offline;
  const processing = waiting || phase === "transcribing";
  const label = offline ? "Offline visit" : listening ? "Sun rahi hoon" : speaking ? "Didi bol rahi hai" : processing ? "Ek pal…" : "Bolo";
  return <div className="voice-dock">
    {message && <p className="voice-message" role="status">{message}</p>}
    <div className="voice-indicators">
      <span className="voice-mode">Samajh: {brain ?? "…"}</span>
      <span className="voice-mode">Awaaz: {mode}</span>
    </div>
    <button className={`mic-button mic-button--${phase}`} onClick={onMic} disabled={processing}
      aria-pressed={listening} aria-label={listening ? "Sun rahi hoon. Rokane ke liye dabayein" : speaking ? "Didi bol rahi hai. Beech mein bolein" : label}>
      <VoiceOrb phase={phase} offline={offline} />
      <span className="mic-label">
        <span>{label}</span>
        <small aria-live="polite">{listening ? partial || "Rokane ke liye dabayein" : speaking ? "Beech mein bolein" : ""}</small>
      </span>
    </button>
    <div className="dock-actions">
      <button className="text-button" onClick={onSamples} disabled={waiting || offline}>Sample bolo</button>
      <button className="hands-free" role="switch" aria-checked={handsFree} aria-label="Haath-free"
        onClick={onHandsFree} disabled={offline}>Haath-free <span>{handsFree ? "Chalu" : "Band"}</span></button>
      <button className="text-button" onClick={onType} disabled={waiting || offline}>Likhein</button>
    </div>
  </div>;
}

export function Hisaab({ data, failed, onRetry, onSpeak, onHome, busy }: {
  data: HisaabData | null; failed: boolean; onRetry: () => void; onSpeak: () => void; onHome: () => void; busy: boolean;
}) {
  const [copyStatus, setCopyStatus] = useState("");
  if (!data) return <main className="stack secondary">
    <button className="back-link" onClick={onHome}><Icon name="back" /> Aaj</button>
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
    <button className="back-link" onClick={onHome}><Icon name="back" /> Aaj</button>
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
