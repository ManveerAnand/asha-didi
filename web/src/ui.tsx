import { useEffect, useRef, useState, type ReactNode } from "react";
import type { ClaimCode, ClaimStatus, Service, Symptom, VisitType } from "./api";
import {
  claimLabelText, formatShortDate, getActiveLang, serviceLabelText,
  statusLabelText, symptomLabelText, t, visitTypeLabel,
} from "./i18n";

const textScaleKey = "asha-didi:text-scale";
export const readTextScale = () => {
  try {
    const raw = Number(localStorage.getItem(textScaleKey));
    if (raw === 0.9 || raw === 1 || raw === 1.15 || raw === 1.3) return raw;
  } catch { /* ignore */ }
  return 1;
};
export const applyTextScale = (scale: number) => {
  try { localStorage.setItem(textScaleKey, String(scale)); } catch { /* ignore */ }
  document.documentElement.style.setProperty("--user-text-scale", String(scale));
};

const iconPaths = {
  keyboard: "M3 6h18v12H3z M6.5 9.5h.01 M10 9.5h.01 M14 9.5h.01 M17.5 9.5h.01 M6.5 13h.01 M10 13h.01 M14 13h.01 M17.5 13h.01 M8 15.5h8",
  sample: "M4 5h16v14H4z M10 8.5l5 3.5-5 3.5z",
  retry: "M20 7v5h-5 M20 12a8 8 0 1 0-2.1 5.4",
  mic: "M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z M5 11v1a7 7 0 0 0 14 0v-1 M12 19v3 M9 22h6",
  stop: "M6 6h12v12H6z",
  back: "m12 5-7 7 7 7 M5 12h14",
  arrow: "M5 12h14 m-6-6 6 6-6 6",
  close: "m6 6 12 12 M18 6 6 18",
  calendar: "M4 6h16v15H4z M7 3v6 M17 3v6 M4 11h16",
  purse: "M20 8V5H6a3 3 0 0 0 0 6h15v9H6a3 3 0 0 1-3-3V8 M21 14h-5v3h5",
  anc: "M20.9 4.8a5.5 5.5 0 0 0-8 0l-.9.9-.9-.9a5.5 5.5 0 0 0-8 7.6L12 21l8.9-8.6a5.5 5.5 0 0 0 0-7.6Z M7 12h3l1.6-3 2 5 1.4-2h2",
  child: "M3 12a9 9 0 0 0 18 0 M4 12a8 8 0 1 1 16 0 M3 11a1.5 1.5 0 0 0 0 3m18-3a1.5 1.5 0 0 1 0 3 M9 12h.01 M15 12h.01 M10 16q2 2 4 0 M13 4q2 4-2 4",
  vaccine: "m18 2 4 4 M17 7l3-3 M12 5l7 7 M15 8l-9 9 1 1 1 1 9-9 M6 18l-4 4 M10 13l2 2 M12 11l2 2",
  family: "M10 7a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z M20.5 8.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z M2 20v-2a5 5 0 0 1 10 0v2 M15 20v-2a4 4 0 0 1 7 0v2",
  home: "m3 10 9-7 9 7 M5 9v12h14V9 M10 21v-6h4v6",
  check: "m5 12 4 4L19 6",
  edit: "m15 5 4 4 M4 20l4-1L20 7a2.8 2.8 0 0 0-4-4L4 15Z",
  speaker: "M3 9h4l5-4v14l-5-4H3z M16 9a4 4 0 0 1 0 6 M19 6a8 8 0 0 1 0 12",
  mute: "M3 9h4l5-4v14l-5-4H3z M16 9l5 6 M21 9l-5 6",
  micOff: "M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z M5 11v1a7 7 0 0 0 14 0v-1 M12 19v3 M9 22h6 M3 3l18 18",
  warning: "M10.5 4.5a1.7 1.7 0 0 1 3 0L22 19H2z M12 9v4 M12 16h.01",
  offline: "m3 3 18 18 M8 15a6 6 0 0 1 7-1 M5 12l2-2 M11 8a10 10 0 0 1 8 4 M3 8a15 15 0 0 1 18 0 M11.5 19h1",
  paper: "M5 3h10l4 4v14H5z M14 3v5h5 M8 12h8 M8 16h8",
  copy: "M8 8h12v13H8z M16 8V3H4v13h4",
  settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3h.1a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z",
  phone: "M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.2a2 2 0 0 1 2.1-.5c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2Z",
  undo: "M3 7v6h6 M3 13a9 9 0 1 0 2.6-6.4L3 9",
  bell: "M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9 M10.3 21a1.9 1.9 0 0 0 3.4 0",
  shield: "M12 3 4 7v5c0 5 3.4 9.7 8 11 4.6-1.3 8-6 8-11V7l-8-4Z",
  lock: "M5 11h14v10H5z M8 11V7a4 4 0 0 1 8 0v4 M12 15v2",
  globe: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Z M2 12h20 M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10Z",
} as const;

