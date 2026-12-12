// Port of backend/app/nlu/extract.py (rules path only; the Gemini fallback needs the network).
import * as lex from "./lexicon.ts";
import type { Span, Words } from "./lexicon.ts";
import { registerMonth } from "./age.ts";
import { DAY_UNITS, MONTH_UNITS, parseNumber } from "./numbers.ts";
import { MOTHER, mergeReadings, otherIn, readingsIn, type Readings } from "./readings.ts";
import { symptomsIn } from "./symptoms.ts";

export interface NluHousehold {
  id: number; name: string; name_hi?: string | null; category?: string; aliases?: string[] | null;
  pregnancy_month?: number | null; child_dob?: string | null;
  pregnancy_noted_on?: string | null; pregnancy_noted_days?: number | null;
}
export interface Fields {
  beneficiary_id: number | null; beneficiary_name: string | null; visit_type: string | null;
  pregnancy_month: number | null; child_age_days: number | null; symptoms: string[]; services_given: string[];
  referral_made: boolean; readings: Readings; other: string[];
}
export interface Extraction {
  fields: Fields;
  candidates: { id: number; name: string; name_hi: string | null; category: string | null }[];
  missing: string[];
  low_confidence: string[];
}

const CATEGORY_VISIT: Record<string, string> = { pregnant: "ANC", newborn: "HBNC", child: "OTHER", eligible_couple: "FP_REFERRAL" };
const VISIT_CATEGORY: Record<string, string[]> = { ANC: ["pregnant"], HBNC: ["newborn"], IMMUNISATION: ["child", "newborn"], FP_REFERRAL: ["eligible_couple"] };
const zip = (keys: string, values: string) => new Map(Array.from(keys).map((key, i) => [key, values.split(" ")[i]]));
const CONSONANTS = zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह", "k kh g gh ng ch chh j jh ny t th d dh n t th d dh n p ph b bh m y r l v sh sh s h");
const VOWELS = zip("अआइईउऊऋएऐओऔ", "a a i i u u ri e ai o au");
const SIGNS = zip("ािीुूृेैोौंँः", "a i i u u ri e ai o au n n h");
const CALENDAR_MONTH = lex.normalizedSet("is iss us har last next this every pichle agle mera uska इस उस हर पिछले अगले मेरा उसका");
const NUMBER_ALTERNATIVES = lex.normalizedSet("ya or se to या से");
const AGE_ENDINGS = lex.normalizedSet("ka ki ke old का की के");

function nameToken(word: string): string {
  const fragments: string[] = [];
  let inherent = false;
  for (const char of word) {
    if (CONSONANTS.has(char)) {
      fragments.push(CONSONANTS.get(char)!, "a");
      inherent = true;
    } else if (SIGNS.has(char) || char === "्") {
      if (inherent) fragments.pop();
      fragments.push(SIGNS.get(char) ?? "");
      inherent = false;
    } else if (char !== "़") {
      fragments.push(VOWELS.get(char) ?? char);
      inherent = false;
    }
  }
  if (inherent) fragments.pop();
  return lex.normalizeToken(fragments.join(""));
}

// difflib.SequenceMatcher(None, a, b, autojunk=False).ratio(): same longest-block choice, so the same score.
function ratio(a: string, b: string): number {
  const A = Array.from(a), B = Array.from(b);
  let matches = 0;
  const queue: [number, number, number, number][] = [[0, A.length, 0, B.length]];
  while (queue.length) {
    const [alo, ahi, blo, bhi] = queue.pop()!;
    let besti = alo, bestj = blo, size = 0;
    let previous = new Map<number, number>();
    for (let i = alo; i < ahi; i++) {
      const next = new Map<number, number>();
      for (let j = blo; j < bhi; j++) {
        if (A[i] !== B[j]) continue;
        const k = (previous.get(j - 1) ?? 0) + 1;
        next.set(j, k);
        if (k > size) [besti, bestj, size] = [i - k + 1, j - k + 1, k];
      }
      previous = next;
    }
    if (!size) continue;
    matches += size;
    if (alo < besti && blo < bestj) queue.push([alo, besti, blo, bestj]);
    if (besti + size < ahi && bestj + size < bhi) queue.push([besti + size, ahi, bestj + size, bhi]);
  }
  return A.length + B.length ? 2 * matches / (A.length + B.length) : 1;
}

type Score = [number, number, number];
const greater = (a: Score, b: Score) => a[0] !== b[0] ? a[0] > b[0] : a[1] !== b[1] ? a[1] > b[1] : a[2] > b[2];

