import { useEffect, useRef, useState } from "react";
import { api, ApiError, type AgeEstimate, type HouseholdCard, type HouseholdDetail, type ScheduleEntry, type Visit } from "./api";
import { ReadingChips } from "./cards";
import {
  categoryLabel, displayName, displaySpoken, displayTodayReason,
  formatHouseholdIdentity, getActiveLang, t,
} from "./i18n";
import {
  claimLabel, Icon, money, Notice, RateSource, serviceLabel, shortDate, SkeletonList, Status, symptomLabel, visitTypeMeta,
} from "./ui";

/** One chip per scheduled NHM visit. Done: what was recorded. Everything else: the sourced checklist. */
function ScheduleStrip({ entries, visits }: { entries: ScheduleEntry[]; visits: Visit[] }) {
  const lang = getActiveLang();
  const todayIndex = entries.findIndex((entry) => entry.status === "due_today");
  const [open, setOpen] = useState<number | null>(null);
  const strip = useRef<HTMLUListElement>(null);
  // Bring today's chip into view on a narrow phone without scrolling the page.
  useEffect(() => {
    const list = strip.current;
    const chip = list?.querySelector<HTMLElement>(".schedule-chip--due_today");
    if (list && chip) list.scrollLeft += chip.getBoundingClientRect().left - list.getBoundingClientRect().left - 16;
  }, [entries]);
  const label = (entry: ScheduleEntry) => lang === "hi" ? entry.label_hi : entry.label;
  const statusText = (entry: ScheduleEntry) => entry.status === "done" ? t("scheduleDone")
    : entry.status === "missed" ? t("scheduleMissed")
    : entry.status === "due_today" ? t(entry.late ? "scheduleLate" : "scheduleToday") : shortDate(entry.due_date);
  const picked = open === null ? null : entries[open];
  const visit = picked?.visit_id ? visits.find((item) => item.id === picked.visit_id) : undefined;
  const recorded = lang === "hi" ? (visit?.summary_speech ?? picked?.summary_speech) : (visit?.summary_text ?? picked?.summary_text);
  return <section className="card schedule" aria-labelledby="schedule-title">
    <h2 id="schedule-title">{t("scheduleTitle")}</h2>
    <ul className="schedule-strip" ref={strip}>
      {entries.map((entry, index) => <li key={entry.label}>
        <button type="button" aria-pressed={open === index} aria-controls="schedule-panel"
          aria-label={t("scheduleChipAria", { label: label(entry), status: statusText(entry), date: shortDate(entry.due_date) })}
          className={`schedule-chip schedule-chip--${entry.status}${entry.late ? " schedule-chip--late" : ""}${index === todayIndex ? " schedule-chip--now" : ""}`}
          onClick={() => setOpen(open === index ? null : index)}>
          <strong>{label(entry)}</strong>
          <span>{entry.status === "done" && <Icon name="check" size={14} />}{statusText(entry)}</span>
        </button>
      </li>)}
    </ul>
    <div id="schedule-panel" className="schedule-panel" aria-live="polite">
      {picked && (picked.status === "done" ? <>
        <h3>{t("scheduleRecorded")}</h3>
        {recorded ? <p>{recorded}</p> : <p>{t("scheduleNoDetail")}</p>}
      </> : <>
        <h3>{t("scheduleChecklist")}</h3>
        <p className="schedule-when">
          {t("scheduleDue", { date: shortDate(picked.due_date) })}
          {picked.kind === "ANC" && <span className="tag tag--estimate">{t("scheduleEstimated")}</span>}
          {picked.window && <span>{lang === "hi" ? picked.window_hi : picked.window}</span>}
        </p>
        {picked.checklist.length > 0 && <ul className="schedule-items">
          {picked.checklist.map((item) => <li key={item.text}>{displaySpoken(item, lang)}</li>)}
        </ul>}
        {picked.source && <small className="schedule-source">{t("scheduleSource")}: {picked.source}</small>}
      </>)}
    </div>
  </section>;
}

