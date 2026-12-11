// The visit report: everything the supervisor needs to answer "should I approve this?", with the answer at the bottom.
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Alert, HouseholdCard, Line, Visit } from "./api";
import { QueryForm } from "./anm-card";
import { ReadingChips, readingTiles } from "./cards";
import { displayName, displaySpoken, formatHouseholdIdentity, getActiveLang, otherLabelText, t, type StringKey } from "./i18n";
import { claimLabel, Icon, money, Notice, serviceLabel, shortDate, SkeletonList, Status, symptomLabel, visitTypeMeta } from "./ui";
import { Sheet } from "./visit";

interface Report { visit: Visit; household: HouseholdCard; alerts: Alert[]; lines: Line[]; earlier: Visit[] }
type Send = <T>(path: string, body?: object) => Promise<T>;

/** What this visit type normally carries in the app and this one does not. Not a payment or medical rule. */
export function notRecorded(visit: Visit): StringKey[] {
  const { visit_type: type, services_given: services, readings = {} } = visit;
  const missing: StringKey[] = [];
  if (type === "ANC") {
    if (visit.pregnancy_month === null) missing.push("supMissMonth");
    if (readings.bp_sys === undefined) missing.push(services.includes("bp_check") ? "supMissBpValue" : "supMissBp");
  }
  if ((type === "HBNC" || type === "IMMUNISATION") && visit.child_age_days === null) missing.push("supMissAge");
  if (type === "HBNC" && readings.weight_kg === undefined) missing.push(services.includes("weight_check") ? "supMissWeightValue" : "supMissWeight");
  if (type === "IMMUNISATION" && !services.includes("vaccine_given")) missing.push("supMissVaccine");
  if (type === "FP_REFERRAL" && !visit.referral_made
    && !services.some((code) => code === "fp_counselling" || code === "fp_service_done" || code === "referral_slip")) missing.push("supMissFp");
  return missing;
}

function span(count: number, unit: "draftMonthUnit" | "draftDayUnit") {
  const word = t(unit);
  return `${count} ${count === 1 && getActiveLang() === "en" ? word.slice(0, -1) : word}`;
}
const ageSpan = (days: number) => days < 60 ? span(days, "draftDayUnit") : span(Math.round(days * 12 / 365), "draftMonthUnit");
const daysBetween = (from: string, to: string) => Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000);

function Section({ title, children, className = "" }: { title: string; children: ReactNode; className?: string }) {
  return <section className={`report-section ${className}`}><h3>{title}</h3>{children}</section>;
}