// A first name followed by one of these, when the register has another surname, is someone else: "Kavita Sharma" is not Kavita Kumari.
// Devi and Kumari are left out on purpose: they are used for the same woman interchangeably.
const SURNAMES = new Set("sharma verma varma singh yadav gupta mishra pandey tiwari tripathi dubey shukla khatoon begum bano prasad paswan mahto manjhi kumar jha thakur sah sahu choudhary chaudhary rai sinha srivastava patel das mandal ansari khan".split(" ").map(nameToken));

function beneficiary(words: Words, households: NluHousehold[], visitType: string | null): [NluHousehold[], boolean] {
  const roman = words.map(nameToken);
  const ranked: [Score, NluHousehold][] = [];
  for (const household of households) {
    let score: Score = [0, 0, 0];
    const fullNames = [household.name, household.name_hi ?? ""].filter(Boolean).map((name) => lex.tokenize(name).map(nameToken));
    const variantMap = new Map<string, string[]>();
    for (const variant of [...fullNames, ...fullNames.map((name) => name.slice(0, 1)),
      ...(household.aliases ?? []).map((alias) => lex.tokenize(alias).map(nameToken))]) variantMap.set(variant.join(" "), variant);
    const variants = [...variantMap.values()];
    const own = new Set(fullNames.flat());
    const otherSurname = (end: number, width: number) => width === 1 && end < roman.length && SURNAMES.has(roman[end]) && !own.has(roman[end]);
    const exact = lex.uniq(variants.filter((variant) => variant.length).flatMap((variant) => {
      const spans: Span[] = [];
      for (let i = 0; i <= roman.length - variant.length; i++) {
        if (variant.every((token, j) => roman[i + j] === token)) spans.push([i, i + variant.length]);
      }
      return spans;
    }));
    for (const [i, end] of exact) {
      if (exact.some(([left, right]) => left <= i && end <= right && (left !== i || right !== end))) continue;
      if (lex.affirmed(words, [i, end], exact) && !otherSurname(end, end - i) && greater([end - i, 2, 1], score)) score = [end - i, 2, 1];
    }
    for (const variant of variants) {
      const width = variant.length;
      if (!width || width < score[0] || (width === score[0] && score[1] === 2)) continue;
      for (let i = 0; i <= roman.length - width; i++) {
        const span: Span = [i, i + width];
        if (lex.hasSpan(exact, span) || !lex.affirmed(words, span, exact) || otherSurname(i + width, width)) continue;
        const ratios: number[] = [];
        for (let j = 0; j < width; j++) {
          const token = roman[i + j], expected = variant[j];
          if (token === expected) ratios.push(1);
          else if (Math.min(token.length, expected.length) >= 4 && token[0] === expected[0]) ratios.push(ratio(token, expected));
          else break;
        }
        if (ratios.length === width && Math.min(...ratios) >= 0.82) {
          const candidate: Score = [width, 1, ratios.reduce((sum, value) => sum + value, 0) / width];
          if (greater(candidate, score)) score = candidate;
        }
      }
    }
    if (score[0]) ranked.push([score, household]);
  }
  if (!ranked.length) return [[], false];
  const best = ranked.map(([score]) => score).reduce((top, score) => greater(score, top) ? score : top);
  const matches = ranked.filter(([score]) => score[0] === best[0] && score[1] === best[1] && best[2] - score[2] < 0.05).map(([, h]) => h);
  const byCategory = matches.filter((h) => (VISIT_CATEGORY[visitType ?? ""] ?? []).includes(h.category ?? ""));
  return [byCategory.length ? byCategory : matches, best[1] === 1];
}

function quantity(words: Words, units: Set<string>, minimum: number, maximum: number, correction = false): [number | null, boolean] {
  const values = new Set<number>();
  let mentioned = false, unknown = false;
  const isMonth = units === MONTH_UNITS;
  words.forEach((unit, i) => {
    if (!units.has(lex.normalizeToken(unit))) return;
    if (!isMonth && ["se", "से", "since", "tak", "तक"].includes(words[i + 1])) return;
    const previous = i ? words[i - 1] : "";
    if (isMonth && (CALENDAR_MONTH.has(lex.normalizeToken(previous)) || (correction && (previous === "" || previous === "|")))) return;
    const value = parseNumber(previous, isMonth);
    const ageContext = Array.from(previous).some(lex.isDecimal)
      || (i + 1 < words.length && AGE_ENDINGS.has(lex.normalizeToken(words[i + 1])));
    if (value === null && !isMonth && !ageContext) return;
    mentioned = true;
    if (!lex.affirmed(words, [Math.max(0, i - 1), i + 1], [])) return;
    let rangeStart = i - 2;
    if (rangeStart >= 0 && NUMBER_ALTERNATIVES.has(lex.normalizeToken(words[rangeStart]))) rangeStart -= 1;
    const isRange = rangeStart >= 0 && parseNumber(words[rangeStart], isMonth) !== null;
    if (value === null || value < minimum || value > maximum || isRange) unknown = true;
    else values.add(value);
  });
  return [values.size === 1 && !unknown ? [...values][0] : null, mentioned];
}

