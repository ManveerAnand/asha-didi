// The Supervisor (ANM) app: the claims dashboard with its own header and navigation, and no voice dock.
import { useEffect, useState } from "react";
import { api, resetServerAwake, type Household } from "./api";
import { Anm } from "./anm";
import { signedInName } from "./face-match";
import { getActiveLang, readSavedLang, saveLang, t, type Lang } from "./i18n";
import { readCache, writeCache } from "./offline";
import { LanguagePicker, SettingsPanel } from "./settings";
import { applyTextScale, Icon, readTextScale } from "./ui";
import { Sheet } from "./visit";

const desktopQuery = "(min-width: 1024px)";

export function Supervisor() {
  const [lang, setLang] = useState<Lang>(getActiveLang);
  const [showLangPicker, setShowLangPicker] = useState(() => !readSavedLang());
  const [textScale, setTextScale] = useState(readTextScale);
  const [desktop, setDesktop] = useState(() => window.matchMedia(desktopQuery).matches);
  const [households, setHouseholds] = useState(() => readCache<Household[]>("households") ?? []);
  const [version, setVersion] = useState(0);
  const [settings, setSettings] = useState(false);

  function chooseLang(next: Lang) {
    saveLang(next);
    setLang(next);
    setShowLangPicker(false);
  }

  useEffect(() => {
    const query = window.matchMedia(desktopQuery);
    const resize = () => setDesktop(query.matches);
    const reconnect = () => setVersion((v) => v + 1);
    query.addEventListener("change", resize);
    window.addEventListener("online", reconnect);
    return () => {
      query.removeEventListener("change", resize);
      window.removeEventListener("online", reconnect);
    };
  }, []);

  useEffect(() => {
    api.households().then((data) => { setHouseholds(data); writeCache("households", data); }).catch(() => {});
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
        <a href={api.claimForm()} target="_blank" rel="noreferrer">{t("anmFormButton")}</a>
      </nav>
      <button className="header-icon-btn" type="button" aria-label={t("settingsLabel")} onClick={() => setSettings(true)}>
        <Icon name="settings" size={22} />
      </button>
    </header>
    <Anm households={households} desktop={desktop} reloadKey={version} />
    {settings && <Sheet title={t("settingsTitle")} onClose={() => setSettings(false)}>
      <SettingsPanel lang={lang} onLang={chooseLang} textScale={textScale}
        onTextScale={(next) => { applyTextScale(next); setTextScale(next); }}
        onServerChanged={() => { resetServerAwake(); setVersion((v) => v + 1); }} />
    </Sheet>}
    {showLangPicker && <LanguagePicker current={lang} onSelect={chooseLang} />}
  </div>;
}
