import { useEffect, useState, type MouseEventHandler, type ReactNode } from "react";
import { api, type HisaabData, type Household, type Today } from "./api";
import {
  formatMonthYear, formatShortDateCompact, formatWhatsappSummary,
  getActiveLang, lookupHouseholdName, t,
} from "./i18n";
import { ProgressRing, TodayTriage, todayProgress } from "./today";
import { claimLabel, Icon, money, Notice, RateSource, shortDate, SkeletonList, Status } from "./ui";
import { VoiceOrb, type VoicePhase } from "./voice-orb";

export function Header({ anm, desktop, onHome, onSettings, today, earned }: {
  anm: boolean; desktop: boolean; onHome: MouseEventHandler<HTMLAnchorElement>;
  onSettings: () => void; today: Today | null; earned: number | null;
}) {
  const lang = getActiveLang();
  const brand = <a className="brand" href="#/" onClick={onHome}>
    <img src="/icons/favicon.svg" width="36" height="36" alt="" />
    <span>{t("appName")}</span>
  </a>;
  const settingsBtn = <button className="header-icon-btn" type="button" aria-label={t("settingsLabel")} onClick={onSettings}>
    <Icon name="settings" size={22} />
  </button>;

  if (desktop) {
    const now = new Date();
    const hour = now.getHours();
    const salutation = hour < 12 ? t("greetMorning") : hour < 17 ? t("greetAfternoon") : t("greetEvening");
    const date = today ? new Date(`${today.date}T00:00:00`) : now;
    return <header className="app-header desktop-header">
      <div className="desktop-header-content">
        {brand}
        <p className="desktop-greeting">
          <strong>{t("greetLine", { salutation })}</strong> · {formatShortDateCompact(date, lang)} · {t("villageName")}
        </p>
        <div className="desktop-totals" data-tour="header-totals">
          <a className="desktop-earnings" data-tour="earnings" href="#/hisaab"
            aria-label={earned === null ? t("homeViewHisaab") : t("homeEarnedAria", { amount: money(earned), rate: t("rateVersion") })}>
            <Icon name="purse" size={20} />
            <strong className="num">{earned === null ? t("homeViewHisaab") : money(earned)}</strong>
          </a>
          {today && <ProgressRing {...todayProgress(today)} />}
        </div>
        <div className="header-actions">
          {settingsBtn}
          <nav className="desktop-role-switch" aria-label={t("navViewLabel")}>
            <a href="#/" onClick={onHome} data-tour="asha" aria-current={anm ? undefined : "page"}>{t("navAsha")}</a>
            <span aria-hidden="true">⇄</span>
            <a href="#/anm" data-tour="anm" aria-current={anm ? "page" : undefined}>{t("navAnm")}</a>
          </nav>
        </div>
      </div>
    </header>;
  }

  return <header className="app-header">
    {brand}
    <div className="header-actions">
      {settingsBtn}
      <a className="role-switch" href={anm ? "#/" : "#/anm"} data-tour={anm ? "asha" : "anm"}
        aria-label={anm ? t("navSwitchToAsha") : t("navSwitchToAnm")}>
        {anm ? t("navAsha") : t("navAnm")}<Icon name="arrow" size={18} />
      </a>
    </div>
  </header>;
}

