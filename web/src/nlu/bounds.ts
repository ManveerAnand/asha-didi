// Mirror of backend/app/bounds.py: a number outside `hard` is dropped and asked again, outside `plausible` it is flagged.
// bounds.json is a copy of backend/app/data/bounds.json (a backend test keeps them identical).
import BOUNDS from "./bounds.json" with { type: "json" };
import type { Fields } from "./extract.ts";
import { numberWordsHi } from "./numbers.ts";

type Range = [number, number];
type Spec = { hard: Range; plausible: Range | Record<string, Range> };
const READINGS = BOUNDS.readings as unknown as Record<string, Spec>;
const FIELDS = BOUNDS.fields as unknown as Record<string, Spec>;
const LABELS = BOUNDS.labels as unknown as Record<string, [string, string]>;
export const MISHEARD = "misheard:";

const pick = (spec: Spec["plausible"], visitType: string | null): Range =>
  Array.isArray(spec) ? spec : spec[visitType ?? ""] ?? spec.default;
const isNumber = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);
const inside = (value: number, [low, high]: Range) => value >= low && value <= high;

/** A BP is two numbers: when only one was heard, the half still missing is asked for like a misheard number. */
export function halfBp(readings: { bp_sys?: number; bp_dia?: number }): string | null {
  if (readings.bp_sys !== undefined && readings.bp_dia === undefined) return "bp_dia";
  return readings.bp_dia !== undefined && readings.bp_sys === undefined ? "bp_sys" : null;
}

/** One BP number heard: "half_bp_dia:130" asks for the other half and repeats the one she has. */
export function halfBpMarker(readings: { bp_sys?: number; bp_dia?: number }): string | null {
  const missing = halfBp(readings);
  if (!missing) return null;
  return `half_${missing}:${missing === "bp_dia" ? readings.bp_sys : readings.bp_dia}`;
}

export function screen(fields: Fields): { fields: Fields; misheard: string[]; unusual: string[] } {
  const misheard: string[] = [], unusual: string[] = [];
  const readings: Record<string, number> = {};
  for (const [key, value] of Object.entries(fields.readings ?? {})) {
    const spec = READINGS[key];
    if (!spec || value === undefined || value === null) continue;
    if (!isNumber(value) || !inside(value, spec.hard)) { misheard.push(key); continue; }
    if (!inside(value, pick(spec.plausible, fields.visit_type))) unusual.push(key);
    readings[key] = value;
  }
  const out = { ...fields, readings } as Fields;
  for (const key of ["pregnancy_month", "child_age_days"] as const) {
    const value = out[key];
    if (value === null || value === undefined) continue;
    if (!isNumber(value) || !inside(value, FIELDS[key].hard) || !Number.isInteger(value)) {
      misheard.push(key); out[key] = null; continue;
    }
    if (!inside(value, pick(FIELDS[key].plausible, out.visit_type))) unusual.push(key);
  }
  if (misheard.includes("bp_sys")) delete readings.bp_dia; // half a BP is not a BP
  if (readings.bp_dia !== undefined && readings.bp_sys !== undefined && readings.bp_dia >= readings.bp_sys) {
    delete readings.bp_dia; misheard.push("bp_dia");
  }
  return { fields: out, misheard: [...new Set(misheard)], unusual: [...new Set(unusual)] };
}

export function misheardQuestion(key: string): { text: string; speech: string } {
  if (key.startsWith("half_")) {
    const [missing, heard] = key.slice("half_".length).split(":");
    const words = numberWordsHi(Number(heard));
    return missing === "bp_dia"
      ? { text: `BP ${heard} by...? Doosra bhi bataiye.`, speech: `बीपी ${words} बाय? दूसरा भी बताइए।` }
      : { text: `BP ... by ${heard}? Pehla bhi bataiye.`, speech: `बीपी बाय ${words}? पहला भी बताइए।` };
  }
  const [text, speech] = LABELS[key] ?? ["woh number", "वो नंबर"];
  return {
    text: `Maaf kijiye, shayad mujhse sunne mein galti hui. ${text[0].toUpperCase() + text.slice(1)} ek baar phir bataiye?`,
    speech: `माफ़ कीजिए, शायद मुझसे सुनने में गलती हुई। ${speech} एक बार फिर बताइए?`,
  };
}

export const UNUSUAL_NOTE = { text: "Ek number thoda alag laga, dhyaan se suniye.", speech: "एक नंबर थोड़ा अलग लगा, ध्यान से सुनिए।" };
