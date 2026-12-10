import { useEffect, useRef, useState } from "react";
import { api, workspaceId } from "./api";
import {
  apiUrl, checkServerHealth, getApiBaseUrl, hasCustomApiBaseUrl, isNativeApp, normalizeBaseUrl, setCustomApiBaseUrl,
} from "./api-base";
import type { EngineMode } from "./engine";
import { switchUser } from "./face";
import { forgetFaces } from "./face-match";
import { LANG_OPTIONS, t, type Lang, type StringKey } from "./i18n";
import { Icon } from "./ui";
import {
  checkNativeSpeech, openOfflineHindiPackSettings, type OfflineSpeechAvailability,
} from "./voice/native-speech";

const ENGINE_OPTIONS: readonly { mode: EngineMode; labelKey: StringKey; hintKey: StringKey }[] = [
  { mode: "auto", labelKey: "engineModeAuto", hintKey: "engineModeAutoHint" },
  { mode: "online", labelKey: "engineModeOnline", hintKey: "engineModeOnlineHint" },
  { mode: "local", labelKey: "engineModeLocal", hintKey: "engineModeLocalHint" },
];

export const APP_VERSION = "0.1.0";
export const TEXT_SCALES = [0.9, 1, 1.15, 1.3] as const;

export function LanguagePicker({ current, onSelect }: { current: Lang; onSelect: (lang: Lang) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const el = dialog.current;
    el?.showModal();
    heading.current?.focus({ preventScroll: true });
    return () => el?.close();
  }, []);

  return <dialog className="lang-picker-dialog" ref={dialog} aria-labelledby="lang-picker-title"
    onCancel={(e) => { e.preventDefault(); onSelect(current); }}>
    <div className="lang-picker-card stack">
      <div className="lang-picker-brand">
        <img src="/icons/favicon.svg" width="44" height="44" alt="" />
        <h1 id="lang-picker-title" ref={heading} tabIndex={-1}>{t("langPickerTitle")}</h1>
      </div>
      <div className="lang-picker-options" role="group" aria-label={t("langSectionTitle")}>
        {LANG_OPTIONS.map((opt) => (
          <button key={opt.code} type="button"
            className={`lang-option${opt.code === current ? " lang-option--active" : ""}`}
            lang={opt.htmlLang}
            aria-pressed={opt.code === current}
            onClick={() => onSelect(opt.code)}>
            <strong>{opt.name}</strong>
            <span>{opt.sub}</span>
          </button>
        ))}
      </div>
      <p className="lang-picker-hint">{t("langPickerHint")}</p>
      <p className="lang-picker-privacy"><Icon name="shield" size={16} /> {t("privacyBody")}</p>
    </div>
  </dialog>;
}

export function MicRationaleDialog({ onAllow, onUseForm }: {
  onAllow: () => void;
  onUseForm: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const el = dialog.current;
    el?.showModal();
    heading.current?.focus({ preventScroll: true });
    return () => el?.close();
  }, []);

  return <dialog className="lang-picker-dialog" ref={dialog} aria-labelledby="mic-rationale-title"
    onCancel={(e) => { e.preventDefault(); onUseForm(); }}>
    <div className="lang-picker-card stack">
      <div className="lang-picker-brand">
        <Icon name="mic" size={32} />
        <h2 id="mic-rationale-title" ref={heading} tabIndex={-1}>{t("micRationaleTitle")}</h2>
      </div>
      <p className="settings-privacy-body">{t("micRationaleBody")}</p>
      <div className="stack">
        <button type="button" className="button button--gold" onClick={onAllow}>
          <Icon name="mic" size={20} /> {t("micRationaleAllow")}
        </button>
        <button type="button" className="button button--outline" onClick={onUseForm}>
          {t("micRationaleUseForm")}
        </button>
      </div>
    </div>
  </dialog>;
}

