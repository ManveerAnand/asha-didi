// The Supervisor (ANM) app: the claims dashboard with its own header and navigation, and no voice dock.
import { lazy, Suspense, useEffect, useState } from "react";
import { api, resetServerAwake, type Household, type TodayItem } from "./api";
import { Anm } from "./anm";
import { readRole } from "./face";
import { signedInName } from "./face-match";
import { getActiveLang, saveLang, t, type Lang } from "./i18n";
import { useLiveChanges } from "./live-sync";
import { readCache, writeCache } from "./offline";
import { SettingsPanel } from "./settings";
import { applyTextScale, Icon, readTextScale } from "./ui";
import { Sheet } from "./visit";

const SupervisorTour = lazy(() => import("./supervisor-tour").then((m) => ({ default: m.SupervisorTour })));
const TOUR_KEY = "asha-didi:supervisor-tour-seen";
const seenTour = () => { try { return localStorage.getItem(TOUR_KEY) === "1"; } catch { return true; } };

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

  useEffect(() => {
    api.households().then((data) => { setHouseholds(data); writeCache("households", data); }).catch(() => {});
    api.today().then((data) => setToday(data.items)).catch(() => {});
  }, [version]);

  return <div className="app app--anm">
    <header className="app-header supervisor-header">
      <a className="brand" href="#/">
        <img src="/icons/favicon.svg" width="36" height="36" alt="" />
        <span>{t("appName")}</span>
      </a>
      <span className="supervisor-user">{t("faceUserName", { name: signedInName("supervisor") ?? t("profileSupervisor") })}</span>
      <nav className="supervisor-nav" aria-label={t("navViewLabel")}>
        <a href="#/anm" aria-current="page">{t("supervisorClaims")}</a>
        <a href={api.claimForm()} target="_blank" rel="noreferrer" data-tour="claim-form">{t("anmFormButton")}</a>
      </nav>
      <button className="header-icon-btn" type="button" aria-label={t("settingsLabel")} onClick={() => setSettings(true)}>
        <Icon name="settings" size={22} />
      </button>
    </header>
    <Anm key={tourRun} households={households} today={today} reloadKey={version} onReady={setReady} onApproved={() => setApproved(true)} />
    {tour && ready && <Suspense fallback={null}><SupervisorTour approved={approved} onClose={() => setTour(false)} /></Suspense>}
    {settings && <Sheet title={t("settingsTitle")} onClose={() => setSettings(false)}>
      <SettingsPanel lang={lang} onLang={chooseLang} textScale={textScale}
        onTextScale={(next) => { applyTextScale(next); setTextScale(next); }}
        onServerChanged={() => { resetServerAwake(); setVersion((v) => v + 1); }}
        onTour={replayTour} tourAvailable={ready} />
    </Sheet>}
  </div>;
}
