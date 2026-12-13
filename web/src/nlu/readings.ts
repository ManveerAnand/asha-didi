// Port of backend/app/nlu/readings.py: measured values an ASHA says aloud, and other observations.
import { normalizeToken } from "./lexicon.ts";
import { DAY_UNITS, MONTH_UNITS, parseNumber } from "./numbers.ts";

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
const BP = new RegExp(String.raw`(?:${BP_WORDS})${SEP}(\d{1,3})(?:\.(?<point>\d{1,2})(?!\d)|\.?\s*(?:(?<by>/|by|bai|bata|batta|bate|बाय|बटा|बटे|over)|(?<conj>पर|से|aur|और|-))\s*(?<low>\d{1,3}))?`, "giu");
// "diastole 90" or "neeche wala 90" names the one slot it fills; a BP cue before it must not take it for the systolic.
const DIA_WORDS = String.raw`diastol\w*|diastolic|dia|lower|neeche\s+wala|neeche\s+wali|niche\s+wala|डायस्टोल\w*|डायस्टोलिक|लोअर|नीचे\s+वाला|नीचे\s+वाली|निचला`;
const SYS_WORDS = String.raw`systol\w*|systolic|sys|upper|upar\s+wala|upar\s+wali|सिस्टोल\w*|सिस्टोलिक|अपर|ऊपर\s+वाला|ऊपर\s+वाली|ऊपरी`;
const BP_SLOTS: [keyof Readings, RegExp][] = ([["bp_dia", DIA_WORDS], ["bp_sys", SYS_WORDS]] as const).map(([key, words]) => [
  key, new RegExp(String.raw`(?<![\wऀ-ॿ])(?:${words})(?![a-zऀ-ॿ])${SEP}(\d{2,3})`, "giu"),
]);
const BARE_BP = /(?<!\d)(\d{2,3})\s*(?:\/|by|bai|bata|batta|bate|बाय|बटा|बटे|पर|over|से|-)\s*(\d{2,3})(?!\d)/iu;
const WEIGHT = new RegExp(`${NUM}\\s*(?:${WEIGHT_UNITS})(?![a-z])`, "giu");
const HB = new RegExp(`(?<![\\w\\u0900-\\u097f])(?:${HB_WORDS})(?![a-z\\u0900-\\u097f])${SEP}${NUM}`, "giu");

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

const HUNDRED = new Set(["sau", "सौ"]);
const HALF_PREFIX = new Set(["saade", "sadhe", "saadhe", "साढ़े", "साढे"]);
const POINT_WORDS = new Set(["point", "पॉइंट", "दशमलव"]);
const READING_CUES = new Set((
  "bp by bai over bukhar bukhaar fever temperature temp taapmaan tapman taap degree digri "
  + "kg kilo kilogram wajan vajan wazan vazan weight hb hemoglobin haemoglobin himoglobin "
  + "saans sans saas breath rr pad pads baar bar bata batta bate diastole diastolic systole systolic lower upper "
  + "बीपी बाय बटा बटे पर से बुखार तापमान ताप डिग्री किलो केजी किलोग्राम वजन वज़न एचबी हीमोग्लोबिन हिमोग्लोबिन "
  + "साँस सांस सास पैड बार"
).split(" "));
const SPLIT_TOKENS = /[^\s,;.!?।॥/:-]+|[\s,;.!?।॥/:-]+/gu;
const SEP_ONLY = /^[\s,;.!?।॥/:-]+$/u;
const isWord = (tok: string) => Boolean(tok) && !SEP_ONLY.test(tok);