function visitTypeOf(words: Words, monthMentioned: boolean, daysMentioned: boolean, symptoms: string[]): string | null {
  if (lex.contains(words, lex.FP_CONTEXT)) return "FP_REFERRAL";
  if (lex.contains(words, lex.PREGNANCY + "|" + lex.SERVICES.tt_injection)) return "ANC";
  const newborn = lex.contains(words, lex.NEWBORN);
  if (monthMentioned && !daysMentioned && (!newborn || symptoms.includes("reduced_fetal_movement"))) return "ANC";
  if (lex.contains(words, lex.IMMUNISATION)) return "IMMUNISATION";
  if (daysMentioned || newborn) return "HBNC";
  if (lex.contains(words, lex.OTHER_VISIT)) return "OTHER";
  if (symptoms.some((code) => lex.PREGNANCY_DANGER_CUES.has(code))) return "ANC";
  return null;
}

function findCodes(words: Words, forms: Record<string, string>): [string[], string[]] {
  const spans = Object.entries(forms).map(([code, phrases]) => [code, lex.mentions(words, phrases)] as const);
  const all = lex.uniq(spans.flatMap(([, found]) => found));
  const positive: [string, number][] = [];
  for (const [code, occurrences] of spans) {
    const starts = occurrences.filter(([start, end]) =>
      !all.some(([left, right]) => left <= start && end <= right && (left !== start || right !== end))
      && lex.affirmed(words, [start, end], all)).map(([start]) => start);
    if (starts.length) positive.push([code, Math.min(...starts)]);
  }
  return [positive.sort((a, b) => a[1] - b[1]).map(([code]) => code), spans.filter(([, found]) => found.length).map(([code]) => code)];
}

const unique = (codes: string[]) => [...new Set(codes)];

function symptomsForVisit(codes: string[], visitType: string | null, mother = false): string[] {
  const newbornVisit = visitType === "HBNC" || visitType === "IMMUNISATION";
  // At a newborn visit "tez bukhar" is the baby's unless the mother is named ("maa ko tez bukhar").
  if (codes.includes("high_fever") && newbornVisit && !mother) {
    codes = unique(codes.map((code) => code === "high_fever" ? "fever" : code));
  }
  const visitCodes: string[] = [];
  for (let code: string | null = null, i = 0; i < codes.length; i++) {
    code = codes[i];
    if (code === "reduced_fetal_movement" && visitType !== "ANC") {
      // A newborn that hardly moves is a lethargic newborn (IMNCI: less than normal movements).
      code = newbornVisit ? "lethargy" : null;
    } else if (code === "fast_breathing" && (visitType === "ANC" || (visitType === "HBNC" && mother))) {
      code = "breathlessness"; // the mother's breathing, not the baby's
    } else if (code === "heavy_bleeding" && visitType === "ANC") {
      code = "bleeding";
    } else if (code === "persistent_vomiting" && newbornVisit && mother) {
      code = null; // the mother's vomiting at a newborn visit has no rule; the baby's does
    }
    if (code) visitCodes.push(code);
  }
  return unique(visitCodes);
}

function clauseEnd(words: Words, start: number, limit: number, spans: Span[]): number {
  const end = Math.min(start + limit, words.length);
  let stop = end;
  for (let i = start; i < end; i++) if (lex.BOUNDARY.has(words[i])) { stop = i; break; }
  return Math.min(stop, ...spans.filter(([left]) => start <= left && left < stop).map(([left]) => left));
}

