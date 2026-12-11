import { useState, type ReactNode, type Ref } from "react";
import type { HisaabData, Household, Today, TodayItem } from "./api";
import { displayName, displayTodayReason, getActiveLang, lookupHouseholdName, sampleAt, t } from "./i18n";
import { ProgressRing, todayProgress, urgencyOf } from "./today";
import { Icon, money, Notice, shortDate, useCountUp, visitTypeMeta } from "./ui";
import { MicFace, type VoicePhase } from "./mic";
import { ALL_EXAMPLES, ExampleStart, type ExampleMode } from "./examples";
import { Wave, type useHold } from "./stage";

export function DesktopHome({ today, featured, hisaab, households, earned, offline, busy, onStart }: {
  today: Today | null; households: Household[]; featured?: TodayItem; hisaab: HisaabData | null; earned: number | null;
  offline: boolean; busy: boolean; onStart: (item: TodayItem) => void;
}) {
  const lang = getActiveLang();
  const urgent = featured && urgencyOf(featured) === "danger";
  const progress = todayProgress(today);
  const dangerHomes = new Set(today?.items.filter((item) => urgencyOf(item) === "danger").map((item) => item.household_id)).size;
  const counted = useCountUp(earned ?? 0);

  return <main className="desktop-home">
    <section className={`slip desktop-focus${urgent ? " slip--danger desktop-focus--urgent" : ""}`} aria-labelledby="desktop-first">
      <header className="desktop-focus-heading">
        {featured && <span className="tile-icon"><Icon name={urgent ? "warning" : visitTypeMeta(featured.kind).icon} size={30} /></span>}
        <div>
          <h1 id="desktop-first">{t("desktopFirstHeading")}</h1>
          {featured && <h2>{displayName(featured, lang)}</h2>}
        </div>
      </header>
      {featured ? <>
        <p className="desktop-focus-reason">{displayTodayReason(featured, lang)}</p>
        <p className="desktop-focus-date">{featured.last_visit_date ? t("desktopLastVisit", { date: shortDate(featured.last_visit_date) }) : t("desktopNoLastVisit")}</p>
        <button className="button button--gold" data-tour="featured-visit" type="button" disabled={busy || offline} onClick={() => onStart(featured)}>
          <Icon name="mic" size={22} /> {t("householdStartVisit")}
        </button>
      </> : <p>{today ? t("desktopNoVisitRemaining") : t("desktopFirstPlaceholder")}</p>}
    </section>
    <div className="desktop-slips">
      <a className="passbook desktop-passbook" href="#/hisaab">
        <span>{t("desktopStatEarned")}</span>
        <strong className="desktop-passbook-total num">{earned === null ? t("dash") : money(counted)}</strong>
        {hisaab && hisaab.pending_followup.length > 0 && <>
          <span className="desktop-passbook-stuck">{t("desktopStatStuck")} <strong className="num">{money(hisaab.pending_followup_total)}</strong></span>
          <ul>
            {hisaab.pending_followup.slice(0, 3).map((line) => <li key={line.id}>
              <span>{lookupHouseholdName(line.household_id, line.name, households, lang)}</span><strong className="num">{money(line.amount)}</strong>
            </li>)}
          </ul>
        </>}
      </a>
      <section className="slip desktop-progress">
        {today && <ProgressRing {...progress} />}
        <h2>{t("desktopStatDone")}</h2>
        <p className="num">{today ? t("todayProgressText", { done: progress.done, total: progress.total }) : t("dash")}</p>
        {dangerHomes > 0 && <p className="desktop-progress-danger"><Icon name="warning" size={18} /> {t("desktopStatDanger")} <strong className="num">{dangerHomes}</strong></p>}
      </section>
    </div>
  </main>;
}

