import { useEffect, useState, type MouseEventHandler, type ReactNode } from "react";
import { api, type HisaabData, type Today } from "./api";
import { ProgressRing, TodayTriage, todayProgress } from "./today";
import { claimLabel, Icon, money, Notice, RATE_VERSION, RateSource, shortDate, Status, visitTypeInfo } from "./ui";
import { VoiceOrb, type VoicePhase } from "./voice-orb";

export function Header({ anm, desktop, onHome, onTour, tourAvailable, today, earned }: {
  anm: boolean; desktop: boolean; onHome: MouseEventHandler<HTMLAnchorElement>; onTour: () => void; tourAvailable: boolean;
  today: Today | null; earned: number | null;
}) {
  const brand = <a className="brand" href="#/" onClick={onHome}>
      <img src="/icons/favicon.svg" width="38" height="38" alt="" />
      <span>ASHA Didi</span>
    </a>;
  const help = <><button className="tour-help" type="button" aria-label="ASHA Didi ka tour" disabled={!tourAvailable} onClick={onTour}>?</button><NewDemo compact={!desktop} /></>;
  if (desktop) {
    const now = new Date();
    const hour = now.getHours();
    const salutation = hour < 12 ? "Suprabhat" : hour < 17 ? "Namaste" : "Shubh sandhya";
    const date = today ? new Date(`${today.date}T00:00:00`) : now;
    return <header className="app-header desktop-header">
      <div className="desktop-header-content">
        {brand}
        <p className="desktop-greeting"><strong>{salutation}, Meena didi</strong> · {date.toLocaleDateString("en-IN", { day: "numeric", month: "short" })} · Bakraur</p>
        <div className="desktop-totals" data-tour="header-totals">
          <a className="desktop-earnings" data-tour="earnings" href="#/hisaab" aria-label={earned === null ? "Hisaab dekhein" : `Is mahine ki kamai ${money(earned)}, ${RATE_VERSION}`}>
            <Icon name="purse" size={20} /><strong>{earned === null ? "Hisaab" : money(earned)}</strong>{earned !== null && <RateSource />}
          </a>
          {today && <ProgressRing {...todayProgress(today)} />}
        </div>
        <div className="header-actions">{help}<nav className="desktop-role-switch" aria-label="View">
        <a href="#/" onClick={onHome} data-tour="asha" aria-current={anm ? undefined : "page"}>ASHA view</a>
        <span aria-hidden="true">⇄</span>
        <a href="#/anm" data-tour="anm" aria-current={anm ? "page" : undefined}>ANM view</a>
        </nav></div>
      </div>
    </header>;
  }
  return <header className="app-header">
    {brand}
    <div className="header-actions">
      {help}
      <a className="role-switch" href={anm ? "#/" : "#/anm"} data-tour={anm ? "asha" : "anm"}>{anm ? "ASHA" : "ANM"}<span className="role-view"> view</span><Icon name="arrow" size={18} /></a>
    </div>
  </header>;
}

function NewDemo({ compact }: { compact: boolean }) {
  const [state, setState] = useState<"idle" | "confirm" | "busy" | "failed">("idle");
  async function reset() {
    setState("busy");
    try {
      await api.resetWorkspace();
      location.reload();
    } catch {
      setState("failed");
    }
  }
  return <div className="new-demo">
    <button type="button" className="new-demo-button" aria-expanded={state !== "idle"} aria-label="Naya demo" title="Naya demo"
      onClick={() => setState(state === "idle" ? "confirm" : "idle")}>{compact ? <Icon name="retry" size={22} /> : "Naya demo"}</button>
    {state !== "idle" && <div className="new-demo-confirm" role="dialog" aria-label="Naya demo">
      <p>{state === "failed" ? "Abhi nahi ho paaya. Phir koshish karein?" : "Sab demo data phir se shuru karein?"}</p>
      <div>
        <button type="button" className="primary" disabled={state === "busy"} onClick={() => void reset()}>{state === "busy" ? "Ho raha hai…" : "Haan, naya shuru"}</button>
        <button type="button" disabled={state === "busy"} onClick={() => setState("idle")}>Nahi</button>
      </div>
    </div>}
  </div>;
}

