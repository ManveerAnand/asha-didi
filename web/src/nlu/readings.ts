// Port of backend/app/nlu/readings.py: measured values an ASHA says aloud, and other observations.
import { parseNumber } from "./numbers.ts";

export interface Readings {
  temp_f?: number; mother_temp_f?: number; bp_sys?: number; bp_dia?: number; weight_kg?: number; hb?: number;
  feeds_per_day?: number; urine_per_day?: number; pads_per_day?: number; rr?: number;
}

const NUM = String.raw`(\d{1,3}(?:\s*(?:\.|point|पॉइंट|दशमलव)\s*\d)?)`;
const TEMP_WORDS = "bukhar|bukhaar|fever|temperature|temp|taapmaan|tapman|taap|degree|digri|बुखार|तापमान|ताप|डिग्री|टेम्परेचर";
const BP_WORDS = String.raw`bp|b\.p\.?|bee pee|blood pressure|बीपी|बी\.पी\.?|बी पी|ब्लड प्रेशर`;
const WEIGHT_UNITS = "kg|kilo|kilogram|किलो|केजी|किलोग्राम";
const HB_WORDS = "hb|hemoglobin|haemoglobin|himoglobin|एचबी|हीमोग्लोबिन|हिमोग्लोबिन";
const SEP = String.raw`[^\d]{0,24}?`;

const TEMPERATURE = new RegExp(`(?:(?:${TEMP_WORDS})${SEP}${NUM}|${NUM}\\s*(?:(?:ka|ki|ke|का|की|के)\\s+)?(?:${TEMP_WORDS}))`, "giu");
const BP = new RegExp(`(?:${BP_WORDS})${SEP}(\\d{2,3})(?:\\s*(?:/|by|bai|बाय|पर|over|से|-)\\s*(\\d{2,3}))?`, "giu");
const WEIGHT = new RegExp(`${NUM}\\s*(?:${WEIGHT_UNITS})(?![a-z])`, "giu");
const HB = new RegExp(`(?:${HB_WORDS})${SEP}${NUM}`, "giu");

// HBNC home-visit form counts. A count is digits or one number word ("chaar").
const COUNT = String.raw`(\d{1,3}|[^\s\d,.।?!]+)`;
const TIMES = "(?:baar|bar|times|dafa|daffa|ber|बार|दफा|दफ़ा|बेर|बेरी)";
const FEED_WORDS = String.raw`(?:doodh|dudh|feed[\p{L}\p{N}_]*|stanpan|breastfeed[\p{L}\p{N}_]*|दूध|दुध|स्तनपान)`;
const URINE_WORDS = "(?:peshab|pesab|pishab|peshaab|susu|sussu|urine|पेशाब|पेसाब|सुसु|सू सू|मूत)";
const PAD_WORDS = "(?:pads?|kapd[ae]|kapr[ae]|पैड|कपड़ा|कपड़े|कपडा|कपडे)";
const BREATH_WORDS = String.raw`(?:saans|sans|saas|saanse|breath[\p{L}\p{N}_]*|rr|respiratory rate|साँस|सांस|सास|श्वास)`;
const GAP = String.raw`\s+(?:\S+\s+){0,3}?`;
const timesOf = (words: string) => new RegExp(String.raw`(?:${COUNT}\s*${TIMES}\s+(?:\S+\s+)?${words}|${words}${GAP}${COUNT}\s*${TIMES})`, "giu");
const COUNTS: [keyof Readings, RegExp, number, number][] = [
  ["feeds_per_day", timesOf(FEED_WORDS), 0, 30],
  ["urine_per_day", timesOf(URINE_WORDS), 0, 30],
  ["pads_per_day", new RegExp(String.raw`(?:${COUNT}\s*${PAD_WORDS}(?![a-z])|${PAD_WORDS}${GAP}${COUNT}(?!\s*(?:din|दिन|ghant|घंट)))`, "giu"), 0, 30],
  ["rr", new RegExp(`${BREATH_WORDS}${GAP}${COUNT}`, "giu"), 20, 120],
];
// The mother's temperature at an HBNC visit: said with "maa ko" in the same clause.
export const MOTHER = /(?<![\p{L}\p{N}_ऀ-ॿ])(?:maa|mummy|mataji|mahtari|prasuta|prasoota|mother|माँ|मां|माई|मम्मी|महतारी|प्रसूता)(?![\p{L}\p{N}_ऀ-ॿ])/iu;

const number = (text: string) => Number(text.replaceAll(" ", "").replace(/\s*(?:point|पॉइंट|दशमलव)\s*/giu, "."));
const round1 = (value: number) => Math.round(value * 10) / 10;