export function DesktopVoice({ phase, busy, online, caption, failure, inputRef, hold, onTurn, onFocus, exampleMode, onExampleMode, onExample, example, handover, practiceName, onPractice }: {
  phase: VoicePhase | "opening"; busy: boolean; online: boolean; caption: string;
  failure: { text: string; retry: () => void } | null; inputRef: Ref<HTMLInputElement>;
  hold: ReturnType<typeof useHold>; onTurn: (text: string) => void; onFocus: () => void;
  exampleMode: ExampleMode; onExampleMode: (mode: ExampleMode) => void; onExample: (queue: number[], at: number, guided: boolean) => void;
  /** An example is being "heard" (the mic is closed), and the prompt once it is over. */
  example: boolean; handover?: ReactNode;
  practiceName?: string; onPractice?: () => void;
}) {
  const [text, setText] = useState("");
  const lang = getActiveLang();
  const canTurn = online && !busy;
  const label = !online
    ? t("voiceOffline")
    : busy && phase === "idle"
      ? t("voiceThinking")
      : phase === "opening"
        ? t("voiceOpening")
        : phase === "listening"
          ? t(example ? "examplePlaying" : "voiceListening")
          : phase === "speaking"
            ? t("voiceSpeaking")
            : phase === "transcribing"
              ? t("voiceThinking")
              : t("voiceIdle");
  const orbPhase: VoicePhase = phase === "opening" ? "idle" : (busy && phase === "idle" ? "transcribing" : phase);

  return <aside className="desktop-voice" aria-label={t("desktopVoiceAria")}>
    <section className="desktop-entry" data-tour="orb-panel" aria-label={t("desktopEntryAria")}>
      <div className="desktop-mic">
        <button className={`mic-button mic-button--${orbPhase}${!online ? " mic-button--offline" : ""}`} data-tour="orb" type="button" {...hold}
          disabled={busy || phase === "transcribing"} aria-label={label} aria-pressed={phase === "listening" && !example}>
          <MicFace phase={example && phase === "listening" ? "idle" : orbPhase} offline={!online} size={52} />
        </button>
        <p className="desktop-voice-label" role="status">{label}</p>
        {online && <p className="desktop-shortcut">{t("voiceSpaceHint")}</p>}
        {example && phase === "listening" && <Wave className="example-wave" />}
        {caption && !handover && <p className="desktop-voice-caption" aria-live="polite">{caption}</p>}
        {failure && <Notice onRetry={failure.retry}>{failure.text}</Notice>}
        {handover}
      </div>
      <form className="desktop-input" onSubmit={(event) => {
        event.preventDefault();
        if (!canTurn || !text.trim()) return;
        onTurn(text.trim());
        setText("");
      }}>
        <label htmlFor="desktop-transcript">{t("voiceTypeLabel")}</label>
        <div>
          <input ref={inputRef} id="desktop-transcript" placeholder={t("voiceTypePlaceholder")} value={text} onFocus={onFocus}
            onChange={(event) => setText(event.target.value)} maxLength={3000} readOnly={!online} />
          <button className="button button--ink" type="submit" disabled={!canTurn || !text.trim()} aria-label={t("voiceSendAria")}>
            <Icon name="arrow" size={22} />
          </button>
        </div>
      </form>
    </section>
    <section className="desktop-samples" aria-labelledby="desktop-samples-title" data-tour="try-saying">
      <h2 id="desktop-samples-title">{t("voiceTrySayingTitle")}</h2>
      {!practiceName && <ExampleStart mode={exampleMode} onMode={onExampleMode} onPlay={onExample} disabled={!canTurn} />}
      <ul>
        {practiceName ? <li><button type="button" disabled={!canTurn} data-tour="tour-sample" onClick={onPractice}>
          <Icon name="sample" size={20} />
          <span><strong>{t("desktopPracticeTitle")}</strong><span>{t("desktopPracticeLine", { name: practiceName })}</span></span>
        </button></li> : ALL_EXAMPLES.map((index) => {
          const sample = sampleAt(index, lang);
          return <li key={index}><button type="button" disabled={!canTurn} onClick={() => onExample(ALL_EXAMPLES, index, false)}>
            <Icon name="sample" size={20} />
            <span><strong>{sample.title}</strong><span>{sample.display}</span></span>
          </button></li>;
        })}
      </ul>
    </section>
  </aside>;
}