function services(words: Words, visitType: string | null): [string[], string[], boolean | null] {
  let [codes, mentioned] = findCodes(words, lex.SERVICES);
  if (mentioned.includes("vaccine_given") && (visitType === "ANC" || mentioned.includes("tt_injection"))) {
    mentioned = unique(mentioned.map((code) => code === "vaccine_given" ? "tt_injection" : code));
    codes = unique(codes.map((code) => code === "vaccine_given" ? "tt_injection" : code));
  }
  const otherServices = lex.uniq(Object.values(lex.SERVICES).flatMap((forms) => lex.mentions(words, forms)));
  for (const code of ["vaccine_given", "tt_injection", "ifa_tablets", "bp_check", "weight_check", "fp_counselling", "referral_slip"]) {
    if (!codes.includes(code)) continue;
    const forms = code === "tt_injection" ? lex.SERVICES[code] + "|" + lex.SERVICES.vaccine_given : lex.SERVICES[code];
    const spans = lex.mentions(words, forms);
    if (spans.length && spans.every(([, end]) => lex.contains(words.slice(end, clauseEnd(words, end, 5, otherServices)), lex.PLANNED))) {
      codes = codes.filter((item) => item !== code);
    }
  }

  const methods = lex.mentions(words, lex.FP_METHOD);
  let completed = lex.mentions(words, lex.FP_DONE);
  completed = completed.filter(([start, end]) => !completed.some(([left, right]) => start === left && end < right));
  const advised = lex.mentions(words, lex.COUNSELLED);
  const fpMentions = lex.mentions(words, lex.FP_CONTEXT);
  const fpFillers = new Set([...lex.NEGATION_FILLERS, "injection", "aaj", "kal", "already", "successfully", "operation", "hi", "ho",
    "इंजेक्शन", "आज", "कल", "ऑपरेशन", "ही", "पहले", "सफलतापूर्वक"]);
  const both = lex.uniq([...completed, ...advised]);
  for (const [start, end] of fpMentions) {
    const stop = clauseEnd(words, end, 8, lex.uniq([...otherServices, ...fpMentions]));
    const inside = ([left, right]: Span) => end <= left && left < right && right <= stop;
    if (lex.hasSpan(methods, [start, end]) && completed.some(inside)) {
      mentioned.push("fp_service_done");
      if (completed.some((span) => inside(span) && lex.affirmed(words, span, both)
        && words.slice(end, span[0]).every((word) => fpFillers.has(word)))) codes.push("fp_service_done");
    }
    if (advised.some(inside)) {
      mentioned.push("fp_counselling");
      if (advised.some((span) => inside(span) && lex.affirmed(words, span, both))) codes.push("fp_counselling");
    }
  }
  const referral = lex.mentions(words, lex.REFERRAL_DONE);
  const referred = mentioned.includes("referral_slip") || referral.length
    ? codes.includes("referral_slip") || referral.some((span) => lex.affirmed(words, span, referral))
    : null;
  return [unique(codes), unique(mentioned), referred];
}

function householdAge(household: NluHousehold, today: Date): number | null {
  const dob = household.child_dob;
  if (!dob || !/^\d{4}-\d{2}-\d{2}$/.test(dob)) return null;
  const local = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  const age = Math.round((local - Date.parse(dob)) / 86_400_000);
  return age >= 0 ? age : null;
}

function result(fields: Fields, matches: NluHousehold[], fuzzy: boolean): Extraction {
  const missing: string[] = [];
  if (fields.beneficiary_id === null) missing.push("beneficiary");
  if (fields.visit_type === null) missing.push("visit_type");
  else if (fields.visit_type === "ANC" && fields.pregnancy_month === null) missing.push("pregnancy_month");
  else if (fields.visit_type === "HBNC" && fields.child_age_days === null) missing.push("child_age_days");
  return {
    fields,
    candidates: matches.length > 1 && fields.beneficiary_id === null
      ? matches.map((h) => ({ id: h.id, name: h.name, name_hi: h.name_hi ?? null, category: h.category ?? null })) : [],
    missing,
    low_confidence: fuzzy ? ["beneficiary_id"] : [],
  };
}

function spokenChildDays(words: Words, days: number | null, daysMentioned: boolean): number | null {
  if (daysMentioned) return days;
  const [months] = quantity(words, MONTH_UNITS, 1, 24);
  return months !== null ? months * 30 : null;
}

export function extract(transcript: string, households: NluHousehold[], today = new Date()): Extraction {
  const words = lex.tokenize(transcript);
  const [month, monthMentioned] = quantity(words, MONTH_UNITS, 1, 9);
  const [days, daysMentioned] = quantity(words, DAY_UNITS, 0, 366);
  const [symptomCodes] = symptomsIn(words);
  let visitType = visitTypeOf(words, monthMentioned, daysMentioned, symptomCodes);
  const [matches, fuzzy] = beneficiary(words, households, visitType);
  const household = matches.length === 1 ? matches[0] : null;
  if (household && visitType === null) visitType = CATEGORY_VISIT[household.category ?? ""] ?? null;
  if (household?.category === "pregnant" && visitType === "IMMUNISATION" && !daysMentioned && !lex.contains(words, lex.NEWBORN)) {
    visitType = "ANC";
  }
  const [servicesGiven, , referred] = services(words, visitType);
  const fields: Fields = {
    beneficiary_id: household?.id ?? null,
    beneficiary_name: household?.name ?? null,
    visit_type: visitType,
    pregnancy_month: visitType === "ANC" ? (household && !monthMentioned ? registerMonth(household, today) : month) : null,
    child_age_days: visitType === "HBNC" || visitType === "IMMUNISATION"
      ? (daysMentioned || monthMentioned || !household ? spokenChildDays(words, days, daysMentioned) : householdAge(household, today))
      : null,
    symptoms: symptomsForVisit(symptomCodes, visitType, MOTHER.test(transcript)),
    services_given: servicesGiven,
    referral_made: Boolean(referred),
    readings: readingsIn(transcript),
    other: otherIn(transcript)[0],
  };
  return result(fields, matches, fuzzy);
}

