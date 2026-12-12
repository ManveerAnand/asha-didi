// The supervisor's inbox: what needs her, danger first, then answered questions, then new claims to approve.
import type { Household, VisitType } from "./api";
import { displayName, formatTime, getActiveLang, t, type StringKey } from "./i18n";
import { CardHead } from "./anm-card";
import { shortDate, visitTypeMeta } from "./ui";

export interface SupervisorNotice {
  id: number;
  kind: "danger" | "answered" | "approval";
  visit_id: number;
  household_id: number;
  name: string;
  name_hi: string;
  visit_type: VisitType;
  line_ids: number[];
  amount: number;
  note: string | null;
  reply: string | null;
  created_at: string;
  read: boolean;
}

const rank = { danger: 0, answered: 1, approval: 2 } as const;
const tags: Record<SupervisorNotice["kind"], StringKey> = {
  danger: "supTagDanger", answered: "supTagAnswered", approval: "supTagApproval",
};

/** Unread first, by what needs her most; read ones below. Newest first within each. */
export const inboxOrder = (a: SupervisorNotice, b: SupervisorNotice) =>
  Number(a.read) - Number(b.read) || (a.read ? 0 : rank[a.kind] - rank[b.kind]) || b.created_at.localeCompare(a.created_at) || b.id - a.id;

const when = (iso: string) => {
  const at = new Date(iso);
  const day = `${at.getFullYear()}-${String(at.getMonth() + 1).padStart(2, "0")}-${String(at.getDate()).padStart(2, "0")}`;
  return at.toDateString() === new Date().toDateString() ? formatTime(at) : shortDate(day);
};

export function Inbox({ items, openVisit, onOpen }: {
  items: SupervisorNotice[]; openVisit: number | null; onOpen: (notice: SupervisorNotice) => void;
}) {
  const lang = getActiveLang();
  if (!items.length) return <p className="inbox-empty">{t("supInboxEmpty")}</p>;
  const sorted = [...items].sort(inboxOrder);
  const fresh = sorted.filter((item) => !item.read);
  const seen = sorted.filter((item) => item.read);
  const row = (item: SupervisorNotice) => {
      const visit = visitTypeMeta(item.visit_type);
      const danger = item.kind === "danger" && !item.read;
      return <li key={item.id} data-live={`notice-${item.id}`} data-kind={item.kind}
        className={`anm-row triage-card--visit-${item.visit_type}${danger ? " anm-row--danger" : ""}${item.read ? " anm-row--settled" : ""}${openVisit === item.visit_id ? " anm-row--open" : ""}`}>
        <CardHead icon={item.kind === "danger" ? "warning" : visit.icon} name={displayName(item, lang)} onOpen={() => onOpen(item)}
          line={`${visit.label}, ${when(item.created_at)}`} amount={item.amount || undefined}
          tag={<span className={`inbox-tag inbox-tag--${item.kind}`}>
            {!item.read && <span className="inbox-dot" role="img" aria-label={t("supUnread")} />}{t(tags[item.kind])}
          </span>} />
        {item.reply && <p className="inbox-reply anm-row-wide">{item.reply}</p>}
      </li>;
  };
  // Seen notices fold away so the list shows only what still needs her; nothing is deleted.
  return <>
    {fresh.length > 0 && <ul className="inbox-list">{fresh.map(row)}</ul>}
    {seen.length > 0 && <details className="inbox-old" open={!fresh.length && seen.length <= 3}>
      <summary>{t("supInboxOld", { count: seen.length })}</summary>
      <ul className="inbox-list">{seen.map(row)}</ul>
    </details>}
  </>;
}
