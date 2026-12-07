// Port of backend/app/nlu/speech.py plus the draft shaping in routes.prepare_draft/draft_details.
import { applyCorrection, extract, type Extraction, type Fields, type NluHousehold } from "./extract.ts";
import { numberWordsHi, numberWordsRoman } from "./numbers.ts";
import { otherLabels, readingLabels, readingSymptoms } from "./readings.ts";

export interface Spoken { text: string; speech: string }

const SYMPTOM_LABELS: Record<string, [string, string]> = {
  swelling: ["sujan", "सूजन"],
  headache: ["sir dard", "सिर दर्द"],
  blurred_vision: ["dhundhla dikhna", "धुंधला दिखना"],
  bleeding: ["khoon aana", "खून आना"],
  fits: ["jhatke", "झटके"],
  high_fever: ["tez bukhar", "तेज़ बुखार"],
  severe_abdominal_pain: ["pet mein tez dard", "पेट में तेज़ दर्द"],
  reduced_fetal_movement: ["pet mein bachche ki kam halchal", "पेट में बच्चे की कम हलचल"],
  high_bp: ["BP zyada", "बीपी ज़्यादा"],
  fever: ["bukhar", "बुखार"],
  not_feeding: ["doodh nahi pee raha", "दूध नहीं पी रहा"],
  fast_breathing: ["tez saans", "तेज़ साँस"],
  cold_body: ["thanda badan", "ठंडा बदन"],
  jaundice: ["peelapan", "पीलापन"],
  lethargy: ["susti", "सुस्ती"],
  umbilical_infection: ["naabhi mein sankraman", "नाभि में संक्रमण"],
  excess_pads: ["5 se zyada pad", "पाँच से ज़्यादा पैड"],
  foul_discharge: ["badboodar srav", "बदबूदार स्राव"],
  maternal_fever: ["maa ko bukhar", "माँ को बुखार"],
  low_feeding: ["7 se kam baar doodh", "सात से कम बार दूध"],
  low_urine: ["6 se kam baar peshab", "छह से कम बार पेशाब"],
  very_low_weight: ["wajan 1.8 kilo se kam", "वज़न एक पॉइंट आठ किलो से कम"],
  chest_indrawing: ["pasli chalna", "पसली चलना"],
};
const SERVICE_LABELS: Record<string, [string, string]> = {
  ifa_tablets: ["iron ki goli di", "आयरन की गोली दी"],
  tt_injection: ["TT ka tika lagaya", "टीटी का टीका लगाया"],
  bp_check: ["BP check kiya", "बीपी जाँचा"],
  weight_check: ["vajan liya", "वज़न लिया"],
  vaccine_given: ["tika lagaya", "टीका लगाया"],
  fp_counselling: ["parivar niyojan samjhaya", "परिवार नियोजन समझाया"],
  fp_service_done: ["parivar niyojan ki seva ho gayi", "परिवार नियोजन की सेवा हो गई"],
  referral_slip: ["referral ki parchi di", "रेफ़रल की पर्ची दी"],
};
const VISIT_LABELS: Record<string, [string, string]> = {
  ANC: ["pregnancy ki jaanch", "गर्भावस्था की जाँच"],
  HBNC: ["navjaat ki ghar par jaanch", "नवजात की घर पर जाँच"],
  IMMUNISATION: ["tika lagane ki visit", "टीकाकरण की मुलाकात"],
  FP_REFERRAL: ["parivar niyojan ki visit", "परिवार नियोजन की मुलाकात"],
  OTHER: ["aam mulaqat", "सामान्य मुलाकात"],
};
const QUESTIONS: Record<string, [string, string]> = {
  beneficiary: ["Kiske ghar se aa rahi hain?", "किसके घर से आ रही हैं?"],
  visit_type: ["Kaunsi visit thi? Jaanch, teeka ya kuch aur?", "कौन सी मुलाकात थी? जाँच, टीका या कुछ और?"],
  pregnancy_month: ["Kaunsa mahina chal raha hai?", "कौन सा महीना चल रहा है?"],
  child_age_days: ["Bachcha kitne din ka hai?", "बच्चा कितने दिन का है?"],
};

const pair = (text: string, speech: string): Spoken => ({ text, speech });

