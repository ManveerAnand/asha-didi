import { useState, type Ref } from "react";
import type { Today, TodayItem } from "./api";
import { SAMPLE_UTTERANCES } from "./samples";
import { Icon, Notice, shortDate, visitTypeInfo } from "./ui";
import { VoiceOrb, type VoicePhase } from "./voice-orb";

const examples = [[0, "Pregnancy check"], [2, "Newborn check"], [4, "Vaccination"], [6, "Same-name households"], [7, "Monthly earnings"]] as const;
const labels = {
  idle: "Boliye", opening: "Mic khul raha hai…", listening: "Sun rahi hoon…",
  speaking: "Didi bol rahi hai", transcribing: "Ek pal…",
};
const visitSteps = [["mic", "Boliye"], ["speaker", "Didi padhkar sunayegi"], ["check", "Haan kehte hi darj"]] as const;

export function DesktopHome({ today, offline, busy, onStart }: {
  today: Today | null; offline: boolean; busy: boolean; onStart: (item: TodayItem) => void;
}) {
  const isUrgent = (item: TodayItem) => item.urgency === "danger" || item.priority === "red";
  const featured = today?.items.find(isUrgent) ?? today?.items.find((item) => !item.done_today);
  const urgent = featured && isUrgent(featured);
  return <main className="desktop-home">
    <section className={`card desktop-focus${urgent ? " desktop-focus--urgent" : ""}`} aria-labelledby="desktop-first">
      <h1 id="desktop-first">Sabse pehle</h1>
      {featured ? <>
        <span className="tile-icon"><Icon name={urgent ? "warning" : visitTypeInfo[featured.kind].icon} size={30} /></span>
        <h2>{featured.name}</h2>
        <p className="desktop-focus-reason">{featured.why_text || featured.reason_text}</p>
        <p className="desktop-focus-date">{featured.last_visit_date ? <>
          Pichhli visit <time dateTime={featured.last_visit_date}>{shortDate(featured.last_visit_date)}</time>
        </> : "Pichhli visit ka record nahi mila"}</p>
        <button className="button button--gold" type="button" disabled={busy || offline} onClick={() => onStart(featured)}>
          <Icon name="mic" size={22} /> Is ghar ki visit bolein
        </button>
      </> : <p>{today ? "Aaj koi visit baaki nahi hai." : "Aaj ki list se pehla ghar yahan dikhega."}</p>}
    </section>
    <ol className="card desktop-visit-steps" aria-label="Visit darj karne ke teen kadam">
      {visitSteps.map(([icon, text]) => <li key={icon}><Icon name={icon} size={24} /><span>{text}</span></li>)}
    </ol>
    <p className="desktop-sample-hint">Ya daayein se koi sample chalaiye</p>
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
    <section className="desktop-mic" data-tour="orb-panel" aria-label="Mic">
      <button className={`mic-button mic-button--${orbPhase}`} data-tour="orb" type="button" onClick={onMic}
        disabled={busy || phase === "transcribing"} aria-label={label} aria-pressed={phase === "listening"}>
        <VoiceOrb phase={orbPhase} offline={!online} />
      </button>
      <p className="desktop-voice-label" role="status">{label}</p>
      {online && <p className="desktop-shortcut"><kbd>Space</kbd> dabakar boliye</p>}
      {caption && <p className="desktop-voice-caption" aria-live="polite">{caption}</p>}
      {failure && <Notice onRetry={failure.retry}>{failure.text}</Notice>}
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
  </aside>;
}