function Body({ report, picked, onPick }: { report: Report; picked: Set<number>; onPick: (id: number) => void }) {
  const lang = getActiveLang();
  const { visit, household, alerts, lines, earlier } = report;
  const missing = notRecorded(visit);
  const waiting = lines.filter((line) => line.status === "awaiting_anm");
  const asked = lines.filter((line, index) => line.note && lines.findIndex((other) => other.note === line.note && other.reply === line.reply) === index);
  const identity = formatHouseholdIdentity(household, lang);
  return <>
    {identity && <p className="report-who">{identity}</p>}
    {lines.length > 0 && <Section title={t("supClaimTitle")}>
      <ul className="report-claims">
        {lines.map((line) => <li key={line.id}>
          {waiting.length > 1 && line.status === "awaiting_anm"
            ? <label><input type="checkbox" checked={picked.has(line.id)} onChange={() => onPick(line.id)} /><span>{claimLabel(line.code)}</span></label>
            : <span>{claimLabel(line.code)}</span>}
          <strong className="num">{money(line.amount)}</strong>
          {line.status !== "awaiting_anm" && <Status status={line.status} />}
        </li>)}
      </ul>
    </Section>}
    {alerts.length > 0 && <Section title={t("dangerTitle")} className="report-danger">
      {alerts.map((alert) => <p key={alert.rule_id}>{displaySpoken(alert, lang)}</p>)}
      <p><strong>{t(visit.referral_made ? "anmReferralRecorded" : "supReferralMissing")}</strong></p>
    </Section>}
    <Section title={t("supRecordedTitle")}>
      {visit.visit_type === "ANC" && visit.pregnancy_month !== null && <p>{t("supMonth", { value: span(visit.pregnancy_month, "draftMonthUnit") })}</p>}
      {visit.child_age_days !== null && <p>{t("supAge", { value: ageSpan(visit.child_age_days) })}</p>}
      {readingTiles(visit.readings, visit.visit_type).length > 0 && <ReadingChips readings={visit.readings} visitType={visit.visit_type} />}
      {visit.symptoms.length > 0
        ? <div className="tags">{visit.symptoms.map((code) => <span key={code} className="tag tag--symptom">{symptomLabel(code)}</span>)}</div>
        : <p>{t("supNoSymptoms")}</p>}
      {visit.services_given.length + (visit.other?.length ?? 0) > 0 && <div className="tags">
        {visit.services_given.map((code) => <span key={code} className="tag"><Icon name="check" size={16} />{serviceLabel(code)}</span>)}
        {visit.other?.map((code) => <span key={code} className="tag">{otherLabelText(code, lang)}</span>)}
      </div>}
    </Section>
    {missing.length > 0 && <Section title={t("supMissingTitle")} className="report-missing">
      <ul>{missing.map((key) => <li key={key}>{t(key)}</li>)}</ul>
    </Section>}
    <Section title={t("supWordsTitle")}>
      {visit.transcript ? <blockquote>{visit.transcript}</blockquote> : <p>{t("supNoWords")}</p>}
    </Section>
    <Section title={t("supEarlierTitle")}>
      {earlier.length ? <ol className="report-earlier">
        {earlier.map((before) => {
          const days = daysBetween(before.visit_date, visit.visit_date);
          return <li key={before.id} className={before.visit_type === visit.visit_type ? "is-same" : undefined}>
            <span><strong>{visitTypeMeta(before.visit_type).label}</strong>
              {before.visit_type === visit.visit_type && <small className="report-same">{t("supSameType")}</small>}</span>
            <span>{shortDate(before.visit_date)}, {days ? t("supBefore", { span: span(days, "draftDayUnit") }) : t("supSameDay")}</span>
          </li>;
        })}
      </ol> : <p>{t("supNoEarlier")}</p>}
    </Section>
    {asked.length > 0 && <Section title={t("supQuestionTitle")}>
      {asked.map((line) => <dl key={line.id} className="report-talk">
        <dt>{t("anmQueryLabel")}</dt><dd>{line.note}</dd>
        <dt>{t("supAnswer")}</dt><dd>{line.reply ?? t("supNoAnswer")}</dd>
      </dl>)}
    </Section>}
  </>;
}

/** The desktop side panel: not modal, so the list beside it stays usable. On a phone the same content is a full sheet. */
function Panel({ title, subtitle, onClose, children }: { title: string; subtitle?: string; onClose: () => void; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    panel.current?.scrollTo(0, 0);
    heading.current?.focus({ preventScroll: true });
  }, [title]);
  return <section className="report-panel" ref={panel} aria-labelledby="report-title"
    onKeyDown={(event) => { if (event.key === "Escape") onClose(); }}>
    <div className="sheet-header">
      <div><h2 id="report-title" ref={heading} tabIndex={-1}>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>
      <button className="icon-button" type="button" onClick={onClose} aria-label={t("supReportBack")}><Icon name="close" /></button>
    </div>
    <div className="sheet-body">{children}</div>
  </section>;
}