export function spokenToDigits(text: string): string {
  let tokens = text.match(SPLIT_TOKENS) ?? [];
  let wordIdx = tokens.reduce<number[]>((acc, tok, i) => (isWord(tok) ? [...acc, i] : acc), []);
  if (!wordIdx.length) return text;

  const norm = (pos: number) => (pos >= 0 && pos < wordIdx.length ? normalizeToken(tokens[wordIdx[pos]]) : "");
  const rawLow = (pos: number) => (pos >= 0 && pos < wordIdx.length ? tokens[wordIdx[pos]].toLowerCase() : "");
  const nearCue = (pos: number) => {
    for (const delta of [-2, -1, 1, 2]) {
      const j = pos + delta;
      if (j >= 0 && j < wordIdx.length) {
        if (READING_CUES.has(rawLow(j)) || READING_CUES.has(norm(j))) return true;
        if (delta === -1 || delta === 1) {
          const lo = Math.min(wordIdx[pos], wordIdx[j]);
          const hi = Math.max(wordIdx[pos], wordIdx[j]);
          if (tokens.slice(lo + 1, hi).join("").includes("/")) return true;
        }
      }
    }
    return false;
  };

  for (let pos = 0; pos < wordIdx.length;) {
    const wRaw = rawLow(pos);
    const wNorm = norm(pos);
    if (wRaw === "dhai" || wRaw === "dhaai" || wRaw === "ढाई") {
      tokens[wordIdx[pos]] = "2.5";
      pos += 1;
      continue;
    }
    if (wRaw === "dedh" || wRaw === "डेढ़") {
      tokens[wordIdx[pos]] = "1.5";
      pos += 1;
      continue;
    }
    if (HALF_PREFIX.has(wRaw) || HALF_PREFIX.has(wNorm)) {
      const nxt = pos + 1 < wordIdx.length ? parseNumber(tokens[wordIdx[pos + 1]]) : null;
      if (nxt !== null && nxt >= 1 && nxt <= 99) {
        tokens[wordIdx[pos]] = `${nxt}.5`;
        for (let k = wordIdx[pos] + 1; k <= wordIdx[pos + 1]; k++) tokens[k] = "";
        pos += 2;
        continue;
      }
    }
    if (pos + 1 < wordIdx.length && HUNDRED.has(rawLow(pos + 1))) {
      const hundreds = parseNumber(tokens[wordIdx[pos]]);
      if (hundreds !== null && hundreds >= 1 && hundreds <= 9) {
        const rem = pos + 2 < wordIdx.length ? parseNumber(tokens[wordIdx[pos + 2]]) : null;
        if (rem !== null && rem >= 1 && rem <= 99) {
          tokens[wordIdx[pos]] = String(hundreds * 100 + rem);
          for (let k = wordIdx[pos] + 1; k <= wordIdx[pos + 2]; k++) tokens[k] = "";
          pos += 3;
          continue;
        }
        tokens[wordIdx[pos]] = String(hundreds * 100);
        for (let k = wordIdx[pos] + 1; k <= wordIdx[pos + 1]; k++) tokens[k] = "";
        pos += 2;
        continue;
      }
    }
    if (HUNDRED.has(wRaw) && nearCue(pos)) {
      tokens[wordIdx[pos]] = "100";
      pos += 1;
      continue;
    }
    pos += 1;
  }

  tokens = tokens.join("").match(SPLIT_TOKENS) ?? [];
  wordIdx = tokens.reduce<number[]>((acc, tok, i) => (isWord(tok) ? [...acc, i] : acc), []);
  for (let pos = 0; pos < wordIdx.length;) {
    const tok = tokens[wordIdx[pos]];
    if (pos + 2 < wordIdx.length && POINT_WORDS.has(rawLow(pos + 1))) {
      const left = parseNumber(tok);
      const right = parseNumber(tokens[wordIdx[pos + 2]]);
      if (left !== null && right !== null && right >= 0 && right <= 9) {
        tokens[wordIdx[pos]] = `${left}.${right}`;
        for (let k = wordIdx[pos] + 1; k <= wordIdx[pos + 2]; k++) tokens[k] = "";
        pos += 3;
        continue;
      }
    }
    if (!/^\d+$/.test(tok)) {
      const val = parseNumber(tok);
      if (val !== null && nearCue(pos)) {
        const nxtNorm = norm(pos + 1);
        if (!MONTH_UNITS.has(nxtNorm) && !DAY_UNITS.has(nxtNorm)) {
          tokens[wordIdx[pos]] = String(val);
        }
      }
    }
    pos += 1;
  }
  return tokens.join("");
}

const number = (text: string) => Number(text.replaceAll(" ", "").replace(/\s*(?:point|पॉइंट|दशमलव)\s*/giu, "."));
const round1 = (value: number) => Math.round(value * 10) / 10;

