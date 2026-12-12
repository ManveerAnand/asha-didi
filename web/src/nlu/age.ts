// Mirror of backend/app/age_estimate.py (the parts a read-back and a draft need): a pregnancy month said on one day
// moves with the calendar, a child's age comes from the birth date.
import { numberWordsHi } from "./numbers.ts";
import type { NluHousehold } from "./extract.ts";

const CAP_DAYS = 9 * 30 + 15;
export const CHECK = "check:";

const dayNumber = (iso: string | null | undefined, fallback: number) => {
  const parsed = iso && /^\d{4}-\d{2}-\d{2}/.test(iso) ? Date.parse(iso.slice(0, 10)) : NaN;
  return Number.isNaN(parsed) ? fallback : Math.round(parsed / 86_400_000);
};
const todayNumber = (today: Date) => Math.round(Date.UTC(today.getFullYear(), today.getMonth(), today.getDate()) / 86_400_000);

/** [months, extra days, days since she said it, due possible], or null without a pregnancy month on record. */
export function pregnancyProjection(household: NluHousehold, today = new Date()): [number, number, number, boolean] | null {
  const month = household.pregnancy_month;
  if (month === null || month === undefined) return null;
  const now = todayNumber(today);
  const elapsed = Math.max(now - dayNumber(household.pregnancy_noted_on, now), 0);
  const total = month * 30 + (household.pregnancy_noted_days ?? 0) + elapsed;
  const capped = Math.min(total, CAP_DAYS);
  return [Math.floor(capped / 30), capped % 30, elapsed, total > 9 * 30];
}

export function registerMonth(household: NluHousehold, today = new Date()): number | null {
  return pregnancyProjection(household, today)?.[0] ?? household.pregnancy_month ?? null;
}

function childDays(household: NluHousehold, today: Date): number | null {
  if (!household.child_dob) return null;
  return Math.max(todayNumber(today) - dayNumber(household.child_dob, todayNumber(today)), 0);
}

function childLabel(days: number): [string, string] {
  if (days < 60) return [`${days} din`, `${numberWordsHi(days)} दिन`];
  // Python's round() is half-to-even; the tie only happens at exact .5 month counts.
  const total = roundHalfEven(days * 12 / 365);
  const years = Math.floor(total / 12), months = total % 12;
  const text = years ? [`${years} saal`] : [], speech = years ? [`${numberWordsHi(years)} साल`] : [];
  if (months || !years) { text.push(`${months} mahine`); speech.push(`${numberWordsHi(months)} महीने`); }
  return [text.join(" "), speech.join(" ")];
}

function roundHalfEven(x: number): number {
  const floor = Math.floor(x), diff = x - floor;
  return diff < 0.5 ? floor : diff > 0.5 ? floor + 1 : floor % 2 === 0 ? floor : floor + 1;
}

function pregnancyLabel(months: number, days: number): [string, string] {
  const text = `${months} mahine`, speech = `${numberWordsHi(months)} महीने`;
  return days ? [`${text} ${days} din`, `${speech} ${numberWordsHi(days)} दिन`] : [text, speech];
}

/** The CHECK entry to ask about when `value` is far from what the register projects. */
export function contradiction(household: NluHousehold, key: "pregnancy_month" | "child_age_days", value: number, today = new Date()): string | null {
  if (key === "pregnancy_month") {
    const projection = pregnancyProjection(household, today);
    if (!projection || projection[2] === 0) return null;
    const [months, days] = projection;
    return Math.abs(value - (months + days / 30)) < 2 ? null : `${CHECK}${key}:${months}:${days}:${value}`;
  }
  const expected = childDays(household, today);
  return expected === null || Math.abs(value - expected) <= 10 ? null : `${CHECK}${key}:${expected}:${value}`;
}

export function checkQuestion(entry: string): { text: string; speech: string } {
  const [, key, ...numbers] = entry.split(":");
  const [n0, n1, n2] = numbers.map(Number);
  const [[x, xHi], [y, yHi], source, sourceHi] = key === "pregnancy_month"
    ? [pregnancyLabel(n0, n1), pregnancyLabel(n2, 0), "Pichhli baar", "पिछली बार"] as const
    : [childLabel(n0), childLabel(n1), "Register", "रजिस्टर"] as const;
  return {
    text: `${source} ke hisaab se ab lagbhag ${x} hona chahiye. ${y} sahi hai?`,
    speech: `${sourceHi} के हिसाब से अब लगभग ${xHi} होना चाहिए। ${yHi} सही है?`,
  };
}
