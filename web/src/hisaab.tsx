import { useEffect, useRef, useState } from "react";
import { api, type HisaabData, type Household } from "./api";
import { cleanDisplaySpeech, formatMonthYear, formatWhatsappSummary, getActiveLang, lookupHouseholdName, t } from "./i18n";
import { claimLabel, Icon, money, Notice, RateSource, SkeletonList, Status, useCountUp } from "./ui";

export function Hisaab({ data, households, failed, onRetry, onSpeak, busy, approvalsAsked }: {
  data: HisaabData | null; households: Household[]; failed: boolean; onRetry: () => void; onSpeak: () => void; busy: boolean; approvalsAsked: boolean;
}) {
  const waitingRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (approvalsAsked) waitingRef.current?.scrollIntoView({ block: "center" });
  }, [approvalsAsked, !data]);
  const [copyStatus, setCopyStatus] = useState("");
  const lang = getActiveLang();
  const earned = useCountUp(data?.earned ?? 0);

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
    <section className="hisaab-hero passbook" data-tour="hisaab">
      <p>{t("hisaabMonthLabel", { month })}</p>
      <h2 className="num">{money(earned)}</h2>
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
      <div ref={waitingRef} className={`card stat${approvalsAsked ? " stat--focus" : ""}`}>
        <span>{t("hisaabAwaiting")}</span>
        <strong className="num">{money(data.awaiting_anm)}</strong>
      </div>
    </div>
    {data.pending_followup.length > 0 && <section className="follow-up">
      <div className="follow-up-head">
        <h2>{t("hisaabStuckTitle")}</h2>
        <strong className="num">{money(data.pending_followup_total)}</strong>
      </div>
      <ul>
        {data.pending_followup.map((line) => {
          const name = lookupHouseholdName(line.household_id, line.name, households, lang);
          const reason = cleanDisplaySpeech((lang === "hi" ? line.reason_speech : line.reason_text) || "", lang);
          return <li className="card" key={line.id}>
            <span className="follow-up-name">{name}<span className="num">{money(line.amount)}</span></span>
            {reason && <p>{reason}</p>}
          </li>;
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
            {line.status === "queried" && <div className="claim-query">
              {line.note && <p><strong>{t("noticeQuestionLabel")}</strong><br />{line.note}</p>}
              <button type="button" className="button button--outline" onClick={() => window.dispatchEvent(new CustomEvent("asha:answer", {
                detail: { id: line.id, name: lookupHouseholdName(line.household_id, line.name, households, lang), amount: line.amount, note: line.note, label: claimLabel(line.code) },
              }))}>
                <Icon name="edit" size={18} /> {t("noticeAnswerCta")}
              </button>
            </div>}
            {line.reply && line.status === "awaiting_anm" && <p className="claim-reply">{t("noticeRepliedLabel", { text: line.reply })}</p>}
          </div>
          <strong className="line-amount num">{money(line.amount)}</strong>
        </li>)}
        {!data.lines.length && <li>{t("hisaabNoLines")}</li>}
      </ul>
    </section>
  </main>;
}
