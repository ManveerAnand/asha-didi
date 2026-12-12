// The Supervisor (ANM) app: the claims dashboard with its own header and navigation, and no voice dock.
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { api, resetServerAwake, workspaceId, type Household, type TodayItem } from "./api";
import { apiUrl } from "./api-base";
import { Anm, fetchSector, setAnmWorkspace, type SectorAsha } from "./anm";
import { readRole } from "./face";
import { signedInName } from "./face-match";
import { getActiveLang, saveLang, t, type Lang } from "./i18n";
import { useLiveChanges } from "./live-sync";
import { readCache, writeCache } from "./offline";
import { SettingsPanel } from "./settings";
import { applyTextScale, Icon, money, readTextScale } from "./ui";
import { Sheet } from "./visit";

const SupervisorTour = lazy(() => import("./supervisor-tour").then((m) => ({ default: m.SupervisorTour })));
const TOUR_KEY = "asha-didi:supervisor-tour-seen";
const seenTour = () => { try { return localStorage.getItem(TOUR_KEY) === "1"; } catch { return true; } };
const SECTOR_POLL_MS = 5_000;

/** Another ASHA's register, read the way the board reads it: through her workspace. */
async function readFor<T>(ws: string, path: string): Promise<T> {
  const res = await fetch(apiUrl(`/api${path}`), { cache: "no-store", headers: { "X-Demo-Workspace": ws } });
  if (!res.ok) throw new Error("server");
  return res.json();
}

/** One card per ASHA in her sector: what waits on the supervisor in each village. Picking one opens her board. */
function AshaStrip({ ashas, selected, onSelect }: { ashas: SectorAsha[]; selected: string; onSelect: (ws: string) => void }) {
  return <section className="asha-strip" aria-label={t("supSectorAria", { count: ashas.length })}>
    <h2>{t("supSectorAria", { count: ashas.length })}</h2>
    <div className="asha-strip-row">
      {ashas.map((asha) => <button type="button" key={asha.ws} aria-pressed={asha.ws === selected}
        className={`asha-chip${asha.danger ? " asha-chip--danger" : ""}`} onClick={() => onSelect(asha.ws)}>
        <span className="asha-chip-name">{asha.name}</span>
        <span className="asha-chip-village">{asha.village}</span>
        <span className="asha-chip-facts">
          {asha.pending_count > 0 && <span className="asha-chip-pending num">{t("supAshaPending", { amount: money(asha.pending) })}</span>}
          {asha.danger > 0 && <span className="asha-chip-alert"><Icon name="warning" size={14} />{t("supAshaDanger", { count: asha.danger })}</span>}
          {asha.unread > 0 && <span className="asha-chip-unread">{t("supAshaUnread", { count: asha.unread })}</span>}
        </span>
      </button>)}
    </div>
  </section>;
}

export function Supervisor() {
  const [lang, setLang] = useState<Lang>(getActiveLang);
  const [textScale, setTextScale] = useState(readTextScale);
  const [today, setToday] = useState<TodayItem[]>(() => readCache<{ items: TodayItem[] }>("today")?.items ?? []);
  const [households, setHouseholds] = useState(() => readCache<Household[]>("households") ?? []);
  const [version, setVersion] = useState(0);
  const [settings, setSettings] = useState(false);
  // Shown once to a signed-in supervisor (the #/anm link needs a supervisor face, so that is everyone here).
  const [tour, setTour] = useState(() => readRole() === "supervisor" && !seenTour());
  const [tourRun, setTourRun] = useState(0);
  const [ready, setReady] = useState(false);
  const [approved, setApproved] = useState(false);
  const [ashas, setAshas] = useState<SectorAsha[]>([]);
  const [selected, setSelected] = useState(workspaceId);
  const sectorVersion = useRef("");
  setAnmWorkspace(selected); // before <Anm> renders: every board request goes to the chosen ASHA
  // A save on the phone reloads the claims here within seconds.
  useLiveChanges(() => setVersion((v) => v + 1));

  function chooseLang(next: Lang) {
    saveLang(next);
    setLang(next);
  }

  useEffect(() => {
    if (tour && ready) try { localStorage.setItem(TOUR_KEY, "1"); } catch { /* storage unavailable */ }
  }, [tour, ready]);

  function replayTour() {
    setSettings(false);
    setApproved(false);
    setTourRun((run) => run + 1); // a fresh board: the "all" filter, no open form
    setTour(true);
  }

  useEffect(() => {
    const reconnect = () => setVersion((v) => v + 1);
    window.addEventListener("online", reconnect);
    return () => window.removeEventListener("online", reconnect);
  }, []);

  // A save on any of her ASHAs' phones changes the sector's version; the open board then reloads.
  useEffect(() => {
    let stop = false;
    const poll = () => fetchSector().then((sector) => {
      if (stop) return;
      setAshas(sector.ashas);
      if (sectorVersion.current && sectorVersion.current !== sector.version) setVersion((v) => v + 1);
      sectorVersion.current = sector.version;
    }).catch(() => {});
    void poll();
    const timer = window.setInterval(poll, SECTOR_POLL_MS);
    return () => { stop = true; window.clearInterval(timer); };
  }, []);

  useEffect(() => {
    if (selected === workspaceId) {
      api.households().then((data) => { setHouseholds(data); writeCache("households", data); }).catch(() => {});
      api.today().then((data) => setToday(data.items)).catch(() => {});
      return;
    }
    readFor<Household[]>(selected, "/households").then(setHouseholds).catch(() => {});
    readFor<{ items: TodayItem[] }>(selected, "/today").then((data) => setToday(data.items)).catch(() => {});
  }, [version, selected]);

  function chooseAsha(ws: string) {
    if (ws === selected) return;
    setHouseholds([]);
    setToday([]);
    setSelected(ws);
  }

  return <div className="app app--anm">
    <header className="app-header supervisor-header">
      <a className="brand" href="#/">
        <img src="/icons/favicon.svg" width="36" height="36" alt="" />
        <span>{t("appName")}</span>
      </a>
      <span className="supervisor-user">{t("faceUserName", { name: signedInName("supervisor") ?? t("profileSupervisor") })}</span>
      <nav className="supervisor-nav" aria-label={t("navViewLabel")}>
        <a href={selected === workspaceId ? api.claimForm() : apiUrl(`/api/claim-form?ws=${selected}`)} target="_blank" rel="noreferrer" data-tour="claim-form">{t("anmFormButton")}</a>
      </nav>
      <button className="header-icon-btn" type="button" aria-label={t("settingsLabel")} onClick={() => setSettings(true)}>
        <Icon name="settings" size={22} />
      </button>
    </header>
    {ashas.length > 1 && <AshaStrip ashas={ashas} selected={selected} onSelect={chooseAsha} />}
    <Anm key={`${tourRun}-${selected}`} asha={ashas.length > 1 ? ashas.find((asha) => asha.ws === selected) : undefined} households={households} today={today} reloadKey={version} onReady={setReady} onApproved={() => setApproved(true)} />
    {tour && ready && <Suspense fallback={null}><SupervisorTour approved={approved} onClose={() => setTour(false)} /></Suspense>}
    {settings && <Sheet title={t("settingsTitle")} onClose={() => setSettings(false)}>
      <SettingsPanel lang={lang} onLang={chooseLang} textScale={textScale}
        onTextScale={(next) => { applyTextScale(next); setTextScale(next); }}
        onServerChanged={() => { resetServerAwake(); setVersion((v) => v + 1); }}
        onTour={replayTour} tourAvailable={ready} />
    </Sheet>}
  </div>;
}