export function childAge(days: number): [string, string] {
  if (days < 60) return [`${numberWordsRoman(days)} (${days}) din`, `${numberWordsHi(days)} दिन`];
  const total = Math.round(days * 12 / 365), years = Math.floor(total / 12), months = total % 12;
  if (!years) return [`${numberWordsRoman(months)} (${months}) mahine`, `${numberWordsHi(months)} महीने`];
  const text = [`${numberWordsRoman(years)} saal`, ...(months ? [`${numberWordsRoman(months)} mahine`] : [])];
  const speech = [`${numberWordsHi(years)} साल`, ...(months ? [`${numberWordsHi(months)} महीने`] : [])];
  return [text.join(" "), speech.join(" ")];
}

const join = (items: string[], conjunction: string) =>
  items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} ${conjunction} ${items.at(-1)}`;

// The readback as spoken parts, so offline playback can stitch one baked clip per part.
export function readbackParts(fields: Fields, household: NluHousehold | null): [string, string][] {
  const parts: [string, string][] = [];
  const name = fields.beneficiary_name ?? household?.name;
  if (name) parts.push([name, household?.name_hi || name]);
  const { visit_type: visitType, pregnancy_month: month, child_age_days: days } = fields;
  const readings = fields.readings ?? {};
  if (visitType === "ANC" && month !== null) {
    parts.push([`${numberWordsRoman(month)} (${month}) mahine pregnant`, `${numberWordsHi(month)} महीने की गर्भवती`]);
  } else if ((visitType === "HBNC" || visitType === "IMMUNISATION") && days !== null) {
    const [age, ageHi] = childAge(days);
    parts.push([`${age} ka bachcha`, `${ageHi} का बच्चा`]);
    if (visitType === "IMMUNISATION" && !fields.services_given.includes("vaccine_given")) parts.push(VISIT_LABELS[visitType]);
  } else if (visitType && visitType in VISIT_LABELS) parts.push(VISIT_LABELS[visitType]);

  const implied = readingSymptoms(readings, visitType);
  for (const labels of [
    // A measured value already says "bukhar"/"BP"; don't repeat the symptom it implies.
    fields.symptoms.filter((code) => code in SYMPTOM_LABELS && !implied.includes(code)).map((code) => SYMPTOM_LABELS[code]),
    readingLabels(readings),
    otherLabels(fields.other ?? []),
    fields.services_given.filter((code) => code in SERVICE_LABELS).map((code) => SERVICE_LABELS[code]),
  ]) {
    if (labels.length) parts.push([join(labels.map(([text]) => text), "aur"), join(labels.map(([, speech]) => speech), "और")]);
  }
  if (fields.referral_made && !fields.services_given.includes("referral_slip")) parts.push(["refer kiya", "रेफ़र किया"]);
  return parts;
}

export function readback(fields: Fields, household: NluHousehold | null): Spoken {
  const parts = readbackParts(fields, household);
  if (!parts.length) return pair("Wahan kya hua?", "वहाँ क्या हुआ?");
  return pair(`Maine likha: ${parts.map(([text]) => text).join(", ")}. Theek hai, likh doon?`,
    `मैंने लिखा: ${parts.map(([, speech]) => speech).join(", ")}। ठीक है, लिख दूँ?`);
}

export function questionFor(missing: string[], candidates: Extraction["candidates"]): Spoken | null {
  if (!missing.length) return null;
  if (missing[0] === "beneficiary" && candidates.length > 1) {
    return pair(`${join(candidates.map((c) => c.name), "ya")}?`, `${join(candidates.map((c) => c.name_hi || c.name), "या")}?`);
  }
  return missing[0] in QUESTIONS ? pair(...QUESTIONS[missing[0]]) : null;
}

export interface OfflineDraft extends Extraction { readback: Spoken; question: Spoken | null }

/** A draft like POST /visits/draft, or like a correction turn when `previous` fields are given. */
export function draftFrom(transcript: string, households: NluHousehold[], today = new Date(), previous?: Fields): OfflineDraft {
  const { fields, candidates, missing, low_confidence } = previous
    ? applyCorrection(previous, transcript, households) : extract(transcript, households, today);
  if (fields.visit_type !== null && fields.visit_type !== "ANC") fields.pregnancy_month = null;
  fields.symptoms = [...new Set([...fields.symptoms, ...readingSymptoms(fields.readings, fields.visit_type)])];
  const household = households.find((h) => h.id === fields.beneficiary_id) ?? null;
  const shown = household ? [] : candidates;
  return { fields, candidates: shown, missing, low_confidence, readback: readback(fields, household), question: questionFor(missing, shown) };
}
