import { useEffect, useRef, useState, type MouseEventHandler, type ReactNode } from "react";
import type { Today } from "./api";
import { formatShortDateCompact, getActiveLang, t } from "./i18n";
import { ProgressRing, TodayTriage, todayProgress } from "./today";
import { Icon, money, shortDate, useCountUp } from "./ui";
import { signedInName } from "./face-match";

// The signed-in ASHA by face or voice sign-up; the demo profile when the role was picked without a name.
const ashaName = () => signedInName("asha") ?? (getActiveLang() === "hi" ? "सुनीता" : "Sunita");
import { Wave, type useHold } from "./stage";
import { MicFace, type VoicePhase } from "./mic";

export function Header({ desktop, onHome, onSettings, today, earned }: {
  desktop: boolean; onHome: MouseEventHandler<HTMLAnchorElement>;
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
          <strong>{t("greetLine", { salutation, name: ashaName() })}</strong>, {formatShortDateCompact(date, lang)}, {t("villageName")}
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
        </div>
      </div>
    </header>;
  }

  return <header className="app-header">
    {brand}
    <div className="header-actions">
      {settingsBtn}
    </div>
  </header>;
}

export function Home({ today, updatedAt, earned, stuck, highlighted, offline, failed, onRetry, onSpeak, onHisaab, busy, confirmedHousehold, actions, voice, sidebar, featuredId }: {
  today: Today | null; earned: number | null; stuck?: number; highlighted: boolean;
  offline: boolean; failed: boolean; onRetry: () => void; onSpeak: () => void; onHisaab: () => void; busy: boolean;
  confirmedHousehold: number | null; updatedAt: string | null; actions?: ReactNode; voice?: ReactNode; sidebar?: boolean; featuredId?: number;
}) {
  const hour = new Date().getHours();
  const salutation = hour < 12 ? t("greetMorning") : hour < 17 ? t("greetAfternoon") : t("greetEvening");
  const Container = sidebar ? "div" : "main";
  const counted = useCountUp(earned ?? 0);
  return <Container className="home">
    {!sidebar && <div className="home-side">
      <section className="greeting">
        <div className="greeting-top">
          <div>
            <h1>{t("greetLine", { salutation, name: ashaName() })}</h1>
            <p className="greeting-date">{today ? `${shortDate(today.date)}, ` : ""}{t("appSubtitle")}</p>
          </div>
        </div>
        <a className="earned-chip passbook" data-tour="earnings" href="#/hisaab" onClick={(event) => {
          if (offline || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          if (!busy) onHisaab();
        }}>
          <div className="earned-main">
            <span>{t("homeEarnedLabel")}</span>
            <strong className="num">{earned === null ? t("homeViewHisaab") : money(counted)}</strong>
          </div>
          {!!stuck && <div className="earned-stuck">
            <span>{t("desktopStatStuck")}</span>
            <strong className="num">{money(stuck)}</strong>
          </div>}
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

export function VoiceDock({ phase, waiting, partial, spoken, prompt, message, offline, failure, hold, onSamples, onType, example, handover }: {
  phase: VoicePhase; waiting: boolean; partial: string; spoken: string; prompt: string; message: string;
  offline: boolean; failure: { text: string; retry: () => void } | null;
  hold: ReturnType<typeof useHold>; onSamples: () => void; onType: () => void;
  /** An example is being "heard" (the mic is closed), and the prompt once it is over. */
  example: boolean; handover?: ReactNode;
}) {
  const [expanded, setExpanded] = useState(false);
  const dockRef = useRef<HTMLDivElement>(null);
  const listening = phase === "listening";
  const speaking = phase === "speaking";
  const processing = waiting || phase === "transcribing";
  const idle = phase === "idle" && !processing;
  const hint = message || (offline ? t("voiceOfflineHint") : prompt || t("voicePromptDefault"));
  useEffect(() => setExpanded(false), [spoken, phase]);
  useEffect(() => {
    const el = dockRef.current;
    if (!el) return;
    const sync = () => document.documentElement.style.setProperty("--dock-height", `${Math.ceil(el.getBoundingClientRect().height)}px`);
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(el);
    return () => {
      ro.disconnect();
      document.documentElement.style.removeProperty("--dock-height");
    };
  }, []);

  const caption = listening ? (partial || t("voiceIdle")) : speaking ? spoken : processing ? t("voiceThinking") : hint;
  const micStateText = listening && !example
    ? t("offlineStopMic")
    : processing
      ? t("voiceThinking")
      : speaking
        ? t("voiceSpeaking")
        : offline
          ? t("voiceOffline")
          : t("voiceIdle");

  const ariaLabel = listening && !example
    ? t("voiceListeningAria")
    : speaking
      ? t("voiceSpeakingAria")
      : offline
        ? t("voiceOfflineAria")
        : t("voiceIdleAria");

  const stateBanner = listening && example
    ? t("examplePlaying")
    : listening
    ? t("voiceStopHint")
    : processing
      ? t("voiceThinking")
      : speaking
        ? t("voiceSpeaking")
        : offline
          ? t("voiceOffline")
          : "";

  const visualPhase: VoicePhase = processing ? "transcribing" : phase;

  return <div ref={dockRef} className={`voice-dock voice-dock--${offline && idle ? "offline" : visualPhase}`}>
    {stateBanner && <p className="voice-state" role="status">
      <span className="voice-state-dot" aria-hidden="true" />
      {stateBanner}
    </p>}
    {idle && failure ? <button type="button" className="voice-caption voice-caption--retry" onClick={failure.retry}
      ref={(node) => node?.focus({ preventScroll: true })}
      aria-label={t("voiceRetryAria", { text: failure.text })}>
      <span>{failure.text}</span><Icon name="retry" size={20} />
    </button> : handover ? null : <p className={`voice-caption voice-caption--${visualPhase}${expanded ? " voice-caption--expanded" : ""}`}
      role="status" aria-live="polite">
      {speaking && <Icon name="speaker" size={17} />}
      {listening && <Icon name="mic" size={17} />}
      <span>{caption}</span>
    </p>}
    {speaking && spoken && <button className="voice-expand" type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? t("voiceExpandLess") : t("voiceExpandMore")}
    </button>}
    {listening && example && <Wave className="example-wave" />}
    {handover}
    <div className="voice-controls">
      <button type="button" className="icon-button voice-side" onClick={onType} disabled={processing} aria-label={t("voiceTypeAria")}>
        <Icon name="keyboard" size={24} />
        <span>{t("voiceTypeButton")}</span>
      </button>
      <button type="button" className={`mic-button mic-button--${visualPhase}${offline ? " mic-button--offline" : ""}`}
        data-tour="orb" {...hold} disabled={processing}
        aria-pressed={listening && !example} aria-label={ariaLabel}>
        <MicFace phase={example && listening ? "idle" : visualPhase} offline={offline} />
        <span className="mic-state-label">{micStateText}</span>
      </button>
      <button type="button" className="icon-button voice-side" data-tour="samples" onClick={onSamples} disabled={processing || offline} aria-label={t("voiceExamplesAria")}>
        <Icon name="sample" size={24} />
        <span>{t("voiceExamplesButton")}</span>
      </button>
    </div>
  </div>;
}
