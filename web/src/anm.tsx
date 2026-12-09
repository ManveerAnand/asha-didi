import { useEffect, useState, type ReactNode } from "react";
import { api, workspaceId, type ClaimWithVisit, type Household, type Line } from "./api";
import { apiUrl } from "./api-base";
import { isLocalOnlyMode } from "./engine";
import { displaySpoken, formatMonthYear, getActiveLang, lookupHouseholdName, t, type StringKey } from "./i18n";
import { readCache, writeCache } from "./offline";
import { Icon, money, RateSource, shortDate, SkeletonList, Status, symptomLabel, visitTypeMeta } from "./ui";

const filterDefs: ReadonlyArray<readonly ["all" | "danger" | "pending" | "approved", StringKey]> = [
  ["all", "anmFilterAll"],
  ["danger", "anmFilterDanger"],
  ["pending", "anmFilterPending"],
  ["approved", "anmFilterApproved"],
];
type Filter = (typeof filterDefs)[number][0] | "routine";
const emptyKeys: Record<Filter, StringKey> = {
  all: "anmEmptyAll",
  danger: "anmEmptyDanger",
  pending: "anmEmptyPending",
  approved: "anmEmptyApproved",
  routine: "anmEmptyRoutine",
};
const totalDefs: ReadonlyArray<readonly [StringKey, "approved" | "awaiting_anm" | "condition_pending"]> = [
  ["anmTotalApproved", "approved"],
  ["anmTotalPending", "awaiting_anm"],
  ["anmTotalCondition", "condition_pending"],
];

