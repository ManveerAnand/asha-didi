// Port of backend/app/nlu/readings.py: measured values an ASHA says aloud, and other observations.
export interface Readings { temp_f?: number; bp_sys?: number; bp_dia?: number; weight_kg?: number; hb?: number }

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
  return found;
}

export function readingSymptoms(readings: Readings, visitType: string | null): string[] {
  const { temp_f: temp, bp_sys: sys, bp_dia: dia } = readings;
  const codes: string[] = [];
  if ((visitType === "HBNC" || visitType === "IMMUNISATION") && temp !== undefined) {
    if (temp >= 99.5) codes.push("fever");
    else if (temp < 95.9) codes.push("cold_body");
  } else if (temp !== undefined && temp >= 102) codes.push("high_fever");
  if (visitType === "ANC" && ((sys ?? 0) >= 140 || (dia ?? 0) >= 90)) codes.push("high_bp");
  return codes;
}

export function readingLabels(readings: Readings): [string, string][] {
  const num = (value: number) => String(value);
  const labels: [string, string][] = [];
  if (readings.temp_f !== undefined) {
    const temp = num(readings.temp_f);
    labels.push(readings.temp_f >= 99.5 ? [`${temp} degree bukhar`, `${temp} डिग्री बुखार`] : [`taapmaan ${temp} degree`, `तापमान ${temp} डिग्री`]);
  }
  if (readings.bp_sys !== undefined) {
    const bp = readings.bp_dia !== undefined ? `${readings.bp_sys}/${readings.bp_dia}` : String(readings.bp_sys);
    labels.push([`BP ${bp}`, `बीपी ${bp.replace("/", " बाय ")}`]);
  }
  if (readings.weight_kg !== undefined) labels.push([`wajan ${num(readings.weight_kg)} kilo`, `वज़न ${num(readings.weight_kg)} किलो`]);
  if (readings.hb !== undefined) labels.push([`Hb ${num(readings.hb)}`, `एचबी ${num(readings.hb)}`]);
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