export function VisitReport({ visitId, flash, wide, hasNext, fresh, send, onLine, onDecided, onNext, onClose }: {
  visitId: number | null; // null: nothing is left to decide
  flash?: StringKey; wide: boolean; hasNext: boolean;
  fresh: ReactNode; // the "2 new" button, when something arrived while she reads
  send: Send; onLine: (line: Line) => void; onDecided: (action: "approve" | "query") => void;
  onNext: () => void; onClose: () => void;
}) {
  const lang = getActiveLang();
  const [report, setReport] = useState<Report | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [skipped, setSkipped] = useState<Set<number>>(new Set());
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState(false);

  useEffect(() => {
    let active = true;
    setReport(null);
    setFailed(false);
    setAsking(false);
    setProblem(false);
    setSkipped(new Set());
    if (visitId !== null) {
      send<Report>(`/anm/visits/${visitId}`).then((data) => { if (active) setReport(data); }, () => { if (active) setFailed(true); });
    }
    return () => { active = false; };
  }, [visitId, attempt]);

  const waiting = report?.lines.filter((line) => line.status === "awaiting_anm") ?? [];
  const picked = waiting.filter((line) => !skipped.has(line.id));

  async function decide(action: "approve" | "query", note?: string) {
    setBusy(true);
    setProblem(false);
    let left = waiting.length;
    try {
      for (const line of picked) {
        const updated = await send<Line>(`/anm/claims/${line.id}/${action}`, action === "query" ? { note } : {});
        setReport((current) => current && { ...current, lines: current.lines.map((one) => one.id === updated.id ? updated : one) });
        onLine(updated);
        left -= 1;
      }
      setAsking(false);
      if (left) setSkipped(new Set()); // the claims she held back are what is left to decide here
      else onDecided(action);
    } catch {
      setProblem(true);
    } finally {
      setBusy(false);
    }
  }

  const visit = report?.visit;
  const name = report ? displayName(report.household, lang) : "";
  const title = report ? name : visitId === null || failed ? t("supReportTitle") : t("supReportLoading");
  const Frame = wide ? Panel : Sheet;
  return <Frame title={title} subtitle={visit && `${visitTypeMeta(visit.visit_type).label}, ${shortDate(visit.visit_date)}`}
    onClose={onClose}>
    <div className="report">
      {fresh}
      {flash && <p className="report-flash" role="status"><Icon name="check" size={20} /> {t(flash)}</p>}
      {failed && <Notice onRetry={() => setAttempt((value) => value + 1)}>{t("supReportFailed")}</Notice>}
      {visitId !== null && !report && !failed && <SkeletonList rows={3} />}
      {visitId === null && <button type="button" className="button button--ink" onClick={onClose}>{t("supReportBack")}</button>}
      {report && <Body report={report} picked={new Set(picked.map((line) => line.id))} onPick={(id) => setSkipped((current) => {
        const next = new Set(current);
        if (!next.delete(id)) next.add(id);
        return next;
      })} />}
    </div>
    {report && <div className="report-actions">
      {problem && <p className="anm-feedback--problem" role="alert">{t("anmSaveFailed")}</p>}
      {asking ? <div onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.preventDefault(); // leaves the question, not the report
        event.stopPropagation();
        setAsking(false);
      }}><QueryForm id="report-query" name={name} busy={busy} onSend={(note) => void decide("query", note)} onCancel={() => setAsking(false)} /></div>
        : waiting.length ? <div className="anm-actions">
          <button type="button" className="button button--ok" disabled={busy || !picked.length} onClick={() => void decide("approve")}>
            {t("supApprove", { amount: money(picked.reduce((sum, line) => sum + line.amount, 0)) })}
          </button>
          <button type="button" className="button button--outline" disabled={busy || !picked.length} onClick={() => setAsking(true)}>{t("anmQueryButton")}</button>
        </div> : <>
          <p>{t("supNothingToApprove")}</p>
          {hasNext && <button type="button" className="button button--ink" onClick={onNext}>{t("supNext")} <Icon name="arrow" size={20} /></button>}
        </>}
    </div>}
  </Frame>;
}
