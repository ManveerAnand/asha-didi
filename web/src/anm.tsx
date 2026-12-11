import { useEffect, useState, type ReactNode } from "react";
import { workspaceId, type ClaimWithVisit, type Household, type Line, type TodayItem } from "./api";
import { apiUrl } from "./api-base";
import { displayName, displaySpoken, displayTodayReason, formatMonthYear, getActiveLang, lookupHouseholdName, t, type StringKey } from "./i18n";
import { readCache, writeCache } from "./offline";
import { urgencyOf } from "./today";
import { Icon, money, RateSource, shortDate, SkeletonList, Status, symptomLabel, visitTypeMeta } from "./ui";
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

function CardHead({ icon, name, line, amount }: { icon: Parameters<typeof Icon>[0]["name"]; name: string; line: string; amount?: number }) {
  return <>
    <span className="anm-ic"><Icon name={icon} size={24} /></span>
    <div className="anm-row-text"><h3>{name}</h3><p>{line}</p></div>
    {amount !== undefined && <strong className="anm-chip num">{money(amount)}</strong>}
  </>;
}

function ClaimCard({ line, name, updated, group, children }: {
  line: ClaimWithVisit; name: string; updated: boolean; group: string; children?: ReactNode;
}) {
  const lang = getActiveLang();
  const visit = visitTypeMeta(line.visit.visit_type);
  const danger = line.alerts.length > 0;
  return <article data-live={`claim-${line.id} visit-${line.visit.id}`} data-tour={`row-${group}`} className={`anm-card anm-row triage-card--visit-${line.visit.visit_type}${danger ? " anm-row--danger" : line.status === "approved" ? " anm-row--settled" : ""}${updated ? " anm-card--updated" : ""}`}>
    <CardHead icon={danger ? "warning" : visit.icon} name={name} amount={line.amount}
      line={[visit.label, shortDate(line.visit.visit_date), ...line.visit.symptoms.map(symptomLabel)].join(", ")} />
    {danger && <p className="anm-row-wide">{line.visit.referral_made
      ? t("anmReferralRecorded")
      : line.alerts.map((alert) => displaySpoken(alert, lang)).join(" ")}</p>}
    {line.status !== "awaiting_anm" && <div className="anm-row-wide"><Status status={line.status} /></div>}
    {line.note && <p className="claim-note anm-row-wide"><strong>{t("anmQueryLabel")}</strong><br />{line.note}</p>}
    {updated && <p className="anm-row-wide" role="status">{t("anmQuerySent")}</p>}
    {children}
  </article>;
}

const ANM_PIN_KEY = "asha-didi:anm-pin";
const readPin = () => { try { return sessionStorage.getItem(ANM_PIN_KEY) ?? ""; } catch { return ""; } };
const savePin = (pin: string) => { try { sessionStorage.setItem(ANM_PIN_KEY, pin); } catch { /* ignore */ } };

