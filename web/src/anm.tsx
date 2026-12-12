import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { workspaceId, type ClaimWithVisit, type Household, type Line, type TodayItem } from "./api";
import { apiUrl } from "./api-base";
import { CardHead, QueryForm } from "./anm-card";
import { displayName, displaySpoken, displayTodayReason, formatMonthYear, getActiveLang, lookupHouseholdName, t, type StringKey } from "./i18n";
import { Inbox, type SupervisorNotice } from "./inbox";
import { readCache, writeCache } from "./offline";
import { urgencyOf } from "./today";
import { Icon, money, RateSource, shortDate, SkeletonList, Status, symptomLabel, visitTypeMeta } from "./ui";
import { Sheet } from "./visit";
import { VisitReport } from "./visit-report";
import "./supervisor.css";

const filterDefs: ReadonlyArray<readonly ["all" | "danger" | "pending" | "approved", StringKey]> = [
  ["all", "anmFilterAll"],
  ["danger", "anmFilterDanger"],
  ["pending", "anmFilterPending"],
  ["approved", "anmFilterApproved"],
];
type Filter = (typeof filterDefs)[number][0];
const emptyKeys: Record<Filter, StringKey> = {
  all: "anmEmptyAll",
  danger: "anmEmptyDanger",
  pending: "anmEmptyPending",
  approved: "anmEmptyApproved",
};
const totalDefs: ReadonlyArray<readonly [StringKey, "approved" | "awaiting_anm" | "condition_pending"]> = [
  ["anmTotalApproved", "approved"],
  ["anmTotalPending", "awaiting_anm"],
  ["anmTotalCondition", "condition_pending"],
];

function ClaimCard({ line, name, updated, group, open, onOpen, children }: {
  line: ClaimWithVisit; name: string; updated: boolean; group: string; open: boolean; onOpen: () => void; children?: ReactNode;
}) {
  const lang = getActiveLang();
  const visit = visitTypeMeta(line.visit.visit_type);
  const danger = line.alerts.length > 0;
  return <article data-live={`claim-${line.id} visit-${line.visit.id}`} data-tour={`row-${group}`} className={`anm-card anm-row triage-card--visit-${line.visit.visit_type}${danger ? " anm-row--danger" : line.status === "approved" ? " anm-row--settled" : ""}${updated ? " anm-card--updated" : ""}${open ? " anm-row--open" : ""}`}>
    <CardHead icon={danger ? "warning" : visit.icon} name={name} amount={line.amount} onOpen={onOpen}
      line={[visit.label, shortDate(line.visit.visit_date), ...line.visit.symptoms.map(symptomLabel)].join(", ")} />
    {danger && <p className="anm-row-wide">{line.visit.referral_made
      ? t("anmReferralRecorded")
      : line.alerts.map((alert) => displaySpoken(alert, lang)).join(" ")}</p>}
    {line.status !== "awaiting_anm" && <div className="anm-row-wide"><Status status={line.status} /></div>}
    {line.note && <p className="claim-note anm-row-wide"><strong>{t("anmQueryLabel")}</strong><br />{line.note}</p>}
    {line.reply && <p className="claim-note anm-row-wide"><strong>{t("supAnswer")}</strong><br />{line.reply}</p>}
    {updated && <p className="anm-row-wide" role="status">{t("anmQuerySent")}</p>}
    {children}
  </article>;
}

const ANM_PIN_KEY = "asha-didi:anm-pin";
const readPin = () => { try { return sessionStorage.getItem(ANM_PIN_KEY) ?? ""; } catch { return ""; } };
const savePin = (pin: string) => { try { sessionStorage.setItem(ANM_PIN_KEY, pin); } catch { /* ignore */ } };

// The ASHA whose board is open; the Supervisor's sector strip switches it (supervisor.tsx).
let anmWs = workspaceId;
export function setAnmWorkspace(ws: string) { anmWs = ws; }

export interface SectorAsha { ws: string; name: string; village: string; pending: number; pending_count: number; danger: number; unread: number }
/** Every ASHA under this supervisor, asked from her own workspace. */
export const fetchSector = () => anmRequest<{ home: string; ashas: SectorAsha[]; version: string }>("/anm/sector", readPin(), undefined, workspaceId);