export function readingsIn(transcript: string): Readings {
  // shortcut: digits only ("103"), not spoken number words ("ek sau teen"); Saaras returns digits for readings.
  const text = transcript.replace(/[०-९]/g, (digit) => String(digit.charCodeAt(0) - 0x966));
  const found: Readings = {};
  for (const match of text.matchAll(TEMPERATURE)) {
    let value = number(match[1] ?? match[2]);
    if (value >= 34 && value <= 43) value = round1(value * 9 / 5 + 32);
    if (value >= 93 && value <= 108) found.temp_f = value;
  }
  for (const match of text.matchAll(BP)) {
    const high = Number(match[1]);
    const low = match[2] ? Number(match[2]) : null;
    if (high >= 70 && high <= 250 && (low === null || (low >= 40 && low < high))) {
      found.bp_sys = high;
      if (low !== null) found.bp_dia = low;
      else delete found.bp_dia;
    }
  }
  for (const match of text.matchAll(WEIGHT)) {
    const value = number(match[1]);
    if (value >= 0.5 && value <= 150) found.weight_kg = value;
  }
  for (const match of text.matchAll(HB)) {
    const value = number(match[1]);
    if (value >= 3 && value <= 20) found.hb = value;
  }
  for (const [key, pattern, low, high] of COUNTS) {
    for (const match of text.matchAll(pattern)) {
      const value = parseNumber(match.slice(1).find(Boolean)!);
      if (value !== null && value >= low && value <= high) found[key] = value;
    }
  }
  if (found.temp_f !== undefined && text.split(/[,.।?!|]| aur | और | lekin | लेकिन /u)
    .some((clause) => MOTHER.test(clause) && clause.search(TEMPERATURE) >= 0)) {
    found.mother_temp_f = found.temp_f;
    delete found.temp_f;
  }
  return found;
}

export function readingSymptoms(readings: Readings, visitType: string | null): string[] {
  const { temp_f: temp, bp_sys: sys, bp_dia: dia, mother_temp_f: motherTemp } = readings;
  const newborn = visitType === "HBNC" || visitType === "IMMUNISATION";
  const codes: string[] = [];
  // HBNC form: newborn above 99 F or below 95.9 F is a sepsis/hypothermia sign; mother above 102 F is referred.
  if (newborn && temp !== undefined) {
    if (temp > 99) codes.push("fever");
    else if (temp < 95.9) codes.push("cold_body");
  } else if (temp !== undefined && temp > 102) codes.push("high_fever");
  if (motherTemp !== undefined && motherTemp > 102) codes.push("high_fever");
  else if (motherTemp !== undefined && motherTemp > 100) codes.push("maternal_fever");
  if (visitType === "ANC" && ((sys ?? 0) >= 140 || (dia ?? 0) >= 90)) codes.push("high_bp");
  if (visitType === "HBNC" && (readings.pads_per_day ?? 0) > 5) codes.push("excess_pads");
  if (newborn) {
    if ((readings.feeds_per_day ?? 99) < 7) codes.push("low_feeding");
    if ((readings.urine_per_day ?? 99) < 6) codes.push("low_urine");
    if ((readings.weight_kg ?? 99) < 1.8) codes.push("very_low_weight");
    if ((readings.rr ?? 0) >= 60) codes.push("fast_breathing");
  }
  return codes;
}

export function readingLabels(readings: Readings): [string, string][] {
  const num = (value: number) => String(value);
  const labels: [string, string][] = [];
  if (readings.temp_f !== undefined) {
    const temp = num(readings.temp_f);
    labels.push(readings.temp_f > 99 ? [`${temp} degree bukhar`, `${temp} डिग्री बुखार`] : [`taapmaan ${temp} degree`, `तापमान ${temp} डिग्री`]);
  }
  if (readings.mother_temp_f !== undefined) {
    const temp = num(readings.mother_temp_f);
    labels.push([`maa ka taapmaan ${temp} degree`, `माँ का तापमान ${temp} डिग्री`]);
  }
  if (readings.bp_sys !== undefined) {
    const bp = readings.bp_dia !== undefined ? `${readings.bp_sys}/${readings.bp_dia}` : String(readings.bp_sys);
    labels.push([`BP ${bp}`, `बीपी ${bp.replace("/", " बाय ")}`]);
  }
  if (readings.weight_kg !== undefined) labels.push([`wajan ${num(readings.weight_kg)} kilo`, `वज़न ${num(readings.weight_kg)} किलो`]);
  if (readings.hb !== undefined) labels.push([`Hb ${num(readings.hb)}`, `एचबी ${num(readings.hb)}`]);
  for (const [key, text, speech] of [
    ["pads_per_day", "din mein {} pad", "दिन में {} पैड"],
    ["feeds_per_day", "{} baar doodh piya", "{} बार दूध पिया"],
    ["urine_per_day", "{} baar peshab", "{} बार पेशाब"],
    ["rr", "saans {} prati minute", "साँस {} प्रति मिनट"],
  ] as const) {
    if (readings[key] !== undefined) labels.push([text.replace("{}", String(readings[key])), speech.replace("{}", String(readings[key]))]);
  }
  return labels;
}

