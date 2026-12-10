import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api, type ConfirmResult, type Draft, type Household, type SpokenText } from "./api";
import { ReadingChips, readingTiles } from "./cards";
import {
  displaySpoken, getActiveLang,
  lookupHouseholdName, otherLabelText, t,
} from "./i18n";
import { Icon, money, RateSource, serviceLabel, symptomLabel, visitTypeMeta } from "./ui";

export function Sheet({ title, subtitle, onClose, locked, short, children }: {
  title: string; subtitle?: string; onClose: () => void; locked?: boolean; short?: boolean; children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);
  useEffect(() => {
    dialog.current?.scrollTo(0, 0);
    heading.current?.focus({ preventScroll: true });
  }, [title]);
  useEffect(() => {
    const element = dialog.current;
    const viewport = window.visualViewport;
    if (!short || !element || !viewport) return;
    const adjust = () => {
      const offset = viewport.scale > 1.01 ? 0 : Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop);
      element.style.setProperty("--keyboard-offset", `${offset}px`);
    };
    viewport.addEventListener("resize", adjust);
    viewport.addEventListener("scroll", adjust);
    adjust();
    return () => {
      viewport.removeEventListener("resize", adjust);
      viewport.removeEventListener("scroll", adjust);
      element.style.removeProperty("--keyboard-offset");
    };
  }, [short]);

  return <dialog className={short ? "sheet sheet--short" : "sheet"} ref={dialog} aria-labelledby="sheet-title"
    onCancel={(event) => { event.preventDefault(); if (!locked) onClose(); }}>
    <div className="sheet-header">
      <div><h2 id="sheet-title" ref={heading} tabIndex={-1}>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>
      <button className="icon-button" type="button" onClick={onClose} disabled={locked} aria-label={t("sheetCloseAria")}>
        <Icon name="close" />
      </button>
    </div>
    <div className="sheet-body">{children}</div>
  </dialog>;
}

export function TranscriptForm({ onSubmit, disabled, correction = false, fieldHint = "", initialText = "" }: {
  onSubmit: (transcript: string) => void; disabled: boolean; correction?: boolean; fieldHint?: string; initialText?: string;
}) {
  const [text, setText] = useState(initialText);
  useEffect(() => { setText(initialText); }, [initialText]);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (text.trim()) onSubmit(text.trim());
  }

  return <form className="transcript-form" onSubmit={submit}>
    <label htmlFor="visit-text">{correction ? t("formWriteChange") : t("formWriteVisit")}</label>
    {fieldHint && <p className="field-edit-chip" role="status"><Icon name="edit" size={15} /> {fieldHint}</p>}
    <small id="visit-example">{correction ? t("formExampleChange") : t("formExampleVisit")}</small>
    <textarea id="visit-text" aria-describedby="visit-example" value={text} onChange={(event) => setText(event.target.value)} rows={2} maxLength={3000} autoFocus />
    <button type="submit" className="button button--ink" disabled={disabled || !text.trim()}>
      {correction ? t("formSubmitChange") : t("formSubmitVisit")} <Icon name="arrow" />
    </button>
  </form>;
}

export function Readback({ draft, households = [], review, onEditField }: {
  draft: Draft; households?: Household[]; review: boolean; onEditField?: (fieldHint: string) => void;
}) {
  const lang = getActiveLang();
  const fields = draft.fields;
  const visitType = fields.visit_type ? visitTypeMeta(fields.visit_type) : null;
  const age = fields.visit_type === "ANC" ? fields.pregnancy_month : fields.child_age_days;
  const unit = fields.visit_type === "ANC" ? t("draftMonthUnit") : t("draftDayUnit");
  const name = lookupHouseholdName(fields.beneficiary_id, fields.beneficiary_name, households, lang) || t("draftFallbackName");

  function chip(label: string, key: string, symptom = false) {
    const cls = `tag${symptom ? " tag--symptom" : ""}${onEditField ? " tag--editable" : ""} changed-field`;
    if (onEditField) {
      return <button key={key} type="button" className={cls}
        aria-label={t("draftEditFieldAria", { field: label })}
        onClick={() => onEditField(label)}>
        <span>{label}</span>
        <Icon name="edit" size={14} />
      </button>;
    }
    return <span key={key} className={cls}>{label}</span>;
  }

  return <article className="readback card">
    {review && <p className="draft-question">{t("draftHeading")}</p>}
    <div className="readback-header">
      <div className="tile-icon"><Icon name={visitType?.icon ?? "home"} size={28} /></div>
      <div className="readback-title">
        <h2 key={name} className="changed-field">{name}</h2>
        {visitType && <p key={fields.visit_type} className="changed-field readback-type">{visitType.label}</p>}
      </div>
      {onEditField && <button type="button" className="icon-button readback-edit-btn"
        aria-label={t("draftEditFieldAria", { field: name })}
        onClick={() => onEditField(name)}>
        <Icon name="edit" size={20} />
      </button>}
    </div>
    {age !== null && <div className="detail-block">
      {chip(`${age} ${unit}`, `${unit}-${age}`)}
    </div>}
    {fields.symptoms.length > 0 && <div className="detail-block">
      <h3>{t("draftSectionSymptoms")}</h3>
      <div className="tags">{fields.symptoms.map((item) => chip(symptomLabel(item), item, true))}</div>
    </div>}
    {readingTiles(fields.readings, fields.visit_type).length > 0 && <div className="detail-block">
      <h3>{t("draftSectionReadings")}</h3>
      <ReadingChips readings={fields.readings} visitType={fields.visit_type} onEdit={onEditField} />
    </div>}
    {(fields.other?.length ?? 0) > 0 && <div className="detail-block">
      <h3>{t("draftSectionOther")}</h3>
      <div className="tags">{fields.other!.map((item) => chip(otherLabelText(item, lang), item))}</div>
    </div>}
    {fields.services_given.length > 0 && <div className="detail-block">
      <h3>{t("draftSectionServices")}</h3>
      <div className="tags">{fields.services_given.map((item) => chip(serviceLabel(item), item))}</div>
    </div>}
    {onEditField && <p className="draft-edit-hint">{t("draftTapToFixHint")}</p>}
    <p className="draft-unsaved">{t("draftUnsaved")}</p>
  </article>;
}