function ClaimCard({ line, name, summary, updated, children }: {
  line: ClaimWithVisit; name: string; summary?: string; updated: boolean; children?: ReactNode;
}) {
  const lang = getActiveLang();
  const visit = visitTypeMeta(line.visit.visit_type);
  return <article className={`card anm-card${line.alerts.length ? " anm-card--danger" : ""}${updated ? " anm-card--updated" : ""}`}>
    <div className="anm-card-head">
      <span className="tile-icon"><Icon name={visit.icon} size={24} /></span>
      <div className="anm-card-name">
        <h3>{name}</h3>
        {line.alerts.length > 0 && <p className="clinical-flag"><Icon name="warning" size={17} /> {t("dangerTitle")}</p>}
        {summary && summary !== line.name && lang !== "hi" && <p>{summary}</p>}
      </div>
    </div>
    <div className="anm-visit">
      <span>{visit.label}</span><span>{shortDate(line.visit.visit_date)}</span>
    </div>
    {line.visit.symptoms.length > 0 && <div className="tags" aria-label={t("draftSectionSymptoms")}>
      {line.visit.symptoms.map((symptom) => <span key={symptom} className="tag tag--symptom">{symptomLabel(symptom)}</span>)}
    </div>}
    {line.alerts.length > 0 && <div className="clinical-referral">
      {line.visit.referral_made
        ? <p>{t("anmReferralRecorded")}</p>
        : line.alerts.map((alert) => <p key={alert.rule_id}>{displaySpoken(alert, lang)}</p>)}
    </div>}
    <div className="anm-card-tally">
      <div className="tags"><Status status={line.status} /></div>
      <div className="anm-card-money"><strong className="num">{money(line.amount)}</strong></div>
    </div>
    {line.note && <p className="claim-note"><strong>{t("anmQueryLabel")}</strong><br />{line.note}</p>}
    {updated && <p role="status">{t("anmQuerySent")}</p>}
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

export function Anm({ households, desktop = false }: { households: Household[]; desktop?: boolean }) {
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
    if (isLocalOnlyMode()) {
      const cached = readCache<ClaimWithVisit[]>("anm-claims");
      if (cached) {
        setLines(cached);
        setProblem("");
      } else {
        setProblem(t("anmLoadFailed"));
      }
      return;
    }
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
        setProblem(t("anmLoadFailed"));
      }
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => { void load(); }, []);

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
    } catch (err) {
      if (err instanceof Error && err.message === "unauthorized") setPinRequired(true);
      else setErrorId(id);
    } finally {
      setBusy(false);
    }
  }

  const newestFirst = [...(lines ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id);
  const routine = newestFirst.filter((line) => line.status === "awaiting_anm" && !line.alerts.length);
  const summaries = new Map(households.map((household) => [household.id, household.summary_text]));
  const visible = newestFirst.filter((line) => {
    if (filter === "danger") return !!line.alerts.length;
    if (filter === "pending") return line.status === "awaiting_anm";
    if (filter === "approved") return line.status === "approved";
    if (filter === "routine") return line.status === "awaiting_anm" && !line.alerts.length;
    return true;
  });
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
    </div> : <button type="button" className="button button--ink anm-bulk" disabled={busy} onClick={() => setBulkConfirm(true)}>
      {t("anmBulkApprove", { count: routine.length })}
    </button>)}
    {message && <p className="anm-feedback" role="status">{message}</p>}
  </>;

  function renderActions(line: ClaimWithVisit, display: string, compact = false) {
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
    return <div className={`claim-actions${compact ? " claim-actions--compact" : ""}`}>
      {!compact && <p>{t("anmActionHeading")}</p>}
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
      <div className="anm-heading-top">
        <p>{t("anmName")} · {t("villageName")}</p>
        <a className="button button--outline" href={api.claimForm()} target="_blank" rel="noreferrer">
          <Icon name="paper" size={20} /> {t("anmFormButton")}
        </a>
      </div>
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
      <div className="anm-sticky card">
        <div className="anm-totals">
          {totalDefs.map(([labelKey, status]) => <div key={status}>
            <span>{t(labelKey)}</span>
            <strong className="num">{money(lines.filter((line) => line.status === status).reduce((sum, line) => sum + line.amount, 0))}</strong>
          </div>)}
        </div>
        <RateSource />
      </div>
      <div className="anm-filters" role="group" aria-label={t("anmFiltersAria")}>
        {filterDefs.map(([value, labelKey]) => <button type="button" key={value} className="button button--outline" aria-pressed={filter === value}
          onClick={() => { setFilter(value); setEditing(null); setBulkConfirm(false); }}>{t(labelKey)}</button>)}
      </div>
      {filter !== "danger" && filter !== "approved" && routine.length > 0 && <button type="button" className="button button--outline" onClick={() => {
        setEditing(null); setBulkConfirm(false); setFilter(filter === "routine" ? "all" : "routine");
      }} aria-pressed={filter === "routine"}>{t("anmFilterRoutine", { count: routine.length })}</button>}
      {!visible.length && <div className="notice" role="status">
        <span>{t(emptyKeys[filter])}</span>
        {filter !== "all" && <button type="button" className="button button--outline" onClick={() => setFilter("all")}>{t("anmShowAll")}</button>}
      </div>}
      {!routine.length && bulkVisible && message && <p className="anm-feedback" role="status">{message}</p>}
      {groups.map(({ key, title, items, danger, collapsed, batch }) => {
        if (!items.length) return null;
        const content = !desktop ? (
          <div className="anm-cards">
            {items.map((line) => {
              const display = lookupHouseholdName(line.household_id, line.name, households, lang);
              return <ClaimCard key={line.id} line={line} name={display} updated={line.id === updatedId} summary={line.summary_text ?? summaries.get(line.household_id)}>
                {errorId === line.id && <p className="anm-feedback--problem" role="status" tabIndex={-1} ref={(node) => node?.focus({ preventScroll: true })}>{t("anmSaveFailed")}</p>}
                {renderActions(line, display)}
              </ClaimCard>;
            })}
          </div>
        ) : (
          <div className="anm-table-wrap card">
            <table className="anm-table">
              <thead>
                <tr>
                  <th scope="col">{t("anmColHome")}</th>
                  <th scope="col">{t("anmColVisit")}</th>
                  <th scope="col">{t("anmColStatus")}</th>
                  <th scope="col" className="num">{t("anmColAmount")}</th>
                  <th scope="col">{t("anmColAction")}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((line) => {
                  const display = lookupHouseholdName(line.household_id, line.name, households, lang);
                  const visit = visitTypeMeta(line.visit.visit_type);
                  return <tr key={line.id} className={line.alerts.length ? "anm-row--danger" : undefined}>
                    <td>
                      <strong>{display}</strong>
                      {line.alerts.length > 0 && <div className="clinical-flag"><Icon name="warning" size={15} /> {t("dangerTitle")}</div>}
                      {line.alerts.length > 0 && <div className="clinical-referral">
                        {line.visit.referral_made
                          ? t("anmReferralRecorded")
                          : line.alerts.map((a) => displaySpoken(a, lang)).join(" ")}
                      </div>}
                      {line.note && <div className="claim-note"><strong>{t("anmQueryLabel")}:</strong> {line.note}</div>}
                    </td>
                    <td>
                      <div>{visit.label}</div>
                      <small>{shortDate(line.visit.visit_date)}</small>
                      {line.visit.symptoms.length > 0 && <div className="tags">
                        {line.visit.symptoms.map((s) => <span key={s} className="tag tag--symptom">{symptomLabel(s)}</span>)}
                      </div>}
                    </td>
                    <td><Status status={line.status} /></td>
                    <td className="num"><strong>{money(line.amount)}</strong></td>
                    <td>
                      {errorId === line.id && <p className="anm-feedback--problem" role="status">{t("anmSaveFailed")}</p>}
                      {renderActions(line, display, true)}
                    </td>
                  </tr>;
                })}
              </tbody>
            </table>
          </div>
        );
        if (collapsed) return <details className="anm-approved card" key={`${key}-${filter}`} open={filter === "approved" || undefined}>
          <summary>{title} ({items.length})</summary>
          {content}
        </details>;
        return <section className={`anm-group${danger ? " anm-group--danger" : ""}`} key={key}>
          <h2>{title}</h2>
          {batch && batchControls}
          {content}
        </section>;
      })}
    </>}
  </main>;
}