// Python's \w (letters, numbers, underscore; not combining marks) and \b built from it.
const W = String.raw`[\p{L}\p{N}_]`;
const B = `(?:(?<=${W})(?!${W})|(?<!${W})(?=${W}))`;
export const OTHER: Record<string, [string, string, string]> = {
  dizziness: ["chakkar", "चक्कर", "chakkar|chakar|चक्कर"],
  vomiting: ["ulti", "उल्टी", `ulti|ultee|ultiyan|vomit${W}*|उल्टी|उल्टियां|उल्टियाँ`],
  diarrhoea: ["dast", "दस्त", `dast|loose motion${W}*|diarrh?o?ea|दस्त`],
  cough: ["khansi", "खाँसी", "khansi|khaansi|khasi|cough|खांसी|खाँसी"],
  cold: ["sardi-zukaam", "सर्दी-ज़ुकाम", "zukaam|jukam|jukaam|sardi|ज़ुकाम|जुकाम|सर्दी"],
  weakness: ["kamzori", "कमज़ोरी", "kamzori|kamjori|weakness|कमज़ोरी|कमजोरी"],
  anaemia: ["khoon ki kami", "खून की कमी", "khoon ki kami|khun ki kami|anaemia|anemia|खून की कमी"],
  rash: ["daane", "दाने", "daane|dane|rash|दाने"],
  ors_given: ["ORS diya", "ओआरएस दिया", "ors|ओआरएस"],
  zinc_given: ["zinc di", "ज़िंक दी", "zinc|जिंक|ज़िंक"],
  delivered: ["delivery ho gayi", "डिलीवरी हो गई",
    "delivery ho gayi|delivery hui|delivery ho gai|prasav ho gaya|bachcha hua|bachchi hui|"
    + "डिलीवरी हो गई|डिलीवरी हुई|प्रसव हो गया|बच्चा हुआ|बच्ची हुई"],
  // Delivery type sets the HBNC schedule: home adds day 1, C-section starts at day 7.
  home_delivery: ["ghar par delivery", "घर पर डिलीवरी",
    "(?:ghar|ghare|gher) (?:par|pe|mein|me|main) (?:delivery|prasav|janm)|home delivery|"
    + "घर (?:पर|पे|में|मे) (?:डिलीवरी|प्रसव|जन्म)|घरे (?:डिलीवरी|प्रसव)"],
  csection: ["operation se delivery", "ऑपरेशन से डिलीवरी",
    "operation se|operation (?:hua|hui|bhail)|c[ -]?section|cesarean|caesarean|sizerian|"
    + "ऑपरेशन से|ऑपरेशन (?:हुआ|हुई|भइल)|सिजेरियन|सीजेरियन"],
};
const NOT = String.raw`(?:\s+(?:nahi|nahin|nhi|na|no|नहीं|नही|ना)${B}|\s+(?:\S+\s+){0,2}(?:nahi|nahin|नहीं)\s+(?:hai|hain|है|हैं|tha|थी|था|ho|हो|aa|आ|aaya|आया|di|दी|diya|दिया)${B})`;
const OTHER_RE = Object.entries(OTHER).map(([code, [, , pattern]]) =>
  [code, new RegExp(`(?<![\\p{L}\\p{N}_\\u0900-\\u097f])(?:${pattern})(?![\\p{L}\\p{N}_\\u0900-\\u097f])(${NOT})?`, "giu")] as const);

export function otherIn(transcript: string): [string[], string[]] {
  const found: string[] = [], denied: string[] = [];
  for (const [code, pattern] of OTHER_RE) {
    for (const match of transcript.matchAll(pattern)) (match[1] ? denied : found).push(code);
  }
  const unique = (codes: string[]) => [...new Set(codes)];
  return [unique(found), unique(denied).filter((code) => !found.includes(code))];
}

export const otherLabels = (codes: string[]): [string, string][] =>
  codes.filter((code) => code in OTHER).map((code) => [OTHER[code][0], OTHER[code][1]]);

/** Fields with readings and other observations from `transcript` merged in (merge_readings in readings.py).
 * Danger codes implied only by a replaced reading are dropped unless the speaker named symptoms this turn. */
export function mergeReadings<T extends { readings: Readings; other: string[]; symptoms: string[]; visit_type: string | null }>(
  fields: T, transcript: string, keepSymptoms = false,
): T {
  fields = { ...fields };
  const [found, denied] = otherIn(transcript);
  if (found.length || denied.length) fields.other = [...new Set([...(fields.other ?? []), ...found])].filter((code) => !denied.includes(code));
  const fresh = readingsIn(transcript);
  if (Object.keys(fresh).length) {
    const old = fields.readings ?? {};
    const stale = keepSymptoms ? [] : readingSymptoms(old, fields.visit_type);
    fields.readings = { ...old, ...fresh };
    fields.symptoms = (fields.symptoms ?? []).filter((code) => !stale.includes(code));
  }
  return fields;
}
