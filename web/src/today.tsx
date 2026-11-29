import { useEffect, useState } from "react";
import type { Today, TodayItem, Urgency } from "./api";
import { Icon, money, Notice, SampleRate, visitTypeInfo } from "./ui";

const groups = [
  ["danger", "Abhi zaroori"], ["today", "Aaj ka kaam"], ["overdue", "Der ho gayi"], ["this_week", "Is hafte"],
] as const;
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
  return <div className="progress-ring" role="img" aria-label={`${total} mein se ${done} visits ho gayi`}>
    <svg aria-hidden="true" viewBox="0 0 64 64">
      <circle cx="32" cy="32" r="27" />
      <circle className="progress-fill" cx="32" cy="32" r="27" pathLength="1" strokeDasharray="1" strokeDashoffset={remaining} />
    </svg>
    <strong aria-hidden="true">{done}/{total}</strong>
  </div>;
}

function TriageCard({ item, date, entering, index, done, featured }: {
  item: TodayItem; date: string; entering: boolean; index: number; done?: boolean; featured?: boolean;
}) {
  const urgency = urgencyOf(item);
  const info = visitTypeInfo[item.kind];
  const overdueDays = urgency === "overdue" && item.due_by
    ? (Date.parse(date) - Date.parse(item.due_by)) / 86_400_000 : 0;
  const reason = item.why_text || item.reason_text;
  const urgent = urgency === "danger";
  return <li className={`card triage-card triage-card--${done ? "done" : urgency}${entering ? " triage-card--enter" : ""}`}
    style={entering ? { animationDelay: `${Math.min(index, 7) * 45}ms` } : undefined}>
    <a className="triage-link" data-tour="household" href={`#/ghar/${item.household_id}`}>
      <span className="tile-icon"><Icon name={done ? "check" : urgent ? "warning" : info.icon} size={26} /></span>
      <div className="triage-card-body">
        <h3>{item.name}</h3>
        {featured && <span className="desktop-featured-tag">Sabse pehle</span>}
        {urgent ? <>
          <p className="triage-observation">{reason.split(" — ")[0]}</p>
          <p>{item.action_text || "Pichhli visit dekhein"}</p>
        </> : <p>{overdueDays > 0 ? `${info.label} · ${overdueDays} din der` : reason}</p>}
        {!urgent && (item.rupees_at_stake ?? 0) > 0 && !reason.includes("₹") && <div className="triage-tags">
          <span className="triage-tag">{money(item.rupees_at_stake ?? 0)}</span>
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
  const hasItems = Boolean(today?.items.length);
  useEffect(() => {
    if (!hasItems || hasShownToday) return;
    hasShownToday = true;
    setEntering(true);
    const timeout = window.setTimeout(() => setEntering(false), 620);
    return () => window.clearTimeout(timeout);
  }, [hasItems]);

  const items = today?.items ?? [];
  // A recorded visit can still need urgent follow-up when it raised a danger alert.
  const done = items.filter((item) => item.done_today && urgencyOf(item) !== "danger");
  const todo = items.filter((item) => !item.done_today || urgencyOf(item) === "danger");
  const progress = todayProgress(today);
  const justDone = done.some((item) => item.household_id === confirmedHousehold);
  return <section className={`today-list${highlighted ? " today-list--speaking" : ""}`} aria-labelledby="today-title" data-tour="today-list">
    <div className="section-heading" data-tour="today">
      <div>
        <h2 id="today-title">Aaj ki visits</h2>
        {items.some((item) => (item.rupees_at_stake ?? 0) > 0) && <SampleRate />}
      </div>
      {today && <div className="today-tools">
        {!desktop && <ProgressRing {...progress} />}
        {!offline && <button className="icon-button" aria-label="Aaj ki visits sunein" onClick={onSpeak}
          disabled={busy}><Icon name="speaker" /></button>}
      </div>}
    </div>
    {!today && !failed && !offline && <p role="status" className="loading-text">Aaj ki visits aa rahi hain…</p>}
    {!today && offline && <Notice>Visit jodne ke liye neeche ka button dabayein.</Notice>}
    {today && <>
      {groups.map(([urgency, label]) => {
        const members = todo.filter((item) => urgencyOf(item) === urgency);
        if (!members.length) return null;
        return <section key={urgency} className="triage-group">
          <h3 className={`triage-heading triage-heading--${urgency}`}>{label}</h3>
          <ul className="today-items">
            {members.map((item) => <TriageCard key={`${item.household_id}-${item.kind}`} item={item}
              date={today.date} entering={entering} index={items.indexOf(item)} featured={item.household_id === featuredId} />)}
          </ul>
        </section>;
      })}
      {!todo.length && <Notice>Aaj koi visit baaki nahi hai.</Notice>}
      {done.length > 0 && <details className="triage-done card">
        <summary>
          <span key={done.length} className={`done-tick${justDone ? " done-tick--recent" : ""}`}><Icon name="check" size={21} /></span>
          Ho gaya ({done.length})
        </summary>
        <ul className="today-items">
          {done.map((item) => <TriageCard key={`${item.household_id}-${item.kind}`} item={item} date={today.date}
            entering={false} index={0} done />)}
        </ul>
      </details>}
    </>}
  </section>;
}