export type IconName = keyof typeof iconPaths;

export function Icon({ name, size = 24 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d={iconPaths[name]} />
  </svg>;
}

const visitTypeIcons: Record<VisitType, IconName> = {
  ANC: "anc",
  HBNC: "child",
  IMMUNISATION: "vaccine",
  FP_REFERRAL: "family",
  OTHER: "home",
};

export function visitTypeMeta(type: VisitType): { label: string; icon: IconName } {
  return { label: visitTypeLabel(type), icon: visitTypeIcons[type] };
}

export const visitTypeList: VisitType[] = ["ANC", "HBNC", "IMMUNISATION", "FP_REFERRAL", "OTHER"];

export const claimLabel = (code: string) => claimLabelText(code);
export const statusLabel = (status: ClaimStatus) => statusLabelText(status);
export const symptomLabel = (symptom: Symptom) => symptomLabelText(symptom);
export const serviceLabel = (service: Service) => serviceLabelText(service);

export const symptomGroups: Partial<Record<VisitType, Symptom[]>> = {
  ANC: ["swelling", "headache", "blurred_vision", "bleeding", "fits", "high_fever", "severe_abdominal_pain", "reduced_fetal_movement", "high_bp",
    "low_bp", "severe_anaemia", "breathlessness", "persistent_vomiting", "water_leaking"],
  HBNC: ["fever", "not_feeding", "low_feeding", "low_urine", "fast_breathing", "chest_indrawing", "cold_body", "jaundice",
    "lethargy", "umbilical_infection", "very_low_weight", "excess_pads", "foul_discharge", "maternal_fever",
    "heavy_bleeding", "breathlessness", "persistent_vomiting", "baby_fits", "weak_cry", "baby_bleeding", "cord_bleeding", "many_pustules", "eye_pus"],
};
symptomGroups.IMMUNISATION = symptomGroups.HBNC;

export const money = (amount: number) => `₹${amount.toLocaleString("en-IN")}`;
/** Counts to `value`, from wherever it was last. Instant with reduced motion. */
export function useCountUp(value: number, ms = 900) {
  const [shown, setShown] = useState(0);
  const current = useRef(0);
  useEffect(() => {
    const from = current.current;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const start = performance.now();
    let frame = requestAnimationFrame(function tick(now) {
      const left = still ? 0 : Math.max(0, 1 - (now - start) / ms);
      current.current = Math.round(value - (value - from) * left ** 3);
      setShown(current.current);
      if (left) frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  }, [value, ms]);
  return shown;
}

export const shortDate = (date: string) => formatShortDate(date, getActiveLang());

export function RateSource() {
  return <small className="sample-rate">{t("rateVersion")}</small>;
}

export function Notice({ children, onRetry }: { children: ReactNode; onRetry?: () => void }) {
  return <div className="notice" role="status">
    <span>{children}</span>
    {onRetry && <button type="button" className="text-button" onClick={onRetry}>{t("retry")}</button>}
  </div>;
}

export function Status({ status }: { status: ClaimStatus }) {
  return <span className={`status status--${status}`}>
    <span className="status-dot" aria-hidden="true" />
    {statusLabel(status)}
  </span>;
}

export function SkeletonList({ rows = 3 }: { rows?: number }) {
  return <div className="skeleton-list" aria-hidden="true">
    {Array.from({ length: rows }, (_, i) => (
      <div key={i} className="skeleton-card">
        <span className="skeleton-circle" />
        <div className="skeleton-lines">
          <span className="skeleton-line skeleton-line--title" />
          <span className="skeleton-line skeleton-line--sub" />
        </div>
      </div>
    ))}
  </div>;
}