export function AlertCard({ alerts, action, title, showCall108 = true }: {
  alerts: SpokenText[]; action?: ReactNode; title?: string; showCall108?: boolean;
}) {
  const lang = getActiveLang();
  return <section className="alert-card" role="alert">
    <div className="alert-heading"><Icon name="warning" size={30} /><h3>{title ?? t("dangerTitle")}</h3></div>
    <ul>{alerts.map((alert) => <li key={alert.text}>{displaySpoken(alert, lang)}</li>)}</ul>
    <div className="alert-actions">
      {showCall108 && <a className="button button--danger-call" href="tel:108">
        <Icon name="phone" size={20} /> {t("dangerCall108")}
      </a>}
      {action}
    </div>
  </section>;
}

export function Result({ result, onDone, showDone = true }: { result: ConfirmResult; onDone: () => void; showDone?: boolean }) {
  const [referred, setReferred] = useState(result.visit.referral_made);
  const [saving, setSaving] = useState(false);
  const [referralError, setReferralError] = useState(false);

  async function recordReferral() {
    setSaving(true);
    setReferralError(false);
    try {
      const visit = await api.referral(result.visit.id);
      if (!visit.referral_made) throw new Error("PHC action was not recorded");
      setReferred(true);
    } catch {
      setReferralError(true);
    } finally {
      setSaving(false);
    }
  }

  const earned = result.claim_lines.filter((line) => line.status === "awaiting_anm" || line.status === "approved");
  const pending = result.claim_lines.filter((line) => line.status === "condition_pending" || line.status === "ready");
  const total = [...earned, ...pending].reduce((sum, line) => sum + line.amount, 0);

  return <div className="stack">
    {result.alerts.length > 0 && <AlertCard title={t("dangerActionTitle")} alerts={result.alerts} action={
      referred ? <p className="referral-status" role="status"><Icon name="check" /> {t("dangerSentPhcDone")}</p> : <>
        <button type="button" className="button button--danger" onClick={() => void recordReferral()} disabled={saving}>
          {saving ? t("dangerSendingPhc") : t("dangerSentPhcButton")}
        </button>
        {referralError && <p className="referral-status" role="status">{t("dangerSentPhcError")}</p>}
      </>
    } />}
    <article className="result-card card" data-tour="claim">
      <div className="tile-icon tile-icon--ok"><Icon name="check" size={30} /></div>
      <h3>{earned.length ? t("resultClaimAdded") : pending.length ? t("resultConditionPending") : t("resultVisitSaved")}</h3>
      {total > 0 && <strong className="result-amount num">{money(total)}</strong>}
      {earned.some((line) => line.status === "awaiting_anm") && <p>{t("resultAwaitingAnm")}</p>}
      {earned.length > 0 && <p className="num">{t("resultMonthTotal", { amount: money(result.earned_total) })}</p>}
      {pending.length > 0 && <p>{t("resultConditionNote")}</p>}
      <RateSource />
    </article>
    {showDone && <button type="button" className="button button--ink" onClick={onDone}>
      <Icon name="home" /> {t("resultBackToday")}
    </button>}
  </div>;
}