export function SettingsPanel({ lang, onLang, textScale, onTextScale, engineMode, onEngineMode, onServerChanged, onTour, tourAvailable }: {
  lang: Lang;
  onLang: (lang: Lang) => void;
  textScale: number;
  onTextScale: (scale: number) => void;
  engineMode?: EngineMode; // the voice engine and the tour belong to the ASHA app only
  onEngineMode?: (mode: EngineMode) => void;
  onServerChanged?: () => void;
  onTour?: () => void;
  tourAvailable?: boolean;
}) {
  const [resetState, setResetState] = useState<"idle" | "confirm" | "busy" | "failed">("idle");
  const [deleteState, setDeleteState] = useState<"idle" | "confirm" | "busy" | "failed" | "done">("idle");
  const native = isNativeApp();
  const [speechInfo, setSpeechInfo] = useState<OfflineSpeechAvailability | null>(null);
  const [packFeedback, setPackFeedback] = useState(false);
  const [faceState, setFaceState] = useState<"idle" | "done" | "failed">("idle");
  const [serverInput, setServerInput] = useState(() => (native ? getApiBaseUrl() : ""));
  const [serverStatus, setServerStatus] = useState<"idle" | "checking" | "saved" | "invalid" | "unreachable">("idle");
  const [hasCustomServer, setHasCustomServer] = useState(() => (native ? hasCustomApiBaseUrl() : false));
  const resolvedPreview = normalizeBaseUrl(serverInput);
  const showResolvedPreview = Boolean(resolvedPreview && resolvedPreview !== serverInput.trim().replace(/\/+$/, ""));
  const idx = TEXT_SCALES.indexOf(textScale as (typeof TEXT_SCALES)[number]);
  const scaleIndex = idx >= 0 ? idx : 1;

  useEffect(() => {
    if (!native) return;
    let active = true;
    void checkNativeSpeech().then((info) => {
      if (active) setSpeechInfo(info);
    });
    return () => { active = false; };
  }, [native]);

  async function doOpenOfflinePack() {
    const res = await openOfflineHindiPackSettings({ triggerDownload: true });
    if (res.opened || res.triggeredDownload) setPackFeedback(true);
  }

  async function doSaveServer() {
    const normalized = normalizeBaseUrl(serverInput);
    if (!normalized) {
      setServerStatus("invalid");
      return;
    }
    setServerStatus("checking");
    const health = await checkServerHealth(normalized);
    if (!health.ok) {
      setServerStatus("unreachable");
      return;
    }
    const next = setCustomApiBaseUrl(normalized);
    setServerInput(next);
    setHasCustomServer(hasCustomApiBaseUrl());
    setServerStatus("saved");
    onServerChanged?.();
  }

  function doResetServer() {
    const next = setCustomApiBaseUrl("");
    setServerInput(next);
    setHasCustomServer(false);
    setServerStatus("saved");
    onServerChanged?.();
  }

  async function doReset() {
    setResetState("busy");
    try {
      await api.resetWorkspace();
      location.reload();
    } catch {
      setResetState("failed");
    }
  }

  async function doDelete() {
    setDeleteState("busy");
    try {
      const res = await fetch(apiUrl("/api/workspace"), {
        method: "DELETE",
        headers: { "X-Demo-Workspace": workspaceId },
      });
      if (!res.ok && res.status !== 404 && res.status !== 405) throw new Error("delete failed");
      try { localStorage.clear(); } catch { /* ignore */ }
      try { sessionStorage.clear(); } catch { /* ignore */ }
      setDeleteState("done");
      window.setTimeout(() => location.reload(), 800);
    } catch {
      setDeleteState("failed");
    }
  }

  return <div className="stack settings-panel">
    <section className="card settings-section" aria-labelledby="settings-lang-title">
      <h3 id="settings-lang-title"><Icon name="globe" size={20} /> {t("langSectionTitle")}</h3>
      <div className="settings-lang-grid" role="group" aria-label={t("langSectionTitle")}>
        {LANG_OPTIONS.map((opt) => (
          <button key={opt.code} type="button"
            className={`button ${opt.code === lang ? "button--ink" : "button--outline"}`}
            lang={opt.htmlLang}
            aria-pressed={opt.code === lang}
            onClick={() => onLang(opt.code)}>
            {opt.name}
          </button>
        ))}
      </div>
    </section>

    <section className="card settings-section" aria-labelledby="settings-text-title">
      <h3 id="settings-text-title">{t("textSizeTitle")}</h3>
      <div className="text-scale-controls">
        <button type="button" className="button button--outline"
          disabled={scaleIndex <= 0}
          aria-label={t("textSizeDecreaseAria")}
          onClick={() => onTextScale(TEXT_SCALES[Math.max(0, scaleIndex - 1)])}>
          {t("textSizeSmaller")}
        </button>
        <span className="text-scale-value" role="status">{Math.round(textScale * 100)}%</span>
        <button type="button" className="button button--outline"
          disabled={scaleIndex >= TEXT_SCALES.length - 1}
          aria-label={t("textSizeIncreaseAria")}
          onClick={() => onTextScale(TEXT_SCALES[Math.min(TEXT_SCALES.length - 1, scaleIndex + 1)])}>
          {t("textSizeLarger")}
        </button>
      </div>
    </section>

    {onEngineMode && <section className="card settings-section" aria-labelledby="settings-engine-title">
      <h3 id="settings-engine-title">{t("engineSectionTitle")}</h3>
      <div className="settings-lang-grid" role="group" aria-label={t("engineSectionTitle")}>
        {ENGINE_OPTIONS.map((opt) => (
          <button key={opt.mode} type="button"
            data-engine-mode={opt.mode}
            className={`button ${opt.mode === engineMode ? "button--ink" : "button--outline"}`}
            aria-pressed={opt.mode === engineMode}
            onClick={() => onEngineMode(opt.mode)}>
            {t(opt.labelKey)}
          </button>
        ))}
      </div>
      <p className="settings-privacy-body">
        {t(ENGINE_OPTIONS.find((opt) => opt.mode === engineMode)?.hintKey ?? "engineModeAutoHint")}
      </p>
    </section>}

    {native && onEngineMode && <section className="card settings-section" aria-labelledby="settings-offline-pack-title">
      <h3 id="settings-offline-pack-title"><Icon name="mic" size={20} /> {t("nativeOfflinePackTitle")}</h3>
      <p className="settings-privacy-body">
        {speechInfo?.hindiInstalled ? t("nativeOfflinePackReady") : t("nativeOfflinePackMissing")}
      </p>
      <button type="button" className="button button--outline" onClick={() => void doOpenOfflinePack()}>
        {t("nativeOfflinePackButton")}
      </button>
      {packFeedback && <p className="anm-feedback" role="status">{t("nativeOfflinePackOpened")}</p>}
    </section>}

    {native && <section className="card settings-section" aria-labelledby="settings-server-title">
      <h3 id="settings-server-title"><Icon name="globe" size={20} /> {t("nativeServerTitle")}</h3>
      <p className="settings-privacy-body">{t("nativeServerHint")}</p>
      <input type="text" inputMode="url" autoCapitalize="none" autoCorrect="off" spellCheck={false} className="text-input"
        aria-label={t("nativeServerTitle")}
        placeholder={t("nativeServerPlaceholder")}
        value={serverInput}
        onChange={(e) => { setServerInput(e.target.value); setServerStatus("idle"); }} />
      {showResolvedPreview && <p className="settings-privacy-body" role="status">{t("nativeServerResolved", { url: resolvedPreview })}</p>}
      <div className="answer-actions">
        <button type="button" className="button button--ink" disabled={serverStatus === "checking"} onClick={() => void doSaveServer()}>
          {serverStatus === "checking" ? t("nativeServerChecking") : t("nativeServerSave")}
        </button>
        {hasCustomServer && <button type="button" className="button button--outline" disabled={serverStatus === "checking"} onClick={doResetServer}>
          {t("nativeServerReset")}
        </button>}
      </div>
      {serverStatus === "saved" && <p className="anm-feedback" role="status">{t("nativeServerSaved")}</p>}
      {serverStatus === "invalid" && <p className="anm-feedback" role="status">{t("nativeServerInvalid")}</p>}
      {serverStatus === "unreachable" && <p className="anm-feedback" role="status">{t("nativeServerUnreachable")}</p>}
    </section>}

    <section className="card settings-section">
      <button type="button" className="button button--outline" onClick={switchUser}>
        {t("switchUserButton")}
      </button>
      <button type="button" className="button button--outline"
        onClick={() => void forgetFaces().then(() => setFaceState("done"), () => setFaceState("failed"))}>
        {t("faceForget")}
      </button>
      {faceState !== "idle" && <p className="anm-feedback" role="status">{t(faceState === "done" ? "faceForgotten" : "resetDemoFailed")}</p>}
      {onTour && <button type="button" className="button button--outline" disabled={!tourAvailable} onClick={onTour}>
        {t("tourReplayButton")}
      </button>}
      <div className="settings-reset">
        {resetState === "idle" ? (
          <button type="button" className="button button--outline" onClick={() => setResetState("confirm")}>
            <Icon name="retry" size={20} /> {t("resetDemoButton")}
          </button>
        ) : (
          <div className="settings-reset-confirm stack" role="region" aria-label={t("resetDemoButton")}>
            <p>{resetState === "failed" ? t("resetDemoFailed") : t("resetDemoConfirm")}</p>
            <div className="answer-actions">
              <button type="button" className="button button--ink" disabled={resetState === "busy"} onClick={() => void doReset()}>
                {resetState === "busy" ? t("resetDemoBusy") : t("resetDemoYes")}
              </button>
              <button type="button" className="button button--outline" disabled={resetState === "busy"} onClick={() => setResetState("idle")}>
                {t("resetDemoNo")}
              </button>
            </div>
          </div>
        )}
      </div>
    </section>

    <section className="card settings-section" aria-labelledby="settings-privacy-title">
      <h3 id="settings-privacy-title"><Icon name="shield" size={20} /> {t("privacyTitle")}</h3>
      <p className="settings-privacy-body">{t("privacyBody")}</p>
      {deleteState === "idle" ? (
        <button type="button" className="button button--outline" onClick={() => setDeleteState("confirm")}>
          {t("deleteDataButton")}
        </button>
      ) : deleteState === "done" ? (
        <p className="anm-feedback" role="status">{t("deleteDataDone")}</p>
      ) : (
        <div className="stack" role="region" aria-label={t("deleteDataButton")}>
          <p>{deleteState === "failed" ? t("resetDemoFailed") : t("deleteDataConfirm")}</p>
          <div className="answer-actions">
            <button type="button" className="button button--danger-call" disabled={deleteState === "busy"} onClick={() => void doDelete()}>
              {deleteState === "busy" ? t("resetDemoBusy") : t("deleteDataYes")}
            </button>
            <button type="button" className="button button--outline" disabled={deleteState === "busy"} onClick={() => setDeleteState("idle")}>
              {t("resetDemoNo")}
            </button>
          </div>
        </div>
      )}
      <p className="settings-version">{t("aboutVersion", { version: APP_VERSION })}</p>
    </section>
  </div>;
}