export function applyCorrection(fields: Fields, utterance: string, households: NluHousehold[]): Extraction {
  let revised: Fields = { ...fields };
  const words = lex.tokenize(utterance);
  // Leading "nahi" / "nahi nahi" often rejects the readback without punctuation in speech transcripts.
  let start = 0;
  while (start < words.length && (lex.NEGATIONS.has(words[start]) || (start > 0 && words[start] === "|"))) start++;
  const correction = start ? words.slice(start) : words;
  let [month, monthMentioned] = quantity(correction, MONTH_UNITS, 1, 9, true);
  let [days, daysMentioned] = quantity(correction, DAY_UNITS, 0, 366, true);
  if (fields.visit_type === "ANC" && month === null && !monthMentioned && !daysMentioned) {
    // Spoken Hindi often omits "mahina": "nahi nahi, aathvan chal raha hai" / "आठवाँ चल रहा है".
    const cleanCorr = correction.filter((w) => w !== "|");
    for (let idx = 0; idx < cleanCorr.length; idx++) {
      const tok = cleanCorr[idx];
      const ordVal = parseNumber(tok, true);
      if (ordVal !== null && ordVal >= 1 && ordVal <= 9 && parseNumber(tok, false) === null) {
        const nextNorm = idx + 1 < cleanCorr.length ? lex.normalizeToken(cleanCorr[idx + 1]) : "";
        if (["chal", "चल", "hai", "है", "tha", "था"].includes(nextNorm) || cleanCorr.length === 1) {
          month = ordVal;
          break;
        }
      }
    }
  }
  const answer = words.filter((word) => word !== "|");
  if (answer.length === 1) {
    const number = parseNumber(answer[0], fields.visit_type === "ANC");
    if (number !== null) {
      if (fields.visit_type === "ANC" && number >= 1 && number <= 9 && fields.pregnancy_month === null) month = number;
      if (fields.visit_type === "HBNC" && number >= 0 && number <= 366 && fields.child_age_days === null) days = number;
    }
  }
  // A duration correction must not reclassify an already identified visit.
  const knownType = Boolean(fields.visit_type);
  const [symptomCodes, symptomMentioned] = symptomsIn(words);
  let visitType = visitTypeOf(words, monthMentioned && !knownType, daysMentioned && !knownType, knownType ? [] : symptomCodes);
  if (visitType === "IMMUNISATION" && fields.visit_type === "ANC" && !lex.contains(words, lex.NEWBORN)) visitType = "ANC";
  const [matches, fuzzy] = beneficiary(words, households, visitType ?? revised.visit_type);
  if (matches.length === 1) [revised.beneficiary_id, revised.beneficiary_name] = [matches[0].id, matches[0].name];
  else if (matches.length) revised.beneficiary_id = revised.beneficiary_name = null;
  if (visitType) revised.visit_type = visitType;
  if (month !== null || monthMentioned) revised.pregnancy_month = month;
  if (days !== null || daysMentioned) revised.child_age_days = days;
  else if (monthMentioned && (revised.visit_type === "HBNC" || revised.visit_type === "IMMUNISATION")) {
    revised.child_age_days = spokenChildDays(correction, null, false);
    revised.pregnancy_month = null;
  }
  if (symptomMentioned) revised.symptoms = symptomsForVisit(symptomCodes, revised.visit_type, MOTHER.test(utterance));
  const [given, mentioned, referred] = services(words, revised.visit_type);
  if (mentioned.length) {
    revised.services_given = unique([...fields.services_given.filter((code) => !mentioned.includes(code) || given.includes(code)), ...given]);
  }
  if (referred !== null) revised.referral_made = referred;
  revised = mergeReadings(revised, utterance, symptomMentioned);
  return result(revised, matches, fuzzy);
}