async function anmRequest<T>(path: string, pin: string, body?: object, ws = anmWs): Promise<T> {
  const headers: Record<string, string> = { "X-Demo-Workspace": ws };
  if (pin) headers["X-ANM-Pin"] = pin;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(apiUrl(`/api${path}`), {
    cache: "no-store",
    headers,
    ...(body === undefined ? {} : { method: "POST", body: JSON.stringify(body) }),
  });
  if (res.status === 401) throw new Error("unauthorized");
  if (!res.ok) throw new Error("server");
  return res.json();
}

interface NoticeFeed { unread: number; items: SupervisorNotice[] }
const noNotices: NoticeFeed = { unread: 0, items: [] };
const desktopQuery = "(min-width: 1024px)";
// Scrolling, tapping or typing this recently means she is in the middle of something.
const RECENT_MS = 6_000;

export function Anm({ households, today = [], reloadKey = 0, onReady, onApproved, asha }: {
  households: Household[]; today?: TodayItem[]; reloadKey?: number; asha?: SectorAsha; // the ASHA whose board this is
  onReady?: (ready: boolean) => void; onApproved?: () => void; // for the Supervisor's tour
}) {
  const lang = getActiveLang();
  const [lines, setLines] = useState<ClaimWithVisit[] | null>(() => readCache<ClaimWithVisit[]>(`anm-claims:${anmWs}`) ?? null);
  const [pin, setPin] = useState(readPin);
  const [pinRequired, setPinRequired] = useState(false);
  const [pinInput, setPinInput] = useState("");
  const [pinError, setPinError] = useState(false);
  const [filter, setFilter] = useState<Filter>("all");
  const [problem, setProblem] = useState("");
  const [message, setMessage] = useState("");
  const [errorId, setErrorId] = useState<number | null>(null);
  const [updatedId, setUpdatedId] = useState<number | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [bulkConfirm, setBulkConfirm] = useState(false);

  // What the server last said. The board keeps showing `lines` and `known` until she is free or asks for the new ones.
  const [latest, setLatest] = useState(lines);
  const [feed, setFeed] = useState<NoticeFeed>(() => readCache<NoticeFeed>(`anm-notices:${anmWs}`) ?? noNotices);
  const [known, setKnown] = useState(() => new Set(feed.items.map((item) => item.id)));
  const [report, setReport] = useState<{ visit: number | null; flash?: StringKey } | null>(null);
  const [inboxOpen, setInboxOpen] = useState(false); // phone only: the list is a sheet there
  const [wide, setWide] = useState(() => window.matchMedia(desktopQuery).matches);
  const board = useRef<HTMLElement>(null);
  const inboxTitle = useRef<HTMLHeadingElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const lastInput = useRef(0);
  const loads = useRef(0);
  const loaded = useRef(false);

  useEffect(() => {
    const query = window.matchMedia(desktopQuery);
    const update = () => setWide(query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  const arrived = feed.items.filter((item) => !item.read && !known.has(item.id)).length;
  const held = latest !== lines || feed.items.some((item) => !known.has(item.id));
  const occupied = report !== null || editing !== null || bulkConfirm || inboxOpen || busy;

  function showLatest() {
    setLines(latest);
    setKnown(new Set(feed.items.map((item) => item.id)));
  }

  // New things come in by themselves only while she is not using the board.
  useEffect(() => {
    if (!held || occupied) return;
    const settle = () => {
      const root = board.current;
      const pointed = window.matchMedia("(hover: hover)").matches && root?.matches(":hover");
      if (!pointed && !root?.querySelector(":focus-visible") && Date.now() - lastInput.current > RECENT_MS) showLatest();
    };
    settle();
    const timer = window.setInterval(settle, 1_000);
    return () => window.clearInterval(timer);
  }, [held, occupied, latest, feed]);

  useEffect(() => {
    const used = () => { lastInput.current = Date.now(); };
    const events = ["pointerdown", "wheel", "touchmove", "keydown"] as const;
    events.forEach((name) => window.addEventListener(name, used, { passive: true }));
    return () => events.forEach((name) => window.removeEventListener(name, used));
  }, []);

  const plainTitle = useRef(document.title);
  useEffect(() => {
    document.title = feed.unread ? `(${feed.unread}) ${plainTitle.current}` : plainTitle.current;
  }, [feed.unread]);
  useEffect(() => () => { document.title = plainTitle.current; }, []);

  async function load(attemptPin = pin) {
    setProblem("");
    setPinError(false);
    const load = ++loads.current;
    try {
      // One after the other: a wrong PIN must count once toward the lockout.
      const data = await anmRequest<{ lines: ClaimWithVisit[] }>("/anm/claims", attemptPin);
      const notices = await anmRequest<NoticeFeed>("/anm/notices", attemptPin);
      if (load !== loads.current) return; // a newer load is on its way
      setLatest(data.lines);
      setFeed(notices);
      if (!loaded.current) {
        setLines(data.lines);
        setKnown(new Set(notices.items.map((item) => item.id)));
        loaded.current = true;
      }
      writeCache(`anm-claims:${anmWs}`, data.lines);
      writeCache(`anm-notices:${anmWs}`, notices);
      setPinRequired(false);
      if (attemptPin) savePin(attemptPin);
    } catch (err) {
      if (err instanceof Error && err.message === "unauthorized") {
        setPinRequired(true);
        if (attemptPin) setPinError(true);
      } else {
        const cached = readCache<ClaimWithVisit[]>(`anm-claims:${anmWs}`);
        if (!cached) setProblem(t("anmLoadFailed"));
        else if (!lines) { setLines(cached); setLatest(cached); }
      }
    }
  }

  useEffect(() => { void load(); }, [reloadKey]);

  const ready = !!lines && !pinRequired;
  useEffect(() => { onReady?.(ready); }, [ready]);

  function update(line: Line) {
    const patch = (current: ClaimWithVisit[] | null) =>
      current?.map((existing) => existing.id === line.id ? { ...existing, ...line } : existing) ?? null;
    setLines(patch);
    setLatest(patch);
  }

  const send = <T,>(path: string, body?: object) => anmRequest<T>(path, pin, body);

  function markRead(visitId: number) {
    markSeen(feed.items.filter((item) => item.visit_id === visitId && !item.read).map((item) => item.id));
  }

  // Danger stays until she opens it: a bulk "seen" must never bury a sick mother.
  const routineUnread = feed.items.filter((item) => !item.read && item.kind !== "danger" && known.has(item.id)).map((item) => item.id);

  function markSeen(ids: number[]) {
    if (!ids.length) return;
    setFeed((current) => ({
      unread: Math.max(0, current.unread - ids.length),
      items: current.items.map((item) => ids.includes(item.id) ? { ...item, read: true } : item),
    }));
    // Not saved (no network): it comes back unread with the next load, which is the safe side.
    void send("/anm/notices/read", { ids }).catch(() => {});
  }

  function openReport(visitId: number) {
    if (!report) opener.current = document.activeElement as HTMLElement | null;
    setEditing(null);
    setReport({ visit: visitId });
    markRead(visitId);
  }

  function closeReport() {
    setReport(null);
    const back = opener.current;
    window.setTimeout(() => (back?.isConnected ? back : inboxTitle.current)?.focus({ preventScroll: true }));
  }

  /** Visits with a claim still waiting: danger, then answered questions, then the rest, newest first. */
  const waitingVisits = useMemo(() => {
    const order = (line: ClaimWithVisit) => line.alerts.length ? 0 : line.reply ? 1 : 2;
    return [...new Set((latest ?? []).filter((line) => line.status === "awaiting_anm")
      .sort((a, b) => order(a) - order(b) || b.created_at.localeCompare(a.created_at) || b.id - a.id)
      .map((line) => line.visit.id))];
  }, [latest]);
  const nextVisit = waitingVisits.find((id) => id !== report?.visit) ?? null;

  function decided(action: "approve" | "query") {
    if (report?.visit) markRead(report.visit); // she decided with the report in front of her
    // The next report was not her click, so its notice stays unread until she acts on it.
    setReport({ visit: nextVisit, flash: nextVisit === null ? "supAllDone" : action === "approve" ? "supApprovedNext" : "supAskedNext" });
    if (action === "approve") onApproved?.();
  }

  async function change(id: number, action: "approve" | "query", note?: string) {
    setErrorId(null);
    setBusy(true);
    try {
      const updated = action === "approve"
        ? await anmRequest<Line>(`/anm/claims/${id}/approve`, pin, {})
        : await anmRequest<Line>(`/anm/claims/${id}/query`, pin, { note });
      update(updated);
      setEditing(null);
      if (action === "query") setUpdatedId(id);
      else onApproved?.();
    } catch (err) {
      if (err instanceof Error && err.message === "unauthorized") setPinRequired(true);
      else setErrorId(id);
    } finally {
      setBusy(false);
    }
  }

  const newestFirst = [...(lines ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id);
  const routine = newestFirst.filter((line) => line.status === "awaiting_anm" && !line.alerts.length && !line.reply);
  const visible = newestFirst.filter((line) => {
    if (filter === "danger") return !!line.alerts.length;
    if (filter === "pending") return line.status === "awaiting_anm";
    if (filter === "approved") return line.status === "approved";
    return true;
  });
  // Urgent homes with no flagged claim still belong at the top.
  const flagged = new Set(newestFirst.filter((line) => line.alerts.length).map((line) => line.household_id));
  const urgentHomes = filter === "all" || filter === "danger"
    ? today.filter((item) => urgencyOf(item) === "danger" && !flagged.has(item.household_id)) : [];
  const unflagged = visible.filter((line) => !line.alerts.length);
  const groups = [
    { key: "danger", title: t("anmGroupDanger"), items: visible.filter((line) => line.alerts.length), danger: true },
    // An answer she asked for is read one by one, never approved in bulk.
    { key: "answered", title: t("supTagAnswered"), items: unflagged.filter((line) => line.status === "awaiting_anm" && line.reply) },
    { key: "routine", title: t("anmGroupRoutine", { count: routine.length }), items: unflagged.filter((line) => line.status === "awaiting_anm" && !line.reply), batch: true },
    { key: "queried", title: t("anmGroupQueried"), items: unflagged.filter((line) => line.status === "queried") },
    { key: "condition", title: t("anmGroupCondition"), items: unflagged.filter((line) => line.status === "condition_pending" || line.status === "ready") },
    { key: "approved", title: t("anmGroupApproved"), items: unflagged.filter((line) => line.status === "approved"), collapsed: true },
  ];

  async function approveRoutine() {
    setBulkConfirm(false);
    setProblem("");
    setMessage("");
    setBusy(true);
    let done = 0;
    try {
      for (const line of routine) {
        update(await anmRequest<Line>(`/anm/claims/${line.id}/approve`, pin, {}));
        done += 1;
      }
      setMessage(t("anmBulkDone", { done }));
    } catch {
      setMessage(t("anmBulkPartial", { done, left: routine.length - done }));
    } finally {
      setBusy(false);
    }
  }

  const bulkVisible = editing === null && filter !== "danger" && filter !== "approved";
  const batchControls = bulkVisible && <>
    {routine.length > 0 && (bulkConfirm ? <div className="anm-confirm card">
      <p className="num">{t("anmBulkSummary", { count: routine.length, amount: money(routine.reduce((sum, line) => sum + line.amount, 0)) })}</p>
      <p>{formatMonthYear(routine[0].created_at.slice(0, 7), lang)}</p>
      <details>
        <summary>{t("anmBulkNames")}</summary>
        <ul>{routine.map((line) => <li key={line.id}>{lookupHouseholdName(line.household_id, line.name, households, lang)}</li>)}</ul>
      </details>
      <div className="anm-actions">
        <button type="button" className="button button--ok" disabled={busy} onClick={() => void approveRoutine()}>
          {t("anmBulkConfirm", { count: routine.length })}
        </button>
        <button type="button" className="button button--outline" onClick={() => setBulkConfirm(false)}>{t("disambiguateCancel")}</button>
      </div>
    </div> : <button type="button" className="button button--ink anm-bulk" data-tour="bulk" disabled={busy} onClick={() => setBulkConfirm(true)}>
      {t("anmBulkApprove", { count: routine.length })}
    </button>)}
    {message && <p className="anm-feedback" role="status">{message}</p>}
  </>;

  function renderActions(line: ClaimWithVisit, display: string) {
    if (line.status !== "awaiting_anm") return null;
    if (editing === line.id) {
      return <QueryForm id={`query-${line.id}`} name={display} busy={busy}
        onSend={(note) => void change(line.id, "query", note)} onCancel={() => setEditing(null)} />;
    }
    return <div className="claim-actions">
      <div className="anm-actions">
        <button type="button" className="button button--ok" disabled={busy} onClick={() => void change(line.id, "approve")}>
          {t("anmApproveButton")}
        </button>
        <button type="button" className="button button--outline" disabled={busy} onClick={() => setEditing(line.id)}>
          {t("anmQueryButton")}
        </button>
      </div>
    </div>;
  }

  const newButton = arrived > 0 && <button type="button" className="inbox-new" onClick={() => {
    showLatest();
    if (!report) window.setTimeout(() => inboxTitle.current?.focus({ preventScroll: true }));
  }}>{t("supInboxNew", { count: arrived })}</button>;
  const markAll = routineUnread.length > 0 && <button type="button" className="button button--outline inbox-mark-all"
    onClick={() => markSeen(routineUnread)}><Icon name="check" size={18} /> {t("supInboxMarkAll")}</button>;
  const inbox = <Inbox items={feed.items.filter((item) => known.has(item.id))} openVisit={report?.visit ?? null} onOpen={(item) => openReport(item.visit_id)} />;
  const reportView = report && <VisitReport visitId={report.visit} flash={report.flash} wide={wide} hasNext={nextVisit !== null}
    fresh={newButton} send={send} onLine={update} onDecided={decided}
    onNext={() => setReport({ visit: nextVisit })} onClose={closeReport} />;

  return <main className={`stack anm${wide && report ? " anm--report" : ""}`} ref={board}>
    <div className="anm-heading">
      <p>{asha ? `${asha.name}, ${asha.village}` : t("villageName")}</p>
      <h1>{t("anmTitle")}</h1>
    </div>
    {pinRequired && <form className="card stack anm-pin-card" onSubmit={(event) => {
      event.preventDefault();
      if (!pinInput.trim()) return;
      setPin(pinInput.trim());
      void load(pinInput.trim());
    }}>
      <h2>{t("anmPinTitle")}</h2>
      <input type="password" inputMode="numeric" autoComplete="one-time-code" maxLength={8}
        placeholder={t("anmPinPlaceholder")} aria-label={t("anmPinTitle")}
        value={pinInput} onChange={(e) => setPinInput(e.target.value)} required />
      {pinError && <p className="anm-feedback--problem" role="alert">{t("anmPinWrong")}</p>}
      <button type="submit" className="button button--ink" disabled={busy || !pinInput.trim()}>{t("anmPinSubmit")}</button>
    </form>}
    {!pinRequired && !lines && (problem ? <div className="notice" role="status" tabIndex={-1} ref={(node) => node?.focus({ preventScroll: true })}>
      <span>{problem}</span>
      <button type="button" className="button button--outline" onClick={() => void load()}>{t("anmRetry")}</button>
    </div> : <>
      <p role="status" className="loading-text">{t("anmLoading")}</p>
      <SkeletonList rows={3} />
    </>)}
    {lines && <>
      {!wide && <button type="button" className={`inbox-entry${feed.items.some((item) => item.kind === "danger" && !item.read) ? " inbox-entry--danger" : ""}`}
        data-tour="live" onClick={() => { showLatest(); setInboxOpen(true); }}>
        <Icon name="paper" /><span>{t("supInboxTitle")}</span>
        <strong className="num">{t("supInboxUnread", { count: feed.unread })}</strong>
      </button>}
      <div className="anm-stats" data-tour="totals">
        {totalDefs.map(([labelKey, status]) => {
          const these = lines.filter((line) => line.status === status);
          const target: Filter | null = status === "approved" ? "approved" : status === "awaiting_anm" ? "pending" : null;
          const body = <>
            <span className="anm-stat-label">{status === "approved" && <Icon name="check" size={16} />}{status === "condition_pending" && <Icon name="calendar" size={16} />}{t(labelKey)}</span>
            <strong className="num">{money(these.reduce((sum, line) => sum + line.amount, 0))}</strong>
            <small>{status === "approved" ? t("anmStatApprovedHint") : status === "awaiting_anm" ? t("anmStatPendingHint", { count: these.length }) : t("anmStatConditionHint")}</small>
          </>;
          const className = `anm-stat anm-stat--${status}`;
          // a total is also the way into its claims
          return target ? <button type="button" key={status} data-tour={`total-${status}`} className={className} aria-pressed={filter === target}
            onClick={() => { setFilter(target); setEditing(null); setBulkConfirm(false); }}>{body}</button>
            : <div key={status} data-tour={`total-${status}`} className={className}>{body}</div>;
        })}
      </div>
      <RateSource />
      <div className="anm-board">
      <div className="anm-queue">
      <div className="anm-filters" role="group" aria-label={t("anmFiltersAria")}>
        {filterDefs.map(([value, labelKey]) => <button type="button" key={value} className="button button--outline" aria-pressed={filter === value}
          onClick={() => { setFilter(value); setEditing(null); setBulkConfirm(false); }}>{t(labelKey)}</button>)}
      </div>
      {!visible.length && !urgentHomes.length && <div className="notice" role="status">
        <span>{t(emptyKeys[filter])}</span>
        {filter !== "all" && <button type="button" className="button button--outline" onClick={() => setFilter("all")}>{t("anmShowAll")}</button>}
      </div>}
      {!routine.length && bulkVisible && message && <p className="anm-feedback" role="status">{message}</p>}
      {groups.map(({ key, title, items, danger, collapsed, batch }) => {
        const homes = danger ? urgentHomes : [];
        if (!items.length && !homes.length) return null;
        const content = <div className="anm-cards">
          {items.map((line) => {
            const display = lookupHouseholdName(line.household_id, line.name, households, lang);
            return <ClaimCard key={line.id} line={line} name={display} updated={line.id === updatedId} group={key}
              open={report?.visit === line.visit.id} onOpen={() => openReport(line.visit.id)}>
              {errorId === line.id && <p className="anm-feedback--problem anm-row-wide" role="status" tabIndex={-1} ref={(node) => node?.focus({ preventScroll: true })}>{t("anmSaveFailed")}</p>}
              {renderActions(line, display)}
            </ClaimCard>;
          })}
          {homes.map((item) => <article key={`home-${item.household_id}-${item.kind}`} data-tour="row-danger" className={`anm-row anm-row--danger${report && report.visit === item.visit_id ? " anm-row--open" : ""}`}>
            <CardHead icon="warning" name={displayName(item, lang)} line={displayTodayReason(item, lang)}
              onOpen={item.visit_id === undefined ? undefined : () => openReport(item.visit_id!)} />
          </article>)}
        </div>;
        if (collapsed) return <details className="anm-approved card" key={`${key}-${filter}`} open={filter === "approved" || undefined}>
          <summary>{title} ({items.length})</summary>
          {content}
        </details>;
        return <section className="anm-group" key={key}>
          <h2 className={danger ? "anm-urgent-title" : undefined}>{title}</h2>
          {batch && batchControls}
          {content}
        </section>;
      })}
      </div>
      {wide && <aside className="anm-live" aria-labelledby="anm-live-title" data-tour="live">
        <div className="inbox-head"><h2 id="anm-live-title" ref={inboxTitle} tabIndex={-1}>{t("supInboxTitle")}</h2>{!report && newButton}{markAll}</div>
        {inbox}
      </aside>}
      </div>
    </>}
    {!wide && inboxOpen && <Sheet title={t("supInboxTitle")} onClose={() => setInboxOpen(false)}>{!report && newButton}{markAll}{inbox}</Sheet>}
    {reportView}
  </main>;
}