export function HouseholdScreen({ id, added, offline, reloadKey = 0, busy, onOpened, onStart }: {
  id: number; added: boolean; offline: boolean; reloadKey?: number;
  busy: boolean; onOpened: (detail: HouseholdDetail) => void; onStart: (household: HouseholdCard) => void;
}) {
  const [detail, setDetail] = useState<HouseholdDetail | null>(null);
  const [failure, setFailure] = useState("");
  const [attempt, setAttempt] = useState(0);
  const lang = getActiveLang();
  // Once per visit to this screen, with the newest callback: reloads and language changes stay quiet.
  const opened = useRef(false);
  const announce = useRef(onOpened);
  announce.current = onOpened;

  useEffect(() => {
    let active = true;
    setFailure("");
    void api.household(id).then((value) => {
      if (!active) return;
      setDetail(value);
      if (opened.current) return;
      opened.current = true;
      announce.current(value);
    }).catch((error) => {
      if (!active) return;
      setFailure(error instanceof ApiError && error.status === 404
        ? t("householdNotFound") : t("householdLoadFailed"));
    });
    return () => { active = false; };
  }, [id, attempt, lang, reloadKey]);

  const household = detail?.household;
  const due = detail?.next_due;
  const last = detail?.recent_visits[0];
  const identification = household ? formatHouseholdIdentity(household, lang) : "";
  const fullPhone = household?.phone_last4 && /^\+?\d{10,}$/.test(household.phone_last4) ? household.phone_last4 : null;
  const age = (household as (HouseholdCard & { age_estimate?: AgeEstimate | null }) | undefined)?.age_estimate;
  const openClaimsTotal = detail?.open_claims.reduce((sum, line) => sum + line.amount, 0) ?? 0;

  return <main className="stack household-screen">
    <a className="household-back" href="#/" data-tour="household-back"><Icon name="back" size={20} /> {t("householdBack")}</a>
    {failure && <Notice onRetry={() => setAttempt((value) => value + 1)}>{failure}</Notice>}
    {!detail && !failure && <>
      <p role="status" className="loading-text">{t("householdLoading")}</p>
      <SkeletonList rows={3} />
    </>}
    {detail && household && <>
      <article className="slip slip--house household-profile">
        {added && <p className="household-added" role="status"><Icon name="check" /> {t("householdAdded")}</p>}
        <div className="slip-head">
          <span className="slip-icon"><Icon name="home" size={22} /></span>
          <div>
            <h1 className="slip-name">{displayName(household, lang)}</h1>
            {identification && <p>{identification}</p>}
          </div>
        </div>
        <div className="tags">
          <span className="tag">{categoryLabel(household.category, lang)}</span>
          {age ? <span className="tag">{displaySpoken(age, lang)}</span> : <>
            {household.pregnancy_month !== null && <span className="tag">{t("householdMonths", { n: household.pregnancy_month })}</span>}
            {household.child_dob && <span className="tag">{t("householdBorn", { date: shortDate(household.child_dob) })}</span>}
          </>}
          {age?.estimated && <span className="tag tag--estimate">{t("scheduleEstimated")}</span>}
          {age && household.child_dob && <span className="tag">{t("householdBorn", { date: shortDate(household.child_dob) })}</span>}
          {openClaimsTotal > 0 && <span className="tag tag--money num">{money(openClaimsTotal)}</span>}
        </div>
        {age?.estimated && age.last_said_text && lang !== "hi" && <p className="household-estimate-note">{age.last_said_text}</p>}
      </article>
      {!!detail.open_alerts?.length && <section className="alert-card household-alert" role="alert">
        <div className="alert-heading"><Icon name="warning" size={28} /><h2>{t("dangerTitle")}</h2></div>
        <ul>{detail.open_alerts.map((alert) => <li key={alert.id}>
          <time dateTime={alert.date}>{shortDate(alert.date)}</time>
          <p>{displaySpoken(alert, lang)}</p>
        </li>)}</ul>
        <a className="button button--danger" href="tel:108"><Icon name="phone" size={20} /> {t("dangerCall108")}</a>
      </section>}
      {!!detail.schedule?.length && <ScheduleStrip entries={detail.schedule} visits={detail.recent_visits} />}
      <div className="stack household-recap">
        {last && <section className="slip slip--past">
          <div className="slip-head">
            <span className="slip-icon"><Icon name="undo" size={22} /></span>
            <div>
              <h2>{t("desktopLastVisit", { date: shortDate(last.visit_date) })}</h2>
              <strong>{visitTypeMeta(last.visit_type).label}</strong>
            </div>
          </div>
          {last.symptoms.length + last.services_given.length > 0 && <ul className="slip-chips">
            {last.symptoms.map((code) => <li className="slip-chip slip-chip--symptom" key={code}>{symptomLabel(code)}</li>)}
            {last.services_given.map((code) => <li className="slip-chip" key={code}><Icon name="check" size={16} />{serviceLabel(code)}</li>)}
          </ul>}
          <ReadingChips readings={last.readings} visitType={last.visit_type} />
        </section>}
        <section className="slip slip--due">
          <div className="slip-head">
            <span className="slip-icon"><Icon name="calendar" size={22} /></span>
            <div>
              <h2>{t("householdNextDue")}</h2>
              {due ? <>
                <strong className="slip-name">{visitTypeMeta(due.kind).label}</strong>
                <span className="slip-meta">
                  {due.due_by && <time dateTime={due.due_by}>{shortDate(due.due_by)}</time>}
                  {due.urgency === "overdue" && <span className="slip-pill">{t("urgencyOverdue")}</span>}
                </span>
                {/* Same rule as the orb's slip: a reason that only repeats the visit's name adds nothing. */}
                {!displayTodayReason(due, lang).toLowerCase().includes(visitTypeMeta(due.kind).label.toLowerCase()) && <p>{displayTodayReason(due, lang)}</p>}
              </> : <p>{t("householdNoNextDue")}</p>}
            </div>
          </div>
        </section>
      </div>
      <div className="household-actions">
        <button type="button" className="button button--gold household-start" disabled={busy || offline} onClick={() => onStart(household)}>
          <Icon name="mic" size={24} /> {t("householdStartVisit")}
        </button>
        {fullPhone && <a className="button button--outline" href={`tel:${fullPhone}`}>
          <Icon name="phone" size={20} /> {t("householdCallFamily")}
        </a>}
      </div>
      {/* A single visit is already on the recap card above. */}
      {detail.recent_visits.length !== 1 && <section className="card household-history">
        <h2>{t("householdHistory")}</h2>
        {detail.recent_visits.length ? <ol className="household-timeline">
          {detail.recent_visits.slice(0, 5).map((visit) => <li key={visit.id}>
            <span className="timeline-marker" aria-hidden="true"><Icon name={visitTypeMeta(visit.visit_type).icon} size={18} /></span>
            <div className="timeline-body">
              <div className="timeline-head">
                <strong>{visitTypeMeta(visit.visit_type).label}</strong>
                <time dateTime={visit.visit_date}>{shortDate(visit.visit_date)}</time>
              </div>
              {visit.summary_text && lang !== "hi" && <p>{visit.summary_text}</p>}
            </div>
          </li>)}
        </ol> : <p>{t("householdNoHistory")}</p>}
      </section>}
      <section className="passbook household-history">
        <div className="section-heading">
          <div className="slip-head">
            <span className="slip-icon"><Icon name="purse" size={22} /></span>
            <h2>{t("householdIncentives")}</h2>
          </div>
          {detail.open_claims.length > 0 && <RateSource />}
        </div>
        {detail.open_claims.length ? <ul className="household-items">
          {detail.open_claims.map((line) => <li key={line.id}>
            <div><strong>{claimLabel(line.code)}</strong><p><Status status={line.status} /></p></div>
            <strong className="line-amount num">{money(line.amount)}</strong>
          </li>)}
        </ul> : <p>{t("householdNoIncentives")}</p>}
      </section>
    </>}
  </main>;
}
