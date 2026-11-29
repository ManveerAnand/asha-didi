import { useEffect, useRef, useState, type ReactNode } from "react";
import type { ClaimCode, ClaimStatus, Service, Symptom, VisitType } from "./api";

const iconPaths = {
  keyboard: "M3 6h18v12H3z M6.5 9.5h.01 M10 9.5h.01 M14 9.5h.01 M17.5 9.5h.01 M6.5 13h.01 M10 13h.01 M14 13h.01 M17.5 13h.01 M8 15.5h8",
  sample: "M4 5h16v14H4z M10 8.5l5 3.5-5 3.5z",
  retry: "M20 7v5h-5 M20 12a8 8 0 1 0-2.1 5.4",
  mic: "M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z M5 11v1a7 7 0 0 0 14 0v-1 M12 19v3 M9 22h6",
  stop: "M6 6h12v12H6z",
  back: "m12 5-7 7 7 7 M5 12h14",
  arrow: "M5 12h14 m-6-6 6 6-6 6",
  close: "m6 6 12 12 M18 6 6 18",
  calendar: "M4 6h16v15H4z M7 3v6 M17 3v6 M4 11h16 m4 4h2 m2 0h2",
  purse: "M20 8V5H6a3 3 0 0 0 0 6h15v9H6a3 3 0 0 1-3-3V8 M21 14h-5v3h5",
  anc: "M20.9 4.8a5.5 5.5 0 0 0-8 0l-.9.9-.9-.9a5.5 5.5 0 0 0-8 7.6L12 21l8.9-8.6a5.5 5.5 0 0 0 0-7.6Z M7 12h3l1.6-3 2 5 1.4-2h2",
  child: "M3 12a9 9 0 0 0 18 0 M4 12a8 8 0 1 1 16 0 M3 11a1.5 1.5 0 0 0 0 3m18-3a1.5 1.5 0 0 1 0 3 M9 12h.01 M15 12h.01 M10 16q2 2 4 0 M13 4q2 4-2 4",
  vaccine: "m18 2 4 4 M17 7l3-3 M12 5l7 7 M15 8l-9 9 1 1 1 1 9-9 M6 18l-4 4 M10 13l2 2 M12 11l2 2",
  family: "M10 7a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z M20.5 8.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z M2 20v-2a5 5 0 0 1 10 0v2 M15 20v-2a4 4 0 0 1 7 0v2",
  home: "m3 10 9-7 9 7 M5 9v12h14V9 M10 21v-6h4v6",
  check: "m5 12 4 4L19 6",
  edit: "m15 5 4 4 M4 20l4-1L20 7a2.8 2.8 0 0 0-4-4L4 15Z",
  speaker: "M3 9h4l5-4v14l-5-4H3z M16 9a4 4 0 0 1 0 6 M19 6a8 8 0 0 1 0 12",
  warning: "M10.5 4.5a1.7 1.7 0 0 1 3 0L22 19H2z M12 9v4 M12 16h.01",
  offline: "m3 3 18 18 M8 15a6 6 0 0 1 7-1 M5 12l2-2 M11 8a10 10 0 0 1 8 4 M3 8a15 15 0 0 1 18 0 M11.5 19h1",
  paper: "M5 3h10l4 4v14H5z M14 3v5h5 M8 12h8 M8 16h8",
  copy: "M8 8h12v13H8z M16 8V3H4v13h4",
  sun: "M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l1.5 1.5 M17.5 17.5 19 19 M19 5l-1.5 1.5 M6.5 17.5 5 19",
} as const;

export type IconName = keyof typeof iconPaths;

