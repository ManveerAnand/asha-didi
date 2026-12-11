import { useEffect, useState } from "react";
import type { Today, TodayItem, Urgency } from "./api";
import { displayName, displayTodayReason, getActiveLang, t, type StringKey } from "./i18n";
import { Icon, money, Notice, RateSource, SkeletonList, visitTypeMeta } from "./ui";

const groups: ReadonlyArray<Urgency> = ["danger", "overdue", "today", "this_week"];
const pillLabel: Record<Urgency, StringKey> = {
  danger: "urgencyDanger", today: "urgencyToday", overdue: "urgencyOverdue", this_week: "urgencyThisWeek",
};
let hasShownToday = false;

export function urgencyOf(item: TodayItem): Urgency {
  return item.urgency ?? (item.priority === "red" ? "danger" : "today");
}

export function todayProgress(today: Today | null) {
  const items = today?.items ?? [];
  return today?.progress ?? { done: items.filter((item) => item.done_today).length, total: items.length };
}

export function ProgressRing({ done, total }: { done: number; total: number }) {
  const remaining = total ? Math.max(0, 1 - done / total) : 1;
  return <div className="progress-ring" role="img" aria-label={t("todayProgressAria", { done, total })}>
    <svg aria-hidden="true" viewBox="0 0 64 64">
      <circle cx="32" cy="32" r="27" />
      <circle className="progress-fill" cx="32" cy="32" r="27" pathLength="1" strokeDasharray="1" strokeDashoffset={remaining} />
    </svg>
    <strong className="num" aria-hidden="true">{done}/{total}</strong>
  </div>;
}

function TriageCard({ item, date, entering, index, done, featured }: {
  item: TodayItem; date: string; entering: boolean; index: number; done?: boolean; featured?: boolean;
}) {
  const lang = getActiveLang();
  const urgency = urgencyOf(item);
  const info = visitTypeMeta(item.kind);
  const overdueDays = urgency === "overdue" && item.due_by
    ? Math.max(1, Math.round((Date.parse(date) - Date.parse(item.due_by)) / 86_400_000)) : 0;
  const reason = displayTodayReason(item, lang);
  const urgent = urgency === "danger";
  const name = displayName(item, lang);
  const state = done ? "done" : urgency;
  const status = t(done ? "statusDotDone" : pillLabel[urgency]);
  return <li className={`card triage-card triage-card--${state} triage-card--visit-${item.kind}${entering ? " triage-card--enter" : ""}`}
    style={entering ? { animationDelay: `${Math.min(index, 7) * 45}ms` } : undefined}>
    <a className="triage-link" data-tour="household" href={`#/ghar/${item.household_id}`}
      aria-label={`${name}, ${status}`}>
      <span className="tile-icon"><Icon name={done ? "check" : urgent ? "warning" : info.icon} size={24} /></span>
      <div className="triage-card-body">
        <h3>{name}</h3>
        {featured && <span className="desktop-featured-tag">{t("featuredTag")}</span>}
        {urgent && <>
          <p className="triage-observation">{reason.split(" — ")[0]}</p>
          <p>{t("dangerActionFallback")}</p>
        </>}
        {!urgent && <p className="triage-meta">{overdueDays > 0 ? t(overdueDays === 1 ? "overdueDay" : "overdueDays", { label: info.label, days: overdueDays }) : info.label}</p>}
        {!urgent && (item.rupees_at_stake ?? 0) > 0 && <div className="triage-tags">
          <span className="triage-tag num">{money(item.rupees_at_stake ?? 0)}</span>
        </div>}
        {/* A once-only payment already claimed: say so, or the missing amount looks like a bug. */}
        {!urgent && item.already_claimed && <div className="triage-tags">
          <span className="triage-tag triage-tag--claimed">{t("alreadyClaimed")}</span>
        </div>}
      </div>
      <span className="triage-link-icon"><Icon name="arrow" size={20} /></span>
    </a>
  </li>;
}

export function TodayTriage({ today, offline, failed, busy, highlighted, confirmedHousehold, onSpeak, desktop, featuredId }: {
  today: Today | null; offline: boolean; failed: boolean; busy: boolean; highlighted: boolean;
  confirmedHousehold: number | null; onSpeak: () => void; desktop?: boolean; featuredId?: number;
}) {
  const [entering, setEntering] = useState(false);
  const [slowLoad, setSlowLoad] = useState(false);
  const hasItems = Boolean(today?.items.length);
  useEffect(() => {
    if (today || failed || offline) { setSlowLoad(false); return; }
    const timer = window.setTimeout(() => setSlowLoad(true), 3500);
    return () => window.clearTimeout(timer);
  }, [today, failed, offline]);
  useEffect(() => {
    if (!hasItems || hasShownToday) return;
    hasShownToday = true;
    setEntering(true);
    const timeout = window.setTimeout(() => setEntering(false), 620);
    return () => window.clearTimeout(timeout);
  }, [hasItems]);

  const items = today?.items ?? [];
  const done = items.filter((item) => item.done_today && urgencyOf(item) !== "danger");
  const todo = items.filter((item) => !item.done_today || urgencyOf(item) === "danger");
  const progress = todayProgress(today);
  const justDone = done.some((item) => item.household_id === confirmedHousehold);

  return <section className={`today-list${highlighted ? " today-list--speaking" : ""}`} aria-labelledby="today-title" data-tour="today-list">
    <div className="section-heading" data-tour="today">
      <div>
        <h2 id="today-title">{t("todayTitle")}</h2>
        {today && <p className="today-progress-sub num">{t("todayProgressText", { done: progress.done, total: progress.total })}</p>}
      </div>
      {today && <div className="today-tools">
        {!desktop && <ProgressRing {...progress} />}
        {!offline && <button type="button" className="icon-button" aria-label={t("todaySpeakAria")} onClick={onSpeak}
          disabled={busy}><Icon name="speaker" /></button>}
      </div>}
    </div>
    {!today && !failed && !offline && <>
      <p role="status" className="loading-text">{slowLoad ? t("coldStartNote") : t("todayLoading")}</p>
      <SkeletonList rows={3} />
    </>}
    {!today && offline && <Notice>{t("todayOfflineEmpty")}</Notice>}
    {today && <>
      {groups.map((urgency) => {
        const members = todo.filter((item) => urgencyOf(item) === urgency);
        if (!members.length) return null;
        return <section key={urgency} className="triage-group" aria-labelledby={`triage-${urgency}`}>
          <h3 id={`triage-${urgency}`} className={`triage-heading triage-heading--${urgency}`}>{t(pillLabel[urgency])} <span className="num">({members.length})</span></h3>
          <ul className="today-items">
            {members.map((item) => <TriageCard key={`${item.household_id}-${item.kind}`} item={item}
              date={today.date} entering={entering} index={items.indexOf(item)}
              featured={item.household_id === featuredId} />)}
          </ul>
        </section>;
      })}
      {!todo.length && <Notice>{t("todayAllDone")}</Notice>}
      {done.length > 0 && <details className="triage-done" open>
        <summary>
          <span key={done.length} className={`done-tick${justDone ? " done-tick--recent" : ""}`}><Icon name="check" size={20} /></span>
          {t("todayDoneSummary", { count: done.length })}
        </summary>
        <ul className="today-items">
          {done.map((item) => <TriageCard key={`${item.household_id}-${item.kind}`} item={item} date={today.date}
            entering={false} index={0} done />)}
        </ul>
      </details>}
      {items.some((item) => (item.rupees_at_stake ?? 0) > 0) && <p className="list-rate-footnote"><RateSource /></p>}
    </>}
  </section>;
}
