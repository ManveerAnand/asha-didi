import { useEffect, useRef, useState } from "react";
import { api, workspaceId } from "./api";
import type { EngineMode } from "./engine";
import { LANG_OPTIONS, t, type Lang, type StringKey } from "./i18n";
import { Icon } from "./ui";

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

export function SettingsPanel({ lang, onLang, textScale, onTextScale, engineMode, onEngineMode, onTour, tourAvailable }: {
  lang: Lang;
  onLang: (lang: Lang) => void;
  textScale: number;
  onTextScale: (scale: number) => void;
  engineMode: EngineMode;
  onEngineMode: (mode: EngineMode) => void;
  onTour: () => void;
  tourAvailable: boolean;
}) {
  const [resetState, setResetState] = useState<"idle" | "confirm" | "busy" | "failed">("idle");
  const [deleteState, setDeleteState] = useState<"idle" | "confirm" | "busy" | "failed" | "done">("idle");
  const idx = TEXT_SCALES.indexOf(textScale as (typeof TEXT_SCALES)[number]);
  const scaleIndex = idx >= 0 ? idx : 1;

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
      const res = await fetch("/api/workspace", {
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

    <section className="card settings-section" aria-labelledby="settings-engine-title">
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
    </section>

    <section className="card settings-section">
      <button type="button" className="button button--outline" disabled={!tourAvailable} onClick={onTour}>
        {t("tourReplayButton")}
      </button>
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