export function Icon({ name, size = 24 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
    <path d={iconPaths[name]} />
  </svg>;
}

export const visitTypeInfo: Record<VisitType, { label: string; icon: IconName }> = {
  ANC: { label: "Garbh ki jaanch", icon: "anc" },
  HBNC: { label: "Naye bachche ki dekhbhaal", icon: "child" },
  IMMUNISATION: { label: "Teekakaran", icon: "vaccine" },
  FP_REFERRAL: { label: "Parivar niyojan", icon: "family" },
  OTHER: { label: "Ghar ki visit", icon: "home" },
};

export const claimVisitType: Record<ClaimCode, VisitType> = {
  ANC_VISIT: "ANC", HBNC_VISIT: "HBNC", IMMUNISATION: "IMMUNISATION", FP_REFERRAL: "FP_REFERRAL",
};

export const statusLabels: Record<ClaimStatus, string> = {
  pending_followup: "Follow-up baaki", awaiting_anm: "ANM ke paas", approved: "Manzoor", queried: "Sawaal hai",
};

export const symptomLabels: Record<Symptom, string> = {
  swelling: "Sujan",
  headache: "Sir dard",
  blurred_vision: "Dhundhla dikhna",
  bleeding: "Khoon aana",
  fits: "Daura",
  high_fever: "Tez bukhar",
  severe_abdominal_pain: "Pet mein tez dard",
  reduced_fetal_movement: "Bachche ki harkat kam",
  high_bp: "BP zyada",
  fever: "Bukhar",
  not_feeding: "Doodh nahi pee raha",
  fast_breathing: "Tez saans",
  cold_body: "Shareer thanda",
  jaundice: "Peelapan",
  lethargy: "Bahut sust",
  umbilical_infection: "Naal mein infection",
};

export const symptomGroups: Partial<Record<VisitType, Symptom[]>> = {
  ANC: ["swelling", "headache", "blurred_vision", "bleeding", "fits", "high_fever", "severe_abdominal_pain", "reduced_fetal_movement", "high_bp"],
  HBNC: ["fever", "not_feeding", "fast_breathing", "cold_body", "jaundice", "lethargy", "umbilical_infection"],
};
symptomGroups.IMMUNISATION = symptomGroups.HBNC;

export const serviceLabels: Record<Service, string> = {
  ifa_tablets: "Iron ki goli", tt_injection: "TT ka teeka", bp_check: "BP jaanch",
  weight_check: "Vazan", vaccine_given: "Teeka diya", fp_counselling: "Parivar niyojan ki salah",
  fp_service_done: "Seva ho gayi", referral_slip: "Referral parchi",
};

export const money = (amount: number) => `₹${amount.toLocaleString("en-IN")}`;
export const shortDate = (date: string) => new Date(`${date.slice(0, 10)}T00:00:00`)
  .toLocaleDateString("en-IN", { day: "numeric", month: "long" });

export function SampleRate() {
  return <small className="sample-rate">SAMPLE rate</small>;
}

export function AnimatedMoney({ amount, className, initialAmount = 0 }: { amount: number; className?: string; initialAmount?: number }) {
  const [shown, setShown] = useState(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches ? amount : initialAmount);
  const current = useRef(shown);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      current.current = amount;
      setShown(amount);
      return;
    }
    const from = current.current;
    if (from === amount) return;
    const started = performance.now();
    let frame = requestAnimationFrame(function tick(now) {
      const progress = Math.min((now - started) / 560, 1);
      const value = Math.round(from + (amount - from) * (1 - (1 - progress) ** 3));
      current.current = value;
      setShown(value);
      if (progress < 1) frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  }, [amount]);
  return <strong className={className} aria-label={money(amount)}><span aria-hidden="true">{money(shown)}</span></strong>;
}

export function Notice({ children, onRetry }: { children: ReactNode; onRetry?: () => void }) {
  return <div className="notice" role="status">
    <span>{children}</span>
    {onRetry && <button className="text-button" onClick={onRetry}>Phir koshish karein</button>}
  </div>;
}

export function Status({ status }: { status: ClaimStatus }) {
  return <span className={`status status--${status}`}>{statusLabels[status]}</span>;
}