async function anmRequest<T>(path: string, pin: string, body?: object): Promise<T> {
  const headers: Record<string, string> = { "X-Demo-Workspace": workspaceId };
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

export function Anm({ households, today = [], reloadKey = 0, onReady, onApproved }: {
  households: Household[]; today?: TodayItem[]; reloadKey?: number;
  onReady?: (ready: boolean) => void; onApproved?: () => void; // for the Supervisor's tour
}) {
  const lang = getActiveLang();
  const [lines, setLines] = useState<ClaimWithVisit[] | null>(() => readCache<ClaimWithVisit[]>("anm-claims") ?? null);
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
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [bulkConfirm, setBulkConfirm] = useState(false);

  const quickNotes = [t("anmQuickNote1"), t("anmQuickNote2"), t("anmQuickNote3")];

  async function load(attemptPin = pin) {
    setProblem("");
    setPinError(false);
    setBusy(true);
    try {
      const data = await anmRequest<{ lines: ClaimWithVisit[] }>("/anm/claims", attemptPin);
      setLines(data.lines);
      writeCache("anm-claims", data.lines);
      setPinRequired(false);
      if (attemptPin) savePin(attemptPin);
    } catch (err) {
      if (err instanceof Error && err.message === "unauthorized") {
        setPinRequired(true);
        if (attemptPin) setPinError(true);
      } else {
        const cached = readCache<ClaimWithVisit[]>("anm-claims");
        if (cached) {
          setLines(cached);
          setProblem("");
        } else {
          setProblem(t("anmLoadFailed"));
        }
      }
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => { void load(); }, [reloadKey]);

  const ready = !!lines && !pinRequired;
  useEffect(() => { onReady?.(ready); }, [ready]);

  function update(line: Line) {
    setLines((current) => current?.map((existing) => existing.id === line.id ? { ...existing, ...line } : existing) ?? null);
  }

  async function change(id: number, action: "approve" | "query") {
    setErrorId(null);
    setBusy(true);
    try {
      const updated = action === "approve"
        ? await anmRequest<Line>(`/anm/claims/${id}/approve`, pin, {})
        : await anmRequest<Line>(`/anm/claims/${id}/query`, pin, { note: note.trim() });
      update(updated);
      setEditing(null);
      setNote("");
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
  const routine = newestFirst.filter((line) => line.status === "awaiting_anm" && !line.alerts.length);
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
  // shortcut: a visit reaches this feed through its claim line; add a visits endpoint if unpaid visits must show too.
  const arrived = [...new Set([...newestFirst].sort((a, b) => b.visit.visit_date.localeCompare(a.visit.visit_date) || b.visit.id - a.visit.id).map((line) => line.visit.id))]
    .slice(0, 6).map((id) => newestFirst.filter((line) => line.visit.id === id));
  const unflagged = visible.filter((line) => !line.alerts.length);
  const groups = [
    { key: "danger", title: t("anmGroupDanger"), items: visible.filter((line) => line.alerts.length), danger: true },
    { key: "routine", title: t("anmGroupRoutine", { count: routine.length }), items: unflagged.filter((line) => line.status === "awaiting_anm"), batch: true },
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
      return <form className="query-form" onSubmit={(event) => {
        event.preventDefault();
        if (!busy && note.trim()) void change(line.id, "query");
      }}>
        <label htmlFor={`query-${line.id}`}>{t("anmQueryFor", { name: display })}</label>
        <textarea id={`query-${line.id}`} rows={2} value={note} onChange={(event) => setNote(event.target.value)} required autoFocus />
        <div className="quick-notes">
          {quickNotes.map((text) => <button key={text} type="button" className="button button--outline" disabled={busy}
            onClick={() => setNote(text)}>{text}</button>)}
        </div>
        <div className="anm-actions">
          <button type="submit" className="button button--ink" disabled={busy || !note.trim()}>{t("anmSendQuery")}</button>
          <button type="button" className="button button--outline" disabled={busy} onClick={() => setEditing(null)}>{t("tourClose")}</button>
        </div>
      </form>;
    }
    return <div className="claim-actions">
      <div className="anm-actions">
        <button type="button" className="button button--ok" disabled={busy} onClick={() => void change(line.id, "approve")}>
          {t("anmApproveButton")}
        </button>
        <button type="button" className="button button--outline" disabled={busy} onClick={() => { setEditing(line.id); setNote(""); }}>
          {t("anmQueryButton")}
        </button>
      </div>
    </div>;
  }

  return <main className="stack anm">
    <div className="anm-heading">
      <p>{t("villageName")}</p>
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
      <div className="anm-stats" data-tour="totals">
        {totalDefs.map(([labelKey, status]) => <div key={status} data-tour={`total-${status}`} className={`anm-stat anm-stat--${status}`}>
          <span>{t(labelKey)}</span>
          <strong className="num">{money(lines.filter((line) => line.status === status).reduce((sum, line) => sum + line.amount, 0))}</strong>
        </div>)}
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
            return <ClaimCard key={line.id} line={line} name={display} updated={line.id === updatedId} group={key}>
              {errorId === line.id && <p className="anm-feedback--problem anm-row-wide" role="status" tabIndex={-1} ref={(node) => node?.focus({ preventScroll: true })}>{t("anmSaveFailed")}</p>}
              {renderActions(line, display)}
            </ClaimCard>;
          })}
          {homes.map((item) => <article key={`home-${item.household_id}-${item.kind}`} data-tour="row-danger" className="anm-row anm-row--danger">
            <CardHead icon="warning" name={displayName(item, lang)} line={displayTodayReason(item, lang)} />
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
      {arrived.length > 0 && <aside className="anm-live" aria-labelledby="anm-live-title">
        <h2 id="anm-live-title">{t("anmLiveTitle")}</h2>
        {arrived.map((claims) => {
          const [first] = claims;
          const visit = visitTypeMeta(first.visit.visit_type);
          const danger = first.alerts.length > 0;
          return <article key={first.visit.id} data-live={`visit-${first.visit.id}`} data-tour="live" className={`anm-row triage-card--visit-${first.visit.visit_type}${danger ? " anm-row--danger" : ""}`}>
            <CardHead icon={danger ? "warning" : visit.icon} name={lookupHouseholdName(first.household_id, first.name, households, lang)}
              line={`${visit.label}, ${shortDate(first.visit.visit_date)}`} amount={claims.reduce((sum, line) => sum + line.amount, 0)} />
          </article>;
        })}
      </aside>}
      </div>
    </>}
  </main>;
}