export function Home({ today, updatedAt, earned, highlighted, offline, failed, onRetry, onSpeak, onHisaab, busy, confirmedHousehold, actions, voice, sidebar, featuredId }: {
  today: Today | null; earned: number | null; highlighted: boolean;
  offline: boolean; failed: boolean; onRetry: () => void; onSpeak: () => void; onHisaab: () => void; busy: boolean;
  confirmedHousehold: number | null; updatedAt: string | null; actions?: ReactNode; voice?: ReactNode; sidebar?: boolean; featuredId?: number;
}) {
  const hour = new Date().getHours();
  const salutation = hour < 12 ? "Suprabhat" : hour < 17 ? "Namaste" : "Shubh sandhya";
  const Container = sidebar ? "div" : "main";
  return <Container className="home">
    {!sidebar && <div className="home-side">
    <section className="greeting">
      <h1>{salutation}, Meena didi</h1>
      <p className="greeting-date">{today ? `${shortDate(today.date)} · ` : ""}Bakraur, Bihar</p>
      <a className="earned-chip" data-tour="earnings" href="#/hisaab" onClick={(event) => {
        if (offline || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        if (!busy) onHisaab();
      }}>
        <div className="earned-icon"><Icon name="purse" size={27} /></div>
        <div className="earned-main">
          <span>Is mahine ki kamai</span>
          <strong>{earned === null ? "Hisaab dekhein" : money(earned)}</strong>
          {earned !== null && <RateSource />}
        </div>
        <Icon name="arrow" size={23} />
      </a>
    </section>
    {actions}
    {voice}
    </div>}
    <div className="home-list">
    {failed && !offline && <div className="notice today-failure" role="status" tabIndex={-1} ref={(el) => el?.focus({ preventScroll: true })}>
      <span>Aaj ki list update nahi hui{updatedAt ? ` · aakhri update ${updatedAt}` : ""}.</span>
      <button className="button button--outline" onClick={onRetry}>List dobara laayein</button>
    </div>}
    <TodayTriage today={today} offline={offline} failed={failed} busy={busy} highlighted={highlighted}
      confirmedHousehold={confirmedHousehold} onSpeak={onSpeak} desktop={sidebar} featuredId={featuredId} />
    </div>
  </Container>;
}

export function VoiceDock({ phase, waiting, partial, spoken, prompt, message, offline, failure, onMic, onSamples, onType }: {
  phase: VoicePhase; waiting: boolean; partial: string; spoken: string; prompt: string; message: string;
  offline: boolean; failure: { text: string; retry: () => void } | null;
  onMic: () => void; onSamples: () => void; onType: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const listening = phase === "listening";
  const speaking = phase === "speaking";
  const processing = waiting || phase === "transcribing";
  const idle = phase === "idle" && !processing;
  const hint = message || (offline ? "Offline visit" : prompt || "Bolo didi");
  useEffect(() => setExpanded(false), [spoken, phase]);
  const caption = listening ? partial : speaking ? spoken : processing ? "Ek pal…" : hint;
  const label = offline ? "Offline visit" : listening ? "Sun rahi hoon. Rokane ke liye dabayein"
    : speaking ? "Didi bol rahi hai. Beech mein bolein" : "Bolo didi";
  const stateLabel = listening ? "Sun rahi hoon · rokne ke liye dabayein" : speaking ? "Didi bol rahi hai" : "";
  return <div className="voice-dock">
    {stateLabel && <p className="voice-state" role="status">{stateLabel}</p>}
    {idle && failure ? <button className="voice-caption voice-caption--retry" onClick={failure.retry}
      ref={(node) => node?.focus({ preventScroll: true })}
      aria-label={`${failure.text} Phir koshish karein`}>
      <span>{failure.text}</span><Icon name="retry" size={20} />
    </button> : <p className={`voice-caption voice-caption--${phase}${expanded ? " voice-caption--expanded" : ""}`} role="status">
      {speaking && <Icon name="speaker" size={17} />}
      <span>{caption}</span>
    </p>}
    {speaking && spoken && <button className="voice-expand" type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? "Chhota jawab" : "Poora jawab"}
    </button>}
    <div className="voice-controls">
      <button className="icon-button voice-side" onClick={onType} disabled={processing || offline} aria-label="Likhein">
        <Icon name="keyboard" size={26} />
        <span>Likhein</span>
      </button>
      <button className={`mic-button mic-button--${phase}`} data-tour="orb" onClick={onMic} disabled={processing}
        aria-pressed={listening} aria-label={label}>
        <VoiceOrb phase={phase} offline={offline} />
        <span>Boliye</span>
      </button>
      <button className="icon-button voice-side" data-tour="samples" onClick={onSamples} disabled={processing || offline} aria-label="Sample sunein">
        <Icon name="sample" size={25} />
        <span>Samples</span>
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
  const summary = `Meena Devi · ${month}\nKul kamai: ${money(data.earned)}\nManzoor: ${money(data.approved)}\nANM ke paas: ${money(data.awaiting_anm)}\nAtka hua: ${money(data.pending_followup_total)}\nRoutine (alag): ${money(data.routine_monthly)}\n${data.rate_version}`;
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
    <section className="hisaab-hero" data-tour="hisaab">
      <p>{month} · Is mahine ke claims</p>
      <h2>{money(data.earned)}</h2>
      <RateSource />
      <p>Routine ke {money(data.routine_monthly)} alag</p>
    </section>
    <div className="money-split">
      <div className="card stat stat--ok"><span>ANM ne manzoor kiya</span><strong>{money(data.approved)}</strong><RateSource /></div>
      <div className="card stat"><span>ANM ki manzoori baaki</span><strong>{money(data.awaiting_anm)}</strong><RateSource /></div>
    </div>
    {data.pending_followup.length > 0 && <section className="follow-up card">
      <div className="tile-icon"><Icon name="family" size={28} /></div>
      <h2>Paisa kahan atka hai</h2>
      <strong>{money(data.pending_followup_total)}</strong>
      <RateSource />
      <ul>{data.pending_followup.map((line) => <li key={line.id}>{line.reason_text ?? line.name}</li>)}</ul>
    </section>}
    <a className="button button--gold" href={api.claimForm(data.month)} target="_blank" rel="noreferrer">
      <Icon name="paper" /> Claim form kholein
    </a>
    <section className="card summary">
      <button className="button button--outline" onClick={() => void copy()}><Icon name="copy" /> WhatsApp ke liye copy karein</button>
      <details><summary>Summary dekhein</summary><textarea aria-label="WhatsApp summary" readOnly value={summary} rows={6} /></details>
      {copyStatus && <p role="status">{copyStatus}</p>}
    </section>
    <section className="card">
      <header className="claim-list-heading">
        <h2>Visit ka hisaab</h2>
        <RateSource />
      </header>
      <ul className="claim-list">
        {data.lines.map((line) => <li key={line.id}>
          <div><strong>{line.name}</strong><p>{claimLabel(line.code)}</p><Status status={line.status} /></div>
          <strong className="line-amount">{money(line.amount)}</strong>
        </li>)}
        {!data.lines.length && <li>Is mahine ki koi visit abhi tak nahi judi.</li>}
      </ul>
    </section>
  </main>;
}