export function Home({ today, updatedAt, earned, highlighted, offline, failed, onRetry, onSpeak, onHisaab, busy, confirmedHousehold, actions, voice, sidebar, featuredId }: {
  today: Today | null; earned: number | null; highlighted: boolean;
  offline: boolean; failed: boolean; onRetry: () => void; onSpeak: () => void; onHisaab: () => void; busy: boolean;
  confirmedHousehold: number | null; updatedAt: string | null; actions?: ReactNode; voice?: ReactNode; sidebar?: boolean; featuredId?: number;
}) {
  const hour = new Date().getHours();
  const salutation = hour < 12 ? t("greetMorning") : hour < 17 ? t("greetAfternoon") : t("greetEvening");
  const Container = sidebar ? "div" : "main";
  return <Container className="home">
    {!sidebar && <div className="home-side">
      <section className="greeting">
        <div className="greeting-top">
          <div>
            <h1>{t("greetLine", { salutation })}</h1>
            <p className="greeting-date">{today ? `${shortDate(today.date)} · ` : ""}{t("appSubtitle")}</p>
          </div>
        </div>
        <a className="earned-chip" data-tour="earnings" href="#/hisaab" onClick={(event) => {
          if (offline || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          if (!busy) onHisaab();
        }}>
          <div className="earned-icon"><Icon name="purse" size={24} /></div>
          <div className="earned-main">
            <span>{t("homeEarnedLabel")}</span>
            <strong className="num">{earned === null ? t("homeViewHisaab") : money(earned)}</strong>
          </div>
          <Icon name="arrow" size={22} />
        </a>
      </section>
      {actions}
      {voice}
    </div>}
    <div className="home-list">
      {failed && !offline && <div className="notice today-failure" role="status" tabIndex={-1} ref={(el) => el?.focus({ preventScroll: true })}>
        <span>{t("todayFetchFailed", { updated: updatedAt ? t("todayLastUpdated", { time: updatedAt }) : "" })}</span>
        <button type="button" className="button button--outline" onClick={onRetry}>{t("todayRetry")}</button>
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
  const hint = message || (offline ? t("voiceOfflineHint") : prompt || t("voicePromptDefault"));
  useEffect(() => setExpanded(false), [spoken, phase]);

  const caption = listening ? (partial || t("voiceListening")) : speaking ? spoken : processing ? t("voiceThinking") : hint;
  const micStateText = listening
    ? t("voiceListening")
    : processing
      ? t("voiceThinking")
      : speaking
        ? t("voiceSpeaking")
        : offline
          ? t("voiceOffline")
          : t("voiceIdle");

  const ariaLabel = listening
    ? t("voiceListeningAria")
    : speaking
      ? t("voiceSpeakingAria")
      : offline
        ? t("voiceOfflineAria")
        : t("voiceIdleAria");

  const stateBanner = listening
    ? t("voiceStopHint")
    : processing
      ? t("voiceThinking")
      : speaking
        ? t("voiceSpeaking")
        : offline
          ? t("voiceOffline")
          : "";

  const visualPhase: VoicePhase = processing ? "transcribing" : phase;

  return <div className={`voice-dock voice-dock--${offline && idle ? "offline" : visualPhase}`}>
    {stateBanner && <p className="voice-state" role="status">
      <span className="voice-state-dot" aria-hidden="true" />
      {stateBanner}
    </p>}
    {idle && failure ? <button type="button" className="voice-caption voice-caption--retry" onClick={failure.retry}
      ref={(node) => node?.focus({ preventScroll: true })}
      aria-label={t("voiceRetryAria", { text: failure.text })}>
      <span>{failure.text}</span><Icon name="retry" size={20} />
    </button> : <p className={`voice-caption voice-caption--${visualPhase}${expanded ? " voice-caption--expanded" : ""}`}
      role="status" aria-live="polite">
      {speaking && <Icon name="speaker" size={17} />}
      {listening && <Icon name="mic" size={17} />}
      <span>{caption}</span>
    </p>}
    {speaking && spoken && <button className="voice-expand" type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? t("voiceExpandLess") : t("voiceExpandMore")}
    </button>}
    <div className="voice-controls">
      <button type="button" className="icon-button voice-side" onClick={onType} disabled={processing} aria-label={t("voiceTypeAria")}>
        <Icon name="keyboard" size={24} />
        <span>{t("voiceTypeButton")}</span>
      </button>
      <button type="button" className={`mic-button mic-button--${visualPhase}${offline ? " mic-button--offline" : ""}`}
        data-tour="orb" onClick={onMic} disabled={processing}
        aria-pressed={listening} aria-label={ariaLabel}>
        <VoiceOrb phase={visualPhase} offline={offline} />
        <span className="mic-state-label">{micStateText}</span>
      </button>
      <button type="button" className="icon-button voice-side" data-tour="samples" onClick={onSamples} disabled={processing || offline} aria-label={t("voiceExamplesAria")}>
        <Icon name="sample" size={24} />
        <span>{t("voiceExamplesButton")}</span>
      </button>
    </div>
  </div>;
}

export function Hisaab({ data, households, failed, onRetry, onSpeak, busy }: {
  data: HisaabData | null; households: Household[]; failed: boolean; onRetry: () => void; onSpeak: () => void; busy: boolean;
}) {
  const [copyStatus, setCopyStatus] = useState("");
  const lang = getActiveLang();

  if (!data) return <main className="stack secondary">
    <h1>{t("hisaabTitle")}</h1>
    {failed ? <Notice onRetry={onRetry}>{t("hisaabLoadFailed")}</Notice> : <>
      <p role="status" className="loading-text">{t("hisaabLoading")}</p>
      <SkeletonList rows={3} />
    </>}
  </main>;

  const month = formatMonthYear(data.month, lang);
  const summary = formatWhatsappSummary(month, data, money, lang);

  async function copy() {
    try {
      await navigator.clipboard.writeText(summary);
      setCopyStatus(t("hisaabCopied"));
    } catch {
      setCopyStatus(t("hisaabCopyFallback"));
    }
  }

  return <main className="stack secondary">
    <div className="section-heading">
      <div>
        <h1>{t("hisaabTitle")}</h1>
        <RateSource />
      </div>
      <button type="button" className="icon-button" onClick={onSpeak} aria-label={t("hisaabSpeakAria")} disabled={busy}>
        <Icon name="speaker" />
      </button>
    </div>
    {failed && <Notice onRetry={onRetry}>{t("hisaabRefreshFailed")}</Notice>}
    <section className="hisaab-hero" data-tour="hisaab">
      <p>{t("hisaabMonthLabel", { month })}</p>
      <h2 className="num">{money(data.earned)}</h2>
      <p className="hisaab-hero-summary num">
        {t("hisaabHeroSummary", { earned: money(data.earned), stuck: money(data.pending_followup_total) })}
      </p>
      <p className="hisaab-routine num">{t("hisaabRoutineSeparate", { amount: money(data.routine_monthly) })}</p>
    </section>
    <div className="money-split">
      <div className="card stat stat--ok">
        <span>{t("hisaabApproved")}</span>
        <strong className="num">{money(data.approved)}</strong>
      </div>
      <div className="card stat">
        <span>{t("hisaabAwaiting")}</span>
        <strong className="num">{money(data.awaiting_anm)}</strong>
      </div>
    </div>
    {data.pending_followup.length > 0 && <section className="follow-up card">
      <div className="follow-up-head">
        <div className="tile-icon"><Icon name="family" size={24} /></div>
        <div>
          <h2>{t("hisaabStuckTitle")}</h2>
          <strong className="num">{money(data.pending_followup_total)}</strong>
        </div>
      </div>
      <ul>
        {data.pending_followup.map((line) => {
          const text = lang === "hi"
            ? (line.reason_speech || lookupHouseholdName(line.household_id, line.name, households, lang))
            : (line.reason_text || line.name);
          return <li key={line.id}>{text}</li>;
        })}
      </ul>
    </section>}
    <a className="button button--gold" href={api.claimForm(data.month)} target="_blank" rel="noreferrer">
      <Icon name="paper" /> {t("hisaabOpenForm")}
    </a>
    <section className="card summary">
      <button type="button" className="button button--outline" onClick={() => void copy()}>
        <Icon name="copy" /> {t("hisaabCopyWhatsapp")}
      </button>
      <details>
        <summary>{t("hisaabSummaryToggle")}</summary>
        <textarea aria-label={t("hisaabSummaryAria")} readOnly value={summary} rows={6} />
      </details>
      {copyStatus && <p role="status">{copyStatus}</p>}
    </section>
    <section className="card">
      <header className="claim-list-heading">
        <h2>{t("hisaabLinesTitle")}</h2>
      </header>
      <ul className="claim-list">
        {data.lines.map((line) => <li key={line.id}>
          <div>
            <strong>{lookupHouseholdName(line.household_id, line.name, households, lang)}</strong>
            <p>{claimLabel(line.code)}</p>
            <Status status={line.status} />
          </div>
          <strong className="line-amount num">{money(line.amount)}</strong>
        </li>)}
        {!data.lines.length && <li>{t("hisaabNoLines")}</li>}
      </ul>
    </section>
  </main>;
}
