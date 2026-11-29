import { useState, type Ref } from "react";
import type { HisaabData, Today, TodayItem } from "./api";
import { SAMPLE_UTTERANCES } from "./samples";
import { todayProgress, urgencyOf } from "./today";
import { Icon, money, Notice, shortDate, visitTypeInfo } from "./ui";
import { VoiceOrb, type VoicePhase } from "./voice-orb";

const examples = [[0, "Pregnancy check"], [2, "Newborn check"], [4, "Vaccination"], [6, "Same-name households"], [7, "Monthly earnings"]] as const;
const labels = {
  idle: "Boliye", opening: "Mic khul raha hai…", listening: "Sun rahi hoon…",
  speaking: "Didi bol rahi hai", transcribing: "Ek pal…",
};
const visitSteps = [["mic", "Boliye"], ["speaker", "Didi padhkar sunayegi"], ["check", "Haan kehte hi darj"]] as const;

export function DesktopHome({ today, featured, hisaab, earned, offline, busy, onStart }: {
  today: Today | null; featured?: TodayItem; hisaab: HisaabData | null; earned: number | null;
  offline: boolean; busy: boolean; onStart: (item: TodayItem) => void;
}) {
  const urgent = featured && urgencyOf(featured) === "danger";
  const progress = todayProgress(today);
  const dangerHomes = new Set(today?.items.filter((item) => urgencyOf(item) === "danger").map((item) => item.household_id)).size;
  return <main className="desktop-home">
    <section className={`card desktop-focus${urgent ? " desktop-focus--urgent" : ""}`} aria-labelledby="desktop-first">
      <div className="desktop-focus-body">
        <header className="desktop-focus-heading">
          {featured && <span className="tile-icon"><Icon name={urgent ? "warning" : visitTypeInfo[featured.kind].icon} size={26} /></span>}
          <div><h1 id="desktop-first">Sabse pehle</h1>{featured && <h2>{featured.name}</h2>}</div>
        </header>
        {featured ? <>
          <p className="desktop-focus-reason">{featured.why_text || featured.reason_text}</p>
          <p className="desktop-focus-date">{featured.last_visit_date ? <>
            Pichhli visit <time dateTime={featured.last_visit_date}>{shortDate(featured.last_visit_date)}</time>
          </> : "Pichhli visit ka record nahi mila"}</p>
          <button className="button button--gold" data-tour="featured-visit" type="button" disabled={busy || offline} onClick={() => onStart(featured)}>
            <Icon name="mic" size={22} /> Is ghar ki visit bolein
          </button>
        </> : <p>{today ? "Aaj koi visit baaki nahi hai." : "Aaj ki list se pehla ghar yahan dikhega."}</p>}
      </div>
      <ol className="desktop-visit-steps" aria-label="Visit darj karne ke teen kadam">
        {visitSteps.map(([icon, text]) => <li key={icon}><Icon name={icon} size={21} /><span>{text}</span></li>)}
      </ol>
    </section>
    <section className="card desktop-summary" aria-labelledby="desktop-summary-title">
      <h2 id="desktop-summary-title">Aaj ka saar</h2>
      <dl>
        <div><dt>Visits ho gayi</dt><dd>{today ? `${progress.done}/${progress.total}` : "—"}</dd></div>
        <div><dt>Khatre wale ghar</dt><dd className={dangerHomes ? "desktop-danger-count" : undefined}>{today ? dangerHomes : "—"}</dd></div>
        <div><dt>Follow-up baaki</dt><dd>{hisaab ? <>{hisaab.pending_followup.length} <small>· {money(hisaab.pending_followup_total)}</small></> : "—"}</dd></div>
        <div><dt>Is mahine ki kamai</dt><dd>{earned === null ? "—" : money(earned)}</dd></div>
      </dl>
    </section>
  </main>;
}

export function DesktopVoice({ phase, busy, online, caption, failure, inputRef, onMic, onTurn, onSample, practiceName, onPractice }: {
  phase: VoicePhase | "opening"; busy: boolean; online: boolean; caption: string;
  failure: { text: string; retry: () => void } | null; inputRef: Ref<HTMLInputElement>;
  onMic: () => void; onTurn: (text: string) => void; onSample: (text: string) => void;
  practiceName?: string; onPractice?: () => void;
}) {
  const [text, setText] = useState("");
  const canTurn = online && !busy;
  const label = !online ? "Offline visit" : busy && phase === "idle" ? labels.transcribing : labels[phase];
  const orbPhase = phase === "opening" ? "idle" : phase;
  return <aside className="desktop-voice" aria-label="Didi se baat karein">
    <section className="desktop-entry" data-tour="orb-panel" aria-label="Boliye ya likhein">
      <div className="desktop-mic">
      <button className={`mic-button mic-button--${orbPhase}`} data-tour="orb" type="button" onClick={onMic}
        disabled={busy || phase === "transcribing"} aria-label={label} aria-pressed={phase === "listening"}>
        <VoiceOrb phase={orbPhase} offline={!online} />
      </button>
      <p className="desktop-voice-label" role="status">{label}</p>
      {online && <p className="desktop-shortcut"><kbd>Space</kbd> dabakar boliye</p>}
      {caption && <p className="desktop-voice-caption" aria-live="polite">{caption}</p>}
      {failure && <Notice onRetry={failure.retry}>{failure.text}</Notice>}
      </div>
      <form className="desktop-input" onSubmit={(event) => {
        event.preventDefault();
        if (!canTurn || !text.trim()) return;
        onTurn(text.trim());
        setText("");
      }}>
        <label htmlFor="desktop-transcript">Ya yahan likhein</label>
        <div>
          <input ref={inputRef} id="desktop-transcript" placeholder="Jaise, mera hisaab" value={text}
            onChange={(event) => setText(event.target.value)} maxLength={3000} readOnly={!online} />
          <button className="button button--ink" type="submit" disabled={!canTurn || !text.trim()} aria-label="Bhejein"><Icon name="arrow" size={22} /></button>
        </div>
      </form>
    </section>
    <section className="desktop-samples" aria-labelledby="desktop-samples-title" data-tour="try-saying">
      <h2 id="desktop-samples-title">Try saying</h2>
      <ul>
        {practiceName ? <li><button type="button" disabled={!canTurn} data-tour="tour-sample" onClick={onPractice}>
          <Icon name="sample" size={20} />
          <span><strong>Mic nahi? Yeh sample chalaiye</strong><span>{practiceName} ke yahan gayi, BP check kiya</span></span>
        </button></li> : examples.map(([index, label]) => {
          const sample = SAMPLE_UTTERANCES[index];
          return <li key={sample.transcript}><button type="button" disabled={!canTurn} onClick={() => onSample(sample.transcript)}>
            <Icon name="sample" size={20} />
            <span><strong>{label}</strong><span>{sample.transcript}</span></span>
          </button></li>;
        })}
      </ul>
    </section>
  </aside>;
}