export function readingsIn(transcript: string): Readings {
  let text = spokenToDigits(transcript.replace(/[०-९]/g, (digit) => String(digit.charCodeAt(0) - 0x966)));
  const found: Readings = {};
  for (const match of text.matchAll(TEMPERATURE)) {
    let value = number(match[1] ?? match[2]);
    if (value >= 34 && value <= 43) value = round1(value * 9 / 5 + 32);
    if (value >= 93 && value <= 108) found.temp_f = value;
  }
  const slots: Readings = {};
  for (const [key, pattern] of BP_SLOTS) {
    for (const match of text.matchAll(pattern)) slots[key] = Number(match[1]);
    text = text.replace(pattern, " ");
  }
  for (const match of text.matchAll(BP)) {
    const high = Number(match[1]);
    const { point, by, low: lowText } = match.groups!;
    let low = Number(point ?? lowText ?? 0) || null;
    if (point || by) {
      // An explicit pair ("130 by 4", "1. by 90", STT's "130.4") is kept as heard: bounds.ts asks again.
      found.bp_sys = high;
      if (low !== null) found.bp_dia = low;
      continue;
    }
    if (low !== null && !(low >= 40 && low < high)) low = null; // "BP 130 aur 28 hafte": keep the top number
    if (high >= 70 && high <= 400) {
      found.bp_sys = high;
      if (low !== null) found.bp_dia = low;
      else delete found.bp_dia;
    }
  }
  Object.assign(found, slots);
  for (const match of text.matchAll(WEIGHT)) {
    const value = number(match[1]);
    if (value > 0) found.weight_kg = value; // out-of-range values are caught by bounds.ts and asked again
  }
  for (const match of text.matchAll(HB)) {
    const value = number(match[1]);
    if (value > 0) found.hb = value;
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

function bareReadingCorrection(transcript: string, old: Readings): Readings {
  if (!Object.keys(old).length) return {};
  const text = spokenToDigits(transcript.replace(/[०-९]/g, (digit) => String(digit.charCodeAt(0) - 0x966)));
  const wordsNorm = new Set((text.match(SPLIT_TOKENS) ?? []).filter(isWord).map(normalizeToken));
  for (const unit of wordsNorm) {
    if (MONTH_UNITS.has(unit) || DAY_UNITS.has(unit)) return {};
  }
  const bpMatch = text.match(BARE_BP);
  if (bpMatch && old.bp_sys !== undefined) {
    const high = Number(bpMatch[1]);
    const low = Number(bpMatch[2]);
    if (high >= 70 && high <= 250 && low >= 40 && low < high) {
      return { bp_sys: high, bp_dia: low };
    }
  }
  const nums = [...text.matchAll(new RegExp(NUM, "giu"))];
  if (nums.length !== 1) return {};
  const val = number(nums[0][1]);
  if (old.temp_f !== undefined) {
    const cand = val >= 34 && val <= 43 ? round1(val * 9 / 5 + 32) : val;
    if (cand >= 93 && cand <= 108) return { temp_f: cand };
  }
  if (old.mother_temp_f !== undefined) {
    const cand = val >= 34 && val <= 43 ? round1(val * 9 / 5 + 32) : val;
    if (cand >= 93 && cand <= 108) return { mother_temp_f: cand };
  }
  if (old.bp_sys !== undefined && val >= 40 && val <= 250 && Number.isInteger(val)) return { bp_sys: val }; // mergeReadings places it in the systolic or the diastolic slot
  if (old.weight_kg !== undefined && val >= 0.5 && val <= 150) return { weight_kg: val };
  if (old.hb !== undefined && val >= 3 && val <= 20) return { hb: val };
  return {};
}

/** A lone BP number updates the one slot it fits (the diastolic if it sits below the systolic), never both. */
function placeLoneBp(fresh: Readings, old: Readings): Readings {
  const { bp_sys: sys } = fresh, { bp_sys: oldSys, bp_dia: oldDia } = old;
  if (sys === undefined || fresh.bp_dia !== undefined || oldSys === undefined) return fresh;
  if (sys >= 40 && sys < oldSys && (oldDia === undefined || Math.abs(sys - oldDia) < Math.abs(sys - oldSys))) {
    const { bp_sys: _, ...rest } = fresh;
    return { ...rest, bp_dia: sys };
  }
  return fresh;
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
  // BP and Hb are the mother's: pregnant (ANC) or after delivery (HBNC visit). A newborn has neither reading.
  const mother = visitType === "ANC" || visitType === "HBNC";
  if (mother && ((sys ?? 0) >= 140 || (dia ?? 0) >= 90)) codes.push("high_bp");
  if (mother && sys !== undefined && sys < 90) codes.push("low_bp");
  if (mother && readings.hb !== undefined && readings.hb < 7) codes.push("severe_anaemia");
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
  const old = fields.readings ?? {};
  const direct = readingsIn(transcript);
  const fresh = placeLoneBp(Object.keys(direct).length ? direct : bareReadingCorrection(transcript, old), old);
  if (Object.keys(fresh).length) {
    const stale = keepSymptoms ? [] : readingSymptoms(old, fields.visit_type);
    fields.readings = { ...old, ...fresh };
    fields.symptoms = (fields.symptoms ?? []).filter((code) => !stale.includes(code));
  }
  return fields;
}
