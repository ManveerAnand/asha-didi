// Port of backend/app/nlu/speech.py plus the draft shaping in routes.prepare_draft/draft_details.
import { applyCorrection, extract, type Extraction, type Fields, type NluHousehold } from "./extract.ts";
import { CHECK, checkQuestion, contradiction, pregnancyProjection } from "./age.ts";
import { numberWordsHi, numberWordsRoman } from "./numbers.ts";
import { readingSymptoms } from "./readings.ts";
import { halfBpMarker, MISHEARD, misheardQuestion, screen, UNUSUAL_NOTE } from "./bounds.ts";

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
  low_bp: ["BP bahut kam", "बीपी बहुत कम"],
  severe_anaemia: ["Hb 7 se kam", "एचबी सात से कम"],
  breathlessness: ["saans lene mein takleef", "साँस लेने में तकलीफ़"],
  persistent_vomiting: ["baar baar ulti", "बार बार उल्टी"],
  water_leaking: ["paani toot kar behna", "पानी टूटकर बहना"],
  heavy_bleeding: ["bahut zyada khoon", "बहुत ज़्यादा खून"],
  baby_fits: ["bachche ko daure", "बच्चे को दौरे"],
  weak_cry: ["rona kamzor", "रोना कमज़ोर"],
  baby_bleeding: ["naak, munh ya potty se khoon", "नाक, मुँह या पॉटी से खून"],
  cord_bleeding: ["naal se khoon", "नाल से खून"],
  many_pustules: ["bahut phunsiyan", "बहुत फुंसियाँ"],
  eye_pus: ["aankh mein peep", "आँख में पीप"],
};

const VISIT_LABELS: Record<string, [string, string]> = {
  ANC: ["pregnancy ki jaanch", "गर्भावस्था की जाँच"],
  HBNC: ["navjaat ki ghar par jaanch", "नवजात की घर पर जाँच"],
  IMMUNISATION: ["tika lagane ki visit", "टीकाकरण की मुलाकात"],
  FP_REFERRAL: ["parivar niyojan ki visit", "परिवार नियोजन की मुलाकात"],
  OTHER: ["aam mulaqat", "सामान्य मुलाकात"],
};

export const READBACK_OPENERS: readonly [string, string][] = [
  ["Theek hai.", "ठीक है।"],
  ["Achha,", "अच्छा,"],
  ["", ""],
];

export const READBACK_CLOSERS: readonly [string, string][] = [
  ["Yahi likh doon?", "यही लिख दूँ?"],
  ["Likh doon?", "लिख दूँ?"],
  ["Sahi hai na?", "सही है न?"],
];

const ADULT_SURNAMES = new Set([
  "devi", "kumari", "bai", "bibi", "khatoon", "begum", "sharma", "verma", "singh", "yadav",
  "देवी", "कुमारी", "बाई", "बीबी", "खातून", "बेगम", "शर्मा", "वर्मा", "सिंह", "यादव",
]);

const DAY_ORDINALS: Record<number, [string, string]> = {
  1: ["pehla", "पहला"],
  2: ["doosra", "दूसरा"],
  3: ["teesra", "तीसरा"],
  4: ["chautha", "चौथा"],
  5: ["paanchvan", "पाँचवाँ"],
  6: ["chhatha", "छठा"],
  7: ["saatvan", "सातवाँ"],
  14: ["chaudahvan", "चौदहवाँ"],
  21: ["ikkeesvan", "इक्कीसवाँ"],
  28: ["atthaeesvan", "अट्ठाईसवाँ"],
  42: ["bayaaleesvan", "बयालीसवाँ"],
};

type SymptomClause = [string, string, string, string, string, string, "ko" | "baby" | "mother" | "bare"];
const SYMPTOM_CLAUSES: Record<string, SymptomClause> = {
  swelling: [
    "pairon mein sujan hai", "पैरों में सूजन है",
    "pairon mein sujan bhi hai", "पैरों में सूजन भी है",
    "sujan nahi hai", "सूजन नहीं है", "bare",
  ],
  headache: [
    "sir dard hai", "सिर दर्द है",
    "sir dard bhi hai", "सिर दर्द भी है",
    "sir dard nahi hai", "सिर दर्द नहीं है", "ko",
  ],
  blurred_vision: [
    "dhundhla dikh raha hai", "धुंधला दिख रहा है",
    "dhundhla bhi dikh raha hai", "धुंधला भी दिख रहा है",
    "dhundhla nahi dikh raha", "धुंधला नहीं दिख रहा", "ko",
  ],
  bleeding: [
    "khoon aa raha hai", "खून आ रहा है",
    "khoon bhi aa raha hai", "खून भी आ रहा है",
    "khoon nahi aa raha", "खून नहीं आ रहा", "ko",
  ],
  fits: [
    "daure pade hain", "दौरे पड़े हैं",
    "daure bhi pade hain", "दौरे भी पड़े हैं",
    "daure nahi pade", "दौरे नहीं पड़े", "ko",
  ],
  high_fever: [
    "tez bukhar hai", "तेज़ बुखार है",
    "tez bukhar bhi hai", "तेज़ बुखार भी है",
    "tez bukhar nahi hai", "तेज़ बुखार नहीं है", "ko",
  ],
  severe_abdominal_pain: [
    "pet mein tez dard hai", "पेट में तेज़ दर्द है",
    "pet mein tez dard bhi hai", "पेट में तेज़ दर्द भी है",
    "pet mein dard nahi hai", "पेट में दर्द नहीं है", "ko",
  ],
  reduced_fetal_movement: [
    "bachche ki halchal kam hai", "बच्चे की हलचल कम है",
    "bachche ki halchal bhi kam hai", "बच्चे की हलचल भी कम है",
    "bachche ki halchal theek hai", "बच्चे की हलचल ठीक है", "bare",
  ],
  high_bp: [
    "BP zyada hai", "बीपी ज़्यादा है",
    "BP zyada bhi hai", "बीपी ज़्यादा भी है",
    "BP theek hai", "बीपी ठीक है", "bare",
  ],
  fever: [
    "bukhar hai", "बुखार है",
    "bukhar bhi hai", "बुखार भी है",
    "bukhar nahi hai", "बुखार नहीं है", "ko",
  ],
  not_feeding: [
    "bachcha doodh nahi pee raha hai", "बच्चा दूध नहीं पी रहा है",
    "bachcha doodh bhi nahi pee raha hai", "बच्चा दूध भी नहीं पी रहा है",
    "bachcha theek se doodh pee raha hai", "बच्चा ठीक से दूध पी रहा है", "baby",
  ],
  fast_breathing: [
    "bachcha tez saans le raha hai", "बच्चा तेज़ साँस ले रहा है",
    "bachcha tez saans bhi le raha hai", "बच्चा तेज़ साँस भी ले रहा है",
    "saans theek chal rahi hai", "साँस ठीक चल रही है", "baby",
  ],
  cold_body: [
    "bachche ka badan thanda hai", "बच्चे का बदन ठंडा है",
    "bachche ka badan bhi thanda hai", "बच्चे का बदन भी ठंडा है",
    "badan thanda nahi hai", "बदन ठंडा नहीं है", "baby",
  ],
  jaundice: [
    "bachche mein peelapan hai", "बच्चे में पीलापन है",
    "peelapan bhi hai", "पीलापन भी है",
    "peelapan nahi hai", "पीलापन नहीं है", "baby",
  ],
  lethargy: [
    "bachcha bahut sust hai", "बच्चा बहुत सुस्त है",
    "bachcha sust bhi hai", "बच्चा सुस्त भी है",
    "susti nahi hai", "सुस्ती नहीं है", "baby",
  ],
  umbilical_infection: [
    "naabhi mein sankraman hai", "नाभि में संक्रमण है",
    "naabhi mein sankraman bhi hai", "नाभि में संक्रमण भी है",
    "naabhi theek hai", "नाभि ठीक है", "bare",
  ],
  excess_pads: [
    "din mein paanch se zyada pad bheeg rahe hain", "दिन में पाँच से ज़्यादा पैड भीग रहे हैं",
    "paanch se zyada pad bhi bheeg rahe hain", "पाँच से ज़्यादा पैड भी भीग रहे हैं",
    "zyada khoon nahi aa raha", "ज़्यादा खून नहीं आ रहा", "mother",
  ],
  foul_discharge: [
    "badboodar srav hai", "बदबूदार स्राव है",
    "badboodar srav bhi hai", "बदबूदार स्राव भी है",
    "badboodar srav nahi hai", "बदबूदार स्राव नहीं है", "mother",
  ],
  maternal_fever: [
    "maa ko bukhar hai", "माँ को बुखार है",
    "maa ko bukhar bhi hai", "माँ को बुखार भी है",
    "maa ko bukhar nahi hai", "माँ को बुखार नहीं है", "mother",
  ],
  low_feeding: [
    "bachcha saat se kam baar doodh pee raha hai", "बच्चा सात से कम बार दूध पी रहा है",
    "saat se kam baar doodh bhi pee raha hai", "सात से कम बार दूध भी पी रहा है",
    "bachcha theek se doodh pee raha hai", "बच्चा ठीक से दूध पी रहा है", "baby",
  ],
  low_urine: [
    "bachcha chhe se kam baar peshab kar raha hai", "बच्चा छह से कम बार पेशाब कर रहा है",
    "peshab bhi kam kar raha hai", "पेशाब भी कम कर रहा है",
    "peshab theek ho raha hai", "पेशाब ठीक हो रहा है", "baby",
  ],
  very_low_weight: [
    "bachche ka wajan bahut kam hai", "बच्चे का वज़न बहुत कम है",
    "wajan bhi bahut kam hai", "वज़न भी बहुत कम है",
    "wajan theek hai", "वज़न ठीक है", "baby",
  ],
  chest_indrawing: [
    "bachche ki pasli chal rahi hai", "बच्चे की पसली चल रही है",
    "pasli bhi chal rahi hai", "पसली भी चल रही है",
    "pasli nahi chal rahi", "पसली नहीं चल रही", "baby",
  ],
  low_bp: [
    "BP bahut kam hai", "बीपी बहुत कम है",
    "BP bhi bahut kam hai", "बीपी भी बहुत कम है",
    "BP theek hai", "बीपी ठीक है", "bare",
  ],
  severe_anaemia: [
    "khoon ki bahut kami hai", "खून की बहुत कमी है",
    "khoon ki bahut kami bhi hai", "खून की बहुत कमी भी है",
    "khoon ki kami nahi hai", "खून की कमी नहीं है", "mother",
  ],
  breathlessness: [
    "saans lene mein takleef hai", "साँस लेने में तकलीफ़ है",
    "saans lene mein takleef bhi hai", "साँस लेने में तकलीफ़ भी है",
    "saans lene mein takleef nahi hai", "साँस लेने में तकलीफ़ नहीं है", "ko",
  ],
  persistent_vomiting: [
    "baar baar ulti ho rahi hai", "बार बार उल्टी हो रही है",
    "baar baar ulti bhi ho rahi hai", "बार बार उल्टी भी हो रही है",
    "baar baar ulti nahi ho rahi", "बार बार उल्टी नहीं हो रही", "ko",
  ],
  water_leaking: [
    "paani toot kar beh raha hai", "पानी टूटकर बह रहा है",
    "paani toot kar bhi beh raha hai", "पानी टूटकर भी बह रहा है",
    "paani nahi beh raha", "पानी नहीं बह रहा", "ko",
  ],
  heavy_bleeding: [
    "bahut zyada khoon aa raha hai", "बहुत ज़्यादा खून आ रहा है",
    "bahut zyada khoon bhi aa raha hai", "बहुत ज़्यादा खून भी आ रहा है",
    "zyada khoon nahi aa raha", "ज़्यादा खून नहीं आ रहा", "ko",
  ],
  baby_fits: [
    "bachche ko daure pad rahe hain", "बच्चे को दौरे पड़ रहे हैं",
    "bachche ko daure bhi pad rahe hain", "बच्चे को दौरे भी पड़ रहे हैं",
    "daure nahi pad rahe", "दौरे नहीं पड़ रहे", "baby",
  ],
  weak_cry: [
    "bachche ka rona kamzor hai", "बच्चे का रोना कमज़ोर है",
    "rona bhi kamzor hai", "रोना भी कमज़ोर है",
    "rona theek hai", "रोना ठीक है", "baby",
  ],
  baby_bleeding: [
    "bachche ki naak, munh ya potty se khoon aa raha hai", "बच्चे की नाक, मुँह या पॉटी से खून आ रहा है",
    "naak, munh ya potty se khoon bhi aa raha hai", "नाक, मुँह या पॉटी से खून भी आ रहा है",
    "khoon nahi aa raha", "खून नहीं आ रहा", "baby",
  ],
  cord_bleeding: [
    "naal se khoon aa raha hai", "नाल से खून आ रहा है",
    "naal se khoon bhi aa raha hai", "नाल से खून भी आ रहा है",
    "naal se khoon nahi aa raha", "नाल से खून नहीं आ रहा", "bare",
  ],
  many_pustules: [
    "bachche ke badan par bahut phunsiyan hain", "बच्चे के बदन पर बहुत फुंसियाँ हैं",
    "bahut phunsiyan bhi hain", "बहुत फुंसियाँ भी हैं",
    "phunsiyan nahi hain", "फुंसियाँ नहीं हैं", "baby",
  ],
  eye_pus: [
    "bachche ki aankh mein peep hai", "बच्चे की आँख में पीप है",
    "aankh mein peep bhi hai", "आँख में पीप भी है",
    "aankh mein peep nahi hai", "आँख में पीप नहीं है", "baby",
  ],
};

type ServiceGrammar = ["dative" | "poss_m" | "state_f", string, string, string, string, string, string];
const SERVICE_GRAMMAR: Record<string, ServiceGrammar> = {
  ifa_tablets: ["dative", "iron ki goli", "आयरन की गोली", "di hai", "दी है", "bhi di hai", "भी दी है"],
  tt_injection: ["dative", "TT ka tika", "टीटी का टीका", "diya hai", "दिया है", "bhi diya hai", "भी दिया है"],
  vaccine_given: ["dative", "tika", "टीका", "diya hai", "दिया है", "bhi diya hai", "भी दिया है"],
  bp_check: ["poss_m", "BP", "बीपी", "check kiya hai", "जाँचा है", "bhi check kiya hai", "भी जाँचा है"],
  weight_check: ["poss_m", "wajan", "वज़न", "liya hai", "लिया है", "bhi liya hai", "भी लिया है"],
  fp_counselling: ["dative", "parivar niyojan ki salah", "परिवार नियोजन की सलाह", "di hai", "दी है", "bhi di hai", "भी दी है"],
  fp_service_done: ["state_f", "parivar niyojan ki seva", "परिवार नियोजन की सेवा", "ho gayi hai", "हो गई है", "bhi ho gayi hai", "भी हो गई है"],
  referral_slip: ["dative", "referral ki parchi", "रेफ़रल की पर्ची", "di hai", "दी है", "bhi di hai", "भी दी है"],
};

const OTHER_CLAUSES: Record<string, [string, string, string, string]> = {
  dizziness: ["chakkar aa rahe hain", "चक्कर आ रहे हैं", "chakkar bhi aa rahe hain", "चक्कर भी आ रहे हैं"],
  vomiting: ["ulti ho rahi hai", "उल्टी हो रही है", "ulti bhi ho rahi hai", "उल्टी भी हो रही है"],
  diarrhoea: ["dast ho rahe hain", "दस्त हो रहे हैं", "dast bhi ho rahe hain", "दस्त भी हो रहे हैं"],
  cough: ["khansi hai", "खाँसी है", "khansi bhi hai", "खाँसी भी है"],
  cold: ["sardi-zukaam hai", "सर्दी-ज़ुकाम है", "sardi-zukaam bhi hai", "सर्दी-ज़ुकाम भी है"],
  weakness: ["kamzori hai", "कमज़ोरी है", "kamzori bhi hai", "कमज़ोरी भी है"],
  anaemia: ["khoon ki kami hai", "खून की कमी है", "khoon ki kami bhi hai", "खून की कमी भी है"],
  rash: ["shareer par daane hain", "शरीर पर दाने हैं", "daane bhi hain", "दाने भी हैं"],
  ors_given: ["aapne ORS diya hai", "आपने ओआरएस दिया है", "ORS bhi diya hai", "ओआरएस भी दिया है"],
  zinc_given: ["aapne zinc ki goli di hai", "आपने ज़िंक की गोली दी है", "zinc ki goli bhi di hai", "ज़िंक की गोली भी दी है"],
  delivered: ["delivery ho gayi hai", "डिलीवरी हो गई है", "delivery bhi ho gayi hai", "डिलीवरी भी हो गई है"],
  home_delivery: ["delivery ghar par hui hai", "डिलीवरी घर पर हुई है", "delivery ghar par hui hai", "डिलीवरी घर पर हुई है"],
  csection: ["delivery operation se hui hai", "डिलीवरी ऑपरेशन से हुई है", "delivery operation se hui hai", "डिलीवरी ऑपरेशन से हुई है"],
};

const QUESTION_VARIANTS: Record<string, readonly [string, string][]> = {
  beneficiary: [
    ["Kiske ghar se aa rahi hain?", "किसके घर से आ रही हैं?"],
    ["Ye kis mahila ya parivar ki jaanch hai?", "ये किस महिला या परिवार की जाँच है?"],
    ["Kripaya naam bataiye, kiske ghar gayi thin?", "कृपया नाम बताइए, किसके घर गई थीं?"],
  ],
  visit_type: [
    ["Wahan kya jaanch ya seva di gayi?", "वहाँ क्या जाँच या सेवा दी गई?"],
    ["Is ghar mein kya kaam hua — jaanch, tika ya salah?", "इस घर में क्या काम हुआ — जाँच, टीका या सलाह?"],
    ["Aapne wahan kya dekha ya kya seva di?", "आपने वहाँ क्या देखा या क्या सेवा दी?"],
  ],
  pregnancy_month: [
    ["Unka kaunsa mahina chal raha hai?", "उनका कौन सा महीना चल रहा है?"],
    ["Wo kitne mahine se garbhvati hain?", "वो कितने महीने से गर्भवती हैं?"],
    ["Garbh ka kaunsa mahina hai, bataiye?", "गर्भ का कौन सा महीना है, बताइए?"],
  ],
  child_age_days: [
    ["Bachcha abhi kitne din ka hai?", "बच्चा अभी कितने दिन का है?"],
    ["Bachche ka janm kitne din pehle hua tha?", "बच्चे का जन्म कितने दिन पहले हुआ था?"],
    ["Aaj bachche ka kaunsa din hai?", "आज बच्चे का कौन सा दिन है?"],
  ],
};

const pair = (text: string, speech: string): Spoken => ({ text, speech });

function pickVariant(
  variants: readonly [string, string][],
  opts: { lastText?: string | null; lastSpeech?: string | null; preferred?: number } = {},
): [string, string] {
  if (!variants.length) return ["", ""];
  const start = (opts.preferred ?? 0) % variants.length;
  for (let offset = 0; offset < variants.length; offset++) {
    const cand = variants[(start + offset) % variants.length];
    if ((opts.lastText != null && cand[0] === opts.lastText)
      || (opts.lastSpeech != null && cand[1] === opts.lastSpeech)) continue;
    return cand;
  }
  return variants[start];
}

function spokenNumber(value: number): [string, string] {
  if (Number.isInteger(value)) return [String(value), numberWordsHi(value)];
  const whole = Math.floor(value);
  const tenth = Math.round((value - whole) * 10);
  if (tenth === 5) {
    if (whole === 1) return ["dedh (1.5)", "डेढ़"];
    if (whole === 2) return ["dhai (2.5)", "ढाई"];
    if (whole >= 3 && whole <= 99) return [`saade ${numberWordsRoman(whole)} (${whole}.5)`, `साढ़े ${numberWordsHi(whole)}`];
  }
  return [String(value), `${numberWordsHi(whole)} पॉइंट ${numberWordsHi(tenth)}`];
}

function bpSpoken(readings: NonNullable<Fields["readings"]>): [string, string] {
  const sys = readings.bp_sys!;
  if (readings.bp_dia !== undefined) {
    return [`${sys}/${readings.bp_dia}`, `${numberWordsHi(sys)} बाय ${numberWordsHi(readings.bp_dia)}`];
  }
  return [String(sys), numberWordsHi(sys)];
}

function tempSpoken(temp: number): [string, string] {
  if (Number.isInteger(temp)) return [String(temp), numberWordsHi(temp)];
  const whole = Math.floor(temp);
  const tenth = Math.round((temp - whole) * 10);
  return [String(temp), `${numberWordsHi(whole)} पॉइंट ${numberWordsHi(tenth)}`];
}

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

type PersonRef = { hasName: boolean; isChildNamed: boolean; refRo: string; refHi: string };

function personRef(fields: Fields, household: NluHousehold | null): PersonRef {
  const rawRo = (fields.beneficiary_name ?? household?.name ?? "").trim();
  const rawHi = (household?.name_hi || rawRo).trim();
  const firstRo = rawRo ? rawRo.split(/\s+/)[0] : "";
  const firstHi = rawHi ? rawHi.split(/\s+/)[0] : "";
  const tokensLower = new Set([...rawRo.split(/\s+/).map((w) => w.toLowerCase()), ...rawHi.split(/\s+/)]);
  let hasAdultSurname = false;
  for (const tok of tokensLower) if (ADULT_SURNAMES.has(tok)) hasAdultSurname = true;
  const category = household?.category;
  const isChildNamed = Boolean(
    firstRo && !hasAdultSurname && (
      category === "child"
      || (!household && fields.visit_type === "IMMUNISATION" && fields.child_age_days !== null)
    ),
  );
  if (!firstRo) return { hasName: false, isChildNamed: false, refRo: "", refHi: "" };
  if (isChildNamed) return { hasName: true, isChildNamed: true, refRo: firstRo, refHi: firstHi };
  return { hasName: true, isChildNamed: false, refRo: `${firstRo} ji`, refHi: `${firstHi} जी` };
}

const RULE_LEADS: Record<string, [string, string, "mother" | "baby"]> = {
  low_bp: ["BP bahut kam hona", "बीपी बहुत कम होना", "mother"],
  pnc_high_bp: ["Prasav ke baad BP zyada hona", "प्रसव के बाद बीपी ज़्यादा होना", "mother"],
  severe_anaemia: ["Hb 7 se kam hona", "एचबी सात से कम होना", "mother"],
  breathlessness: ["Saans lene mein takleef", "साँस लेने में तकलीफ़", "mother"],
  persistent_vomiting: ["Har baar ulti ho jana", "हर बार उल्टी हो जाना", "mother"],
  water_leaking: ["Pregnancy mein paani toot kar behna", "गर्भावस्था में पानी टूटकर बहना", "mother"],
  headache_blurred: ["Sir dard ke saath dhundhla dikhna", "सिर दर्द के साथ धुंधला दिखना", "mother"],
  pnc_abdominal_pain: ["Prasav ke baad pet mein tez dard", "प्रसव के बाद पेट में तेज़ दर्द", "mother"],
  heavy_bleeding: ["Prasav ke baad bahut zyada khoon aana", "प्रसव के बाद बहुत ज़्यादा खून आना", "mother"],
  baby_fits: ["Bachche ko daure padna", "बच्चे को दौरे पड़ना", "baby"],
  weak_cry: ["Bachche ka rona kamzor ya band hona", "बच्चे का रोना कमज़ोर या बंद होना", "baby"],
  baby_vomiting: ["Bachche ko baar baar ulti hona", "बच्चे को बार बार उल्टी होना", "baby"],
  baby_bleeding: ["Bachche ki naak munh ya potty se khoon aana", "बच्चे की नाक मुँह या पॉटी से खून आना", "baby"],
  cord_bleeding: ["Naal se khoon aana", "नाल से खून आना", "baby"],
  many_pustules: ["Bachche ke badan par bahut phunsiyan ya bada phoda", "बच्चे के बदन पर बहुत फुंसियाँ या बड़ा फोड़ा", "baby"],
  eye_pus: ["Bachche ki aankh mein peep", "बच्चे की आँख में पीप", "baby"],
};

function activeDanger(fields: Fields): [string | null, string[], string] {
  const visitType = fields.visit_type;
  const symptoms = fields.symptoms ?? [];
  const readings = fields.readings ?? {};
  const symSet = new Set(symptoms);
  const age = fields.child_age_days;

  if (visitType === "ANC") {
    if (symSet.has("high_bp")) return ["high_bp", ["high_bp"], "phc"];
    if (symSet.has("bleeding")) return ["bleeding", ["bleeding"], "phc"];
    if (symSet.has("fits")) return ["fits", ["fits"], "phc"];
    if (symSet.has("swelling") && symSet.has("headache")) return ["swelling_headache", ["swelling", "headache"], "phc"];
    if (symSet.has("swelling") && symSet.has("blurred_vision")) return ["swelling_blurred", ["swelling", "blurred_vision"], "phc"];
    if (symSet.has("high_fever")) return ["high_fever", ["high_fever"], "phc"];
    if (symSet.has("severe_abdominal_pain")) return ["severe_abdominal_pain", ["severe_abdominal_pain"], "phc"];
    if (symSet.has("reduced_fetal_movement")) return ["reduced_fetal_movement", ["reduced_fetal_movement"], "phc"];
    if (symSet.has("low_bp")) return ["low_bp", ["low_bp"], "phc"];
    if (symSet.has("headache") && symSet.has("blurred_vision")) return ["headache_blurred", ["headache", "blurred_vision"], "phc"];
    for (const code of ["severe_anaemia", "breathlessness", "persistent_vomiting", "water_leaking"]) {
      if (symSet.has(code)) return [code, [code], "phc"];
    }
  } else if (visitType === "HBNC" || visitType === "IMMUNISATION") {
    if (visitType === "HBNC") {
      if (symSet.has("fits")) return ["pnc_fits", ["fits"], "phc"];
      if (symSet.has("high_fever") || (readings.mother_temp_f ?? 0) > 102) {
        return ["pnc_high_fever", ["high_fever", "maternal_fever"].filter((c) => symSet.has(c)), "phc"];
      }
      if (symSet.has("excess_pads")) return ["excess_pads", ["excess_pads"], "phc"];
      if (symSet.has("foul_discharge") && (symSet.has("maternal_fever") || symSet.has("high_fever") || symSet.has("fever"))) {
        return ["pnc_sepsis", ["foul_discharge", "maternal_fever", "high_fever", "fever"].filter((c) => symSet.has(c)), "phc"];
      }
      if (symSet.has("heavy_bleeding")) return ["heavy_bleeding", ["heavy_bleeding"], "phc"];
      if (symSet.has("high_bp")) return ["pnc_high_bp", ["high_bp"], "phc"];
      for (const code of ["low_bp", "severe_anaemia", "breathlessness"]) {
        if (symSet.has(code)) return [code, [code], "phc"];
      }
      if (symSet.has("severe_abdominal_pain")) return ["pnc_abdominal_pain", ["severe_abdominal_pain"], "phc"];
      if (symSet.has("headache") && symSet.has("blurred_vision")) return ["headache_blurred", ["headache", "blurred_vision"], "phc"];
    }
    // Newborn danger signs that have no reading behind them.
    for (const code of ["baby_fits", "weak_cry", "baby_bleeding", "cord_bleeding"]) {
      if (symSet.has(code)) return [code, [code], "phc"];
    }
    if (symSet.has("chest_indrawing")) return ["chest_indrawing", ["chest_indrawing"], "sncu"];
    if (symSet.has("very_low_weight")) return ["very_low_weight", ["very_low_weight"], "sncu"];
    if (symSet.has("low_feeding")) return ["low_feeding", ["low_feeding"], "sncu"];
    if (symSet.has("fever")) return ["newborn_fever", ["fever"], "phc"];
    if (symSet.has("not_feeding")) return ["not_feeding", ["not_feeding"], "phc"];
    if (symSet.has("fast_breathing")) return ["fast_breathing", ["fast_breathing"], "phc"];
    if (symSet.has("cold_body")) return ["cold_body", ["cold_body"], "phc"];
    if (symSet.has("lethargy")) return ["lethargy", ["lethargy"], "phc"];
    if (symSet.has("umbilical_infection")) return ["umbilical_infection", ["umbilical_infection"], "phc"];
    if (symSet.has("jaundice") && age !== null && (age <= 1 || (age >= 14 && age <= 42))) return ["jaundice", ["jaundice"], "phc"];
    if (symSet.has("persistent_vomiting")) return ["baby_vomiting", ["persistent_vomiting"], "phc"];
    for (const code of ["many_pustules", "eye_pus"]) {
      if (symSet.has(code)) return [code, [code], "phc"];
    }
    if (symSet.has("low_urine")) return ["low_urine", ["low_urine"], "counsel"];
  }
  return [null, [], ""];
}

function dangerLead(
  kind: string,
  person: PersonRef,
  readings: NonNullable<Fields["readings"]>,
): [[string, string], [string, string], Set<string>] {
  const { hasName, refRo, refHi, isChildNamed } = person;
  const consumed = new Set<string>();

  const motherKa = (): [string, string] => hasName ? [`${refRo} ka`, `${refHi} का`] : ["Unka", "उनका"];
  const motherKo = (): [string, string] => hasName ? [`${refRo} ko`, `${refHi} को`] : ["Unhe", "उन्हें"];
  const babyKo = (): [string, string] => !hasName ? ["Bachche ko", "बच्चे को"] : isChildNamed ? [`${refRo} ko`, `${refHi} को`] : [`${refRo} ke bachche ko`, `${refHi} के बच्चे को`];
  const babyKa = (): [string, string] => !hasName ? ["Bachche ka", "बच्चे का"] : isChildNamed ? [`${refRo} ka`, `${refHi} का`] : [`${refRo} ke bachche ka`, `${refHi} के बच्चे का`];
  const babyKi = (): [string, string] => !hasName ? ["Bachche ki", "बच्चे की"] : isChildNamed ? [`${refRo} ki`, `${refHi} की`] : [`${refRo} ke bachche ki`, `${refHi} के बच्चे की`];
  const babyNom = (): [string, string] => !hasName ? ["Bachcha", "बच्चा"] : isChildNamed ? [refRo, refHi] : [`${refRo} ka bachcha`, `${refHi} का बच्चा`];

  const lead = RULE_LEADS[kind];
  if (lead) {
    const [condRo, condHi, who] = lead;
    const [koRo, koHi] = who === "mother" ? motherKo() : babyKo();
    return [
      [`${condRo} khatre ka sanket hai`, `${condHi} ख़तरे का संकेत है`],
      [`${koRo} aaj hi PHC le jaiye`, `${koHi} आज ही पीएचसी ले जाइए`],
      consumed,
    ];
  }

  if (kind === "high_bp") {
    const [kaRo, kaHi] = motherKa();
    if (readings.bp_sys !== undefined) {
      consumed.add("bp_sys"); consumed.add("bp_dia");
      const [bpRo, bpHi] = bpSpoken(readings);
      return [
        [`${kaRo} BP ${bpRo} aaya hai`, `${kaHi} बीपी ${bpHi} आया है`],
        ["Ye zyada hai, khatre ka sanket hai, unhe aaj hi PHC le jaiye", "ये ज़्यादा है, ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
        consumed,
      ];
    }
    return [
      [`${kaRo} BP zyada hai`, `${kaHi} बीपी ज़्यादा है`],
      ["Garbhavastha mein BP zyada hona khatre ka sanket hai, unhe aaj hi PHC le jaiye", "गर्भावस्था में बीपी ज़्यादा होना ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "bleeding") {
    const [koRo, koHi] = motherKo();
    return [
      [`${koRo} khoon aa raha hai`, `${koHi} खून आ रहा है`],
      ["Garbhavastha mein khoon aana khatre ka sanket hai, unhe aaj hi PHC le jaiye", "गर्भावस्था में खून आना ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "fits") {
    const [koRo, koHi] = motherKo();
    return [
      [`${koRo} daure pade hain`, `${koHi} दौरे पड़े हैं`],
      ["Garbhavastha mein daure padna khatre ka sanket hai, unhe aaj hi PHC le jaiye", "गर्भावस्था में दौरे पड़ना ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "swelling_headache") {
    const [koRo, koHi] = motherKo();
    return [
      [`${koRo} pairon mein sujan aur sir dard hai`, `${koHi} पैरों में सूजन और सिर दर्द है`],
      ["Garbhavastha mein sujan aur sir dard khatre ka sanket hai, unhe aaj hi PHC le jaiye", "गर्भावस्था में सूजन और सिर दर्द ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "swelling_blurred") {
    const [koRo, koHi] = motherKo();
    return [
      [`${koRo} pairon mein sujan aur dhundhla dikh raha hai`, `${koHi} पैरों में सूजन और धुंधला दिख रहा है`],
      ["Garbhavastha mein ye khatre ka sanket hai, unhe aaj hi PHC le jaiye", "गर्भावस्था में ये ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "high_fever") {
    const [koRo, koHi] = motherKo();
    if (readings.temp_f !== undefined) {
      consumed.add("temp_f");
      const [tRo, tHi] = tempSpoken(readings.temp_f);
      return [
        [`${koRo} bukhar ${tRo} tha`, `${koHi} बुखार ${tHi} था`],
        ["Ye tez bukhar hai, khatre ka sanket hai, unhe aaj hi PHC le jaiye", "ये तेज़ बुखार है, ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
        consumed,
      ];
    }
    return [
      [`${koRo} tez bukhar hai`, `${koHi} तेज़ बुखार है`],
      ["Garbhavastha mein tez bukhar khatre ka sanket hai, unhe aaj hi PHC le jaiye", "गर्भावस्था में तेज़ बुखार ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "severe_abdominal_pain") {
    const [koRo, koHi] = motherKo();
    return [
      [`${koRo} pet mein tez dard hai`, `${koHi} पेट में तेज़ दर्द है`],
      ["Garbhavastha mein pet mein tez dard khatre ka sanket hai, unhe aaj hi PHC le jaiye", "गर्भावस्था में पेट में तेज़ दर्द ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "reduced_fetal_movement") {
    const [keRo, keHi]: [string, string] = hasName ? [`${refRo} ke`, `${refHi} के`] : ["Unke", "उनके"];
    return [
      [`${keRo} pet mein bachche ki halchal kam hai`, `${keHi} पेट में बच्चे की हलचल कम है`],
      ["Ye khatre ka sanket hai, unhe aaj hi PHC le jaiye", "ये ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "pnc_fits") {
    const [koRo, koHi] = motherKo();
    return [
      [`${koRo} daure pade hain`, `${koHi} दौरे पड़े हैं`],
      ["Prasav ke baad daure padna khatre ka sanket hai, unhe aaj hi PHC le jaiye", "प्रसव के बाद दौरे पड़ना ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "pnc_high_fever") {
    const [koRo, koHi] = motherKo();
    let finding: [string, string];
    if (readings.mother_temp_f !== undefined) {
      consumed.add("mother_temp_f");
      const [tRo, tHi] = tempSpoken(readings.mother_temp_f);
      finding = [`${koRo} bukhar ${tRo} tha`, `${koHi} बुखार ${tHi} था`];
    } else {
      finding = [`${koRo} tez bukhar hai`, `${koHi} तेज़ बुखार है`];
    }
    return [
      finding,
      ["Prasav ke baad tez bukhar khatre ka sanket hai, unhe aaj hi PHC le jaiye", "प्रसव के बाद तेज़ बुखार ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "excess_pads") {
    const [keRo, keHi]: [string, string] = hasName ? [`${refRo} ke`, `${refHi} के`] : ["Maa ke", "माँ के"];
    let finding: [string, string];
    if (readings.pads_per_day !== undefined) {
      consumed.add("pads_per_day");
      const n = readings.pads_per_day;
      finding = [`${keRo} din mein ${n} pad bheeg rahe hain`, `${keHi} दिन में ${numberWordsHi(n)} पैड भीग रहे हैं`];
    } else {
      finding = [`${keRo} din mein paanch se zyada pad bheeg rahe hain`, `${keHi} दिन में पाँच से ज़्यादा पैड भीग रहे हैं`];
    }
    return [
      finding,
      ["Ye zyada hai, khatre ka sanket hai, unhe aaj hi PHC le jaiye", "ये ज़्यादा है, ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "pnc_sepsis") {
    const [koRo, koHi] = motherKo();
    if (readings.mother_temp_f !== undefined) consumed.add("mother_temp_f");
    return [
      [`${koRo} badboodar srav aur bukhar hai`, `${koHi} बदबूदार स्राव और बुखार है`],
      ["Ye khatre ka sanket hai, unhe aaj hi PHC le jaiye", "ये ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "chest_indrawing") {
    const [kiRo, kiHi] = babyKi();
    return [
      [`${kiRo} pasli chal rahi hai`, `${kiHi} पसली चल रही है`],
      ["Ye khatre ka sanket hai, bachche ko aaj hi SNCU le jaiye", "ये ख़तरे का संकेत है, बच्चे को आज ही एसएनसीयू ले जाइए"],
      consumed,
    ];
  }
  if (kind === "very_low_weight") {
    const [kaRo, kaHi] = babyKa();
    let finding: [string, string];
    if (readings.weight_kg !== undefined) {
      consumed.add("weight_kg");
      const [wRo, wHi] = spokenNumber(readings.weight_kg);
      finding = [`${kaRo} wajan ${wRo} kilo hai`, `${kaHi} वज़न ${wHi} किलो है`];
    } else {
      finding = [`${kaRo} wajan bahut kam hai`, `${kaHi} वज़न बहुत कम है`];
    }
    return [
      finding,
      ["Ye bahut kam hai, khatre ka sanket hai, bachche ko aaj hi SNCU le jaiye", "ये बहुत कम है, ख़तरे का संकेत है, बच्चे को आज ही एसएनसीयू ले जाइए"],
      consumed,
    ];
  }
  if (kind === "low_feeding") {
    const [nomRo, nomHi] = babyNom();
    let finding: [string, string];
    if (readings.feeds_per_day !== undefined) {
      consumed.add("feeds_per_day");
      const n = readings.feeds_per_day;
      finding = [`${nomRo} din mein sirf ${n} baar doodh pee raha hai`, `${nomHi} दिन में सिर्फ़ ${numberWordsHi(n)} बार दूध पी रहा है`];
    } else {
      finding = [`${nomRo} saat se kam baar doodh pee raha hai`, `${nomHi} सात से कम बार दूध पी रहा है`];
    }
    return [
      finding,
      ["Ye kam hai, khatre ka sanket hai, bachche ko aaj hi SNCU le jaiye", "ये कम है, ख़तरे का संकेत है, बच्चे को आज ही एसएनसीयू ले जाइए"],
      consumed,
    ];
  }
  if (kind === "newborn_fever") {
    const [koRo, koHi] = babyKo();
    let finding: [string, string];
    if (readings.temp_f !== undefined) {
      consumed.add("temp_f");
      const [tRo, tHi] = tempSpoken(readings.temp_f);
      finding = [`${koRo} bukhar ${tRo} tha`, `${koHi} बुखार ${tHi} था`];
    } else {
      finding = [`${koRo} bukhar hai`, `${koHi} बुखार है`];
    }
    return [
      finding,
      ["Navjaat ko bukhar khatre ka sanket hai, bachche ko aaj hi PHC le jaiye", "नवजात को बुखार ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "not_feeding") {
    const [nomRo, nomHi] = babyNom();
    return [
      [`${nomRo} doodh nahi pee raha hai`, `${nomHi} दूध नहीं पी रहा है`],
      ["Doodh na peena khatre ka sanket hai, bachche ko aaj hi PHC le jaiye", "दूध न पीना ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "fast_breathing") {
    if (readings.rr !== undefined) {
      consumed.add("rr");
      const [kiRo, kiHi] = babyKi();
      const n = readings.rr;
      return [
        [`${kiRo} saans ${n} prati minute hai`, `${kiHi} साँस ${numberWordsHi(n)} प्रति मिनट है`],
        ["Ye tez hai, khatre ka sanket hai, bachche ko aaj hi PHC le jaiye", "ये तेज़ है, ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"],
        consumed,
      ];
    }
    const [nomRo, nomHi] = babyNom();
    return [
      [`${nomRo} tez saans le raha hai`, `${nomHi} तेज़ साँस ले रहा है`],
      ["Tez saans lena khatre ka sanket hai, bachche ko aaj hi PHC le jaiye", "तेज़ साँस लेना ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "cold_body") {
    const [kaRo, kaHi] = babyKa();
    let finding: [string, string];
    if (readings.temp_f !== undefined) {
      consumed.add("temp_f");
      const [tRo, tHi] = tempSpoken(readings.temp_f);
      finding = [`${kaRo} taapmaan ${tRo} tha`, `${kaHi} तापमान ${tHi} था`];
    } else {
      finding = [`${kaRo} badan thanda hai`, `${kaHi} बदन ठंडा है`];
    }
    return [
      finding,
      ["Badan thanda hona khatre ka sanket hai, bachche ko aaj hi PHC le jaiye", "बदन ठंडा होना ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "lethargy") {
    const [nomRo, nomHi] = babyNom();
    return [
      [`${nomRo} bahut sust hai`, `${nomHi} बहुत सुस्त है`],
      ["Bachche ka bahut sust hona khatre ka sanket hai, bachche ko aaj hi PHC le jaiye", "बच्चे का बहुत सुस्त होना ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "umbilical_infection") {
    const [kiRo, kiHi] = babyKi();
    return [
      [`${kiRo} naabhi mein sankraman hai`, `${kiHi} नाभि में संक्रमण है`],
      ["Naabhi mein sankraman khatre ka sanket hai, bachche ko aaj hi PHC le jaiye", "नाभि में संक्रमण ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  if (kind === "jaundice") {
    const [nomRo, nomHi] = babyNom();
    return [
      [`${nomRo} peela pad gaya hai`, `${nomHi} पीला पड़ गया है`],
      ["Ye peelapan khatre ka sanket hai, bachche ko aaj hi PHC le jaiye", "ये पीलापन ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"],
      consumed,
    ];
  }
  const [nomRo, nomHi] = babyNom();
  let finding: [string, string];
  if (readings.urine_per_day !== undefined) {
    consumed.add("urine_per_day");
    const n = readings.urine_per_day;
    finding = [`${nomRo} din mein ${n} baar peshab kar raha hai`, `${nomHi} दिन में ${numberWordsHi(n)} बार पेशाब कर रहा है`];
  } else {
    finding = [`${nomRo} chhe se kam baar peshab kar raha hai`, `${nomHi} छह से कम बार पेशाब कर रहा है`];
  }
  return [
    finding,
    ["Ye kam hai, unhe har do ghante doodh pilane ki salah dijiye", "ये कम है, उन्हें हर दो घंटे दूध पिलाने की सलाह दीजिए"],
    consumed,
  ];
}

function joinClauses(clauses: [string, string][], useAur = true): [string, string] {
  if (!clauses.length) return ["", ""];
  if (clauses.length === 1) return clauses[0];
  if (!useAur) return [clauses.map((c) => c[0]).join(", "), clauses.map((c) => c[1]).join(", ")];
  if (clauses.length === 2) return [`${clauses[0][0]}, aur ${clauses[1][0]}`, `${clauses[0][1]}, और ${clauses[1][1]}`];
  const headRo = clauses.slice(0, -1).map((c) => c[0]).join(", ");
  const headHi = clauses.slice(0, -1).map((c) => c[1]).join(", ");
  return [`${headRo}, aur ${clauses.at(-1)![0]}`, `${headHi}, और ${clauses.at(-1)![1]}`];
}

const wordCount = (text: string) => text.replace(/,/g, " ").split(/\s+/).filter(Boolean).length;
const capitalizeFirst = (text: string) => text ? text[0].toUpperCase() + text.slice(1) : text;

function chunkSentences(
  clauses: [string, string][],
  opts: { prefixAur?: boolean; omitAurForBhi?: boolean; maxWords?: number } = {},
): [string, string][] {
  if (!clauses.length) return [];
  const maxWords = opts.maxWords ?? 24;
  const useAur = !opts.omitAurForBhi;
  let [combinedRo, combinedHi] = joinClauses(clauses, useAur);
  if (opts.prefixAur) {
    combinedRo = `Aur ${combinedRo}`;
    combinedHi = `और ${combinedHi}`;
  }
  if (clauses.length <= 1 || wordCount(combinedHi) <= maxWords) {
    return [[capitalizeFirst(combinedRo), combinedHi]];
  }
  const sentences: [string, string][] = [];
  let idx = 0;
  while (idx < clauses.length) {
    const group: [string, string][] = [clauses[idx++]];
    while (idx < clauses.length) {
      const cand: [string, string][] = [...group, clauses[idx]];
      const [, candHi] = joinClauses(cand, true);
      const extra = opts.prefixAur && !sentences.length ? 1 : 0;
      if (wordCount(candHi) + extra <= 20) {
        group.push(clauses[idx++]);
      } else break;
    }
    let [ro, hi] = joinClauses(group, true);
    if (opts.prefixAur && !sentences.length) {
      ro = `Aur ${ro}`;
      hi = `और ${hi}`;
    }
    sentences.push([capitalizeFirst(ro), hi]);
  }
  return sentences;
}

export interface ReadbackOptions {
  opener?: [string, string];
  closer?: [string, string];
  lastOpener?: string | null;
  lastCloser?: string | null;
  negatedSymptoms?: string[];
  today?: Date;
}

export function readback(fields: Fields, household: NluHousehold | null, opts: ReadbackOptions = {}): Spoken {
  const person = personRef(fields, household);
  const { hasName, isChildNamed, refRo, refHi } = person;
  const { visit_type: visitType, pregnancy_month: month, child_age_days: days } = fields;
  const readings = fields.readings ?? {};
  const symptoms = fields.symptoms ?? [];
  const services = fields.services_given ?? [];
  const other = fields.other ?? [];
  const negated = opts.negatedSymptoms ?? [];

  const isBabyVisit = visitType === "HBNC" || (visitType === "IMMUNISATION" && (!hasName || !isChildNamed));
  const [dangerKind, consumedDangerSymptoms] = activeDanger(fields);
  const hasDanger = dangerKind !== null;
  const consumedDangerSet = new Set(consumedDangerSymptoms);

  const opener = opts.opener ?? pickVariant(READBACK_OPENERS, {
    lastSpeech: opts.lastOpener,
    preferred: hasDanger ? 1 : visitType === "HBNC" ? 2 : 0,
  });
  const closer = opts.closer ?? pickVariant(READBACK_CLOSERS, {
    lastSpeech: opts.lastCloser,
    preferred: 0,
  });

  const sentences: [string, string][] = [];
  let mentioned = false;
  let consumedReadings = new Set<string>();

  if (hasDanger) {
    const [finding, reasonAction, consumed] = dangerLead(dangerKind, person, readings);
    consumedReadings = consumed;
    mentioned = hasName;
    sentences.push(finding, reasonAction);
  }

  const possM = (forBaby = false): [string, string] => {
    if (forBaby) {
      if (!mentioned && hasName) {
        mentioned = true;
        return isChildNamed ? [`${refRo} ka`, `${refHi} का`] : [`${refRo} ke bachche ka`, `${refHi} के बच्चे का`];
      }
      return ["uska", "उसका"];
    }
    if (!mentioned && hasName) {
      mentioned = true;
      return [`${refRo} ka`, `${refHi} का`];
    }
    return isChildNamed ? ["uska", "उसका"] : ["unka", "उनका"];
  };

  const possF = (forBaby = false): [string, string] => {
    if (forBaby) {
      if (!mentioned && hasName) {
        mentioned = true;
        return isChildNamed ? [`${refRo} ki`, `${refHi} की`] : [`${refRo} ke bachche ki`, `${refHi} के बच्चे की`];
      }
      return ["uski", "उसकी"];
    }
    if (!mentioned && hasName) {
      mentioned = true;
      return [`${refRo} ki`, `${refHi} की`];
    }
    return isChildNamed ? ["uski", "उसकी"] : ["unki", "उनकी"];
  };

  const dativeObj = (forBaby = false): [string, string] => {
    if (forBaby) {
      if (!mentioned && hasName) {
        mentioned = true;
        return isChildNamed ? [`${refRo} ko`, `${refHi} को`] : [`${refRo} ke bachche ko`, `${refHi} के बच्चे को`];
      }
      return isChildNamed ? ["use", "उसे"] : ["bachche ko", "बच्चे को"];
    }
    if (!mentioned && hasName) {
      mentioned = true;
      return [`${refRo} ko`, `${refHi} को`];
    }
    return isChildNamed ? ["use", "उसे"] : ["unhe", "उन्हें"];
  };

  const restClauses: [string, string][] = [];
  let hbncLeadSentence: [string, string] | null = null;

  if (visitType === "ANC" && month !== null) {
    let spanRo = `${numberWordsRoman(month)} (${month}) mahine`, spanHi = `${numberWordsHi(month)} महीने`;
    let tailRo = "", tailHi = "";
    const projection = household ? pregnancyProjection(household, opts.today) : null;
    if (household && projection && projection[2] && projection[0] === month) {
      // The month is the register's projection, not something she said: say so, so her haan confirms it.
      const extra = projection[1], said = household.pregnancy_month as number;
      if (extra) { spanRo = `${spanRo} ${numberWordsRoman(extra)} (${extra}) din`; spanHi = `${spanHi} ${numberWordsHi(extra)} दिन`; }
      spanRo = `lagbhag ${spanRo}`; spanHi = `लगभग ${spanHi}`;
      tailRo = `, pichhli baar ${numberWordsRoman(said)} (${said}) mahine bataya tha`;
      tailHi = `, पिछली बार ${numberWordsHi(said)} महीने बताया था`;
    }
    if (!mentioned && hasName) {
      mentioned = true;
      restClauses.push([`${refRo} ${spanRo} se garbhvati hain${tailRo}`, `${refHi} ${spanHi} से गर्भवती हैं${tailHi}`]);
    } else if (hasName) {
      restClauses.push([`wo ${spanRo} ki garbhvati hain${tailRo}`, `वो ${spanHi} की गर्भवती हैं${tailHi}`]);
    } else {
      restClauses.push([`${spanRo} ki garbhvati hain${tailRo}`, `${spanHi} की गर्भवती हैं${tailHi}`]);
    }
  } else if (visitType === "HBNC" && days !== null) {
    let clause: [string, string];
    if (days in DAY_ORDINALS) {
      const [ordRo, ordHi] = DAY_ORDINALS[days];
      if (!mentioned && hasName) {
        mentioned = true;
        clause = [`${refRo} ke bachche ka aaj ${ordRo} (${days}) din hai`, `${refHi} के बच्चे का आज ${ordHi} दिन है`];
      } else {
        clause = [`bachche ka aaj ${ordRo} (${days}) din hai`, `बच्चे का आज ${ordHi} दिन है`];
      }
    } else if (days < 60) {
      const dRo = `${numberWordsRoman(days)} (${days})`, dHi = numberWordsHi(days);
      if (!mentioned && hasName) {
        mentioned = true;
        clause = [`${refRo} ka bachcha ${dRo} din ka hai`, `${refHi} का बच्चा ${dHi} दिन का है`];
      } else {
        clause = [`bachcha ${dRo} din ka hai`, `बच्चा ${dHi} दिन का है`];
      }
    } else {
      const [aRo, aHi] = childAge(days);
      if (!mentioned && hasName) {
        mentioned = true;
        clause = [`${refRo} ka bachcha ${aRo} ka hai`, `${refHi} का बच्चा ${aHi} का है`];
      } else {
        clause = [`bachcha ${aRo} ka hai`, `बच्चा ${aHi} का है`];
      }
    }
    if (!hasDanger) hbncLeadSentence = clause;
    else restClauses.push(clause);
  } else if (visitType === "IMMUNISATION" && days !== null) {
    const [aRo, aHi] = childAge(days);
    if (!mentioned && hasName) {
      mentioned = true;
      if (isChildNamed) restClauses.push([`${refRo} ki umar ${aRo} hai`, `${refHi} की उम्र ${aHi} है`]);
      else restClauses.push([`${refRo} ke bachche ki umar ${aRo} hai`, `${refHi} के बच्चे की उम्र ${aHi} है`]);
    } else {
      restClauses.push([`bachche ki umar ${aRo} hai`, `बच्चे की उम्र ${aHi} है`]);
    }
    if (!services.includes("vaccine_given")) restClauses.push(["tikakaran ki jaanch hai", "टीकाकरण की जाँच है"]);
  }

  for (const code of negated) {
    if (code in SYMPTOM_CLAUSES && !symptoms.includes(code)) {
      restClauses.push([SYMPTOM_CLAUSES[code][4], SYMPTOM_CLAUSES[code][5]]);
    }
  }

  if (readings.bp_sys !== undefined && !consumedReadings.has("bp_sys")) {
    const [bpRo, bpHi] = bpSpoken(readings);
    const [pmRo, pmHi] = possM(false);
    restClauses.push([`${pmRo} BP ${bpRo} aaya`, `${pmHi} बीपी ${bpHi} आया`]);
  }
  if (readings.temp_f !== undefined && !consumedReadings.has("temp_f")) {
    const [tRo, tHi] = tempSpoken(readings.temp_f);
    if (readings.temp_f > 99) {
      if (!mentioned && hasName) {
        const [koRo, koHi] = dativeObj(isBabyVisit);
        restClauses.push([`${koRo} bukhar ${tRo} tha`, `${koHi} बुखार ${tHi} था`]);
      } else {
        restClauses.push([`bukhar ${tRo} tha`, `बुखार ${tHi} था`]);
      }
    } else {
      const [pmRo, pmHi] = possM(isBabyVisit);
      restClauses.push([`${pmRo} taapmaan ${tRo} degree tha`, `${pmHi} तापमान ${tHi} डिग्री था`]);
    }
  }
  if (readings.mother_temp_f !== undefined && !consumedReadings.has("mother_temp_f")) {
    const [tRo, tHi] = tempSpoken(readings.mother_temp_f);
    if (readings.mother_temp_f > 100) restClauses.push([`maa ko bukhar ${tRo} tha`, `माँ को बुखार ${tHi} था`]);
    else restClauses.push([`maa ka taapmaan ${tRo} degree tha`, `माँ का तापमान ${tHi} डिग्री था`]);
  }
  if (readings.feeds_per_day !== undefined && !consumedReadings.has("feeds_per_day")) {
    const n = readings.feeds_per_day;
    restClauses.push([`bachcha din mein ${n} baar doodh pee raha hai`, `बच्चा दिन में ${numberWordsHi(n)} बार दूध पी रहा है`]);
  }
  if (readings.urine_per_day !== undefined && !consumedReadings.has("urine_per_day")) {
    const n = readings.urine_per_day;
    restClauses.push([`bachcha din mein ${n} baar peshab kar raha hai`, `बच्चा दिन में ${numberWordsHi(n)} बार पेशाब कर रहा है`]);
  }
  if (readings.pads_per_day !== undefined && !consumedReadings.has("pads_per_day")) {
    const n = readings.pads_per_day;
    restClauses.push([`maa ko din mein ${n} pad lag rahe hain`, `माँ को दिन में ${numberWordsHi(n)} पैड लग रहे हैं`]);
  }
  if (readings.rr !== undefined && !consumedReadings.has("rr")) {
    const n = readings.rr;
    const [pfRo, pfHi] = possF(true);
    restClauses.push([`${pfRo} saans ${n} prati minute hai`, `${pfHi} साँस ${numberWordsHi(n)} प्रति मिनट है`]);
  }
  if (readings.weight_kg !== undefined && !consumedReadings.has("weight_kg")) {
    const [wRo, wHi] = spokenNumber(readings.weight_kg);
    const [pmRo, pmHi] = possM(isBabyVisit);
    restClauses.push([`${pmRo} wajan ${wRo} kilo hai`, `${pmHi} वज़न ${wHi} किलो है`]);
  }
  if (readings.hb !== undefined && !consumedReadings.has("hb")) {
    const [hbRo, hbHi] = spokenNumber(readings.hb);
    const [pmRo, pmHi] = possM(false);
    restClauses.push([`${pmRo} Hb ${hbRo} aaya`, `${pmHi} एचबी ${hbHi} आया`]);
  }

  const implied = new Set(readingSymptoms(readings, visitType));
  const extraSymptoms = symptoms.filter((c) => c in SYMPTOM_CLAUSES && !consumedDangerSet.has(c) && !implied.has(c));
  let usedBhi = false;
  for (const code of extraSymptoms) {
    const [baseRo, baseHi, bhiRo, bhiHi, , , form] = SYMPTOM_CLAUSES[code];
    const addBhi = Boolean(sentences.length || restClauses.length);
    if (!mentioned && hasName && form === "ko") {
      const [koRo, koHi] = dativeObj(isBabyVisit);
      restClauses.push([`${koRo} ${baseRo}`, `${koHi} ${baseHi}`]);
    } else if (addBhi) {
      restClauses.push([bhiRo, bhiHi]);
      usedBhi = true;
    } else if (!mentioned && hasName && form === "bare") {
      const [koRo, koHi] = dativeObj(isBabyVisit);
      restClauses.push([`${koRo} ${baseRo}`, `${koHi} ${baseHi}`]);
    } else {
      restClauses.push([baseRo, baseHi]);
    }
  }

  const otherServices: string[] = [];
  for (const code of other) {
    if (!(code in OTHER_CLAUSES)) continue;
    if (code === "ors_given" || code === "zinc_given") {
      otherServices.push(code);
      continue;
    }
    const [baseRo, baseHi, bhiRo, bhiHi] = OTHER_CLAUSES[code];
    const addBhi = Boolean(sentences.length || restClauses.length);
    if (!mentioned && hasName) {
      if (code === "delivered" || code === "home_delivery" || code === "csection") {
        const [pfRo, pfHi] = possF(false);
        restClauses.push([`${pfRo} ${baseRo}`, `${pfHi} ${baseHi}`]);
      } else {
        const [koRo, koHi] = dativeObj(isBabyVisit);
        restClauses.push([`${koRo} ${baseRo}`, `${koHi} ${baseHi}`]);
      }
    } else if (addBhi && code !== "home_delivery" && code !== "csection") {
      restClauses.push([bhiRo, bhiHi]);
      usedBhi = true;
    } else {
      restClauses.push([baseRo, baseHi]);
    }
  }

  const filteredServices = services.filter((c) =>
    c in SERVICE_GRAMMAR
    && !(c === "bp_check" && readings.bp_sys !== undefined)
    && !(c === "weight_check" && readings.weight_kg !== undefined),
  );
  let aapneStarted = false;
  for (const code of filteredServices) {
    const [kind, itemRo, itemHi, verbRo, verbHi, verbBhiRo, verbBhiHi] = SERVICE_GRAMMAR[code];
    const serviceForBaby = code === "vaccine_given" || (isBabyVisit && (code === "weight_check" || code === "referral_slip"));
    if (kind === "state_f") {
      const [pfRo, pfHi] = possF(false);
      restClauses.push([`${pfRo} ${itemRo} ${verbRo}`, `${pfHi} ${itemHi} ${verbHi}`]);
    } else if (kind === "poss_m") {
      const [pmRo, pmHi] = possM(serviceForBaby);
      if (aapneStarted) {
        restClauses.push([`${pmRo} ${itemRo} ${verbBhiRo}`, `${pmHi} ${itemHi} ${verbBhiHi}`]);
      } else {
        aapneStarted = true;
        restClauses.push([`aapne ${pmRo} ${itemRo} ${verbRo}`, `आपने ${pmHi} ${itemHi} ${verbHi}`]);
      }
    } else if (aapneStarted) {
      restClauses.push([`${itemRo} ${verbBhiRo}`, `${itemHi} ${verbBhiHi}`]);
    } else {
      const [objRo, objHi] = dativeObj(serviceForBaby);
      aapneStarted = true;
      restClauses.push([`aapne ${objRo} ${itemRo} ${verbRo}`, `आपने ${objHi} ${itemHi} ${verbHi}`]);
    }
  }

  for (const code of otherServices) {
    const [baseRo, baseHi, bhiRo, bhiHi] = OTHER_CLAUSES[code];
    if (aapneStarted) restClauses.push([bhiRo, bhiHi]);
    else {
      aapneStarted = true;
      restClauses.push([baseRo, baseHi]);
    }
  }

  if (fields.referral_made && !services.includes("referral_slip")) {
    const [objRo, objHi] = dativeObj(isBabyVisit);
    if (aapneStarted) restClauses.push(["PHC refer bhi kiya hai", "पीएचसी रेफ़र भी किया है"]);
    else restClauses.push([`aapne ${objRo} PHC refer kiya hai`, `आपने ${objHi} पीएचसी रेफ़र किया है`]);
  }

  if (!sentences.length && !hbncLeadSentence && !restClauses.length) {
    if (visitType === "FP_REFERRAL") {
      if (hasName) restClauses.push([`${refRo} ke yahan parivar niyojan ki baat hui hai`, `${refHi} के यहाँ परिवार नियोजन की बात हुई है`]);
      else restClauses.push(["parivar niyojan ki jaanch hai", "परिवार नियोजन की जाँच है"]);
    } else if (visitType && visitType in VISIT_LABELS) {
      const [vRo, vHi] = VISIT_LABELS[visitType];
      if (hasName) restClauses.push([`${refRo} ki ${vRo} hui hai`, `${refHi} की ${vHi} हुई है`]);
      else restClauses.push([`${vRo} hui hai`, `${vHi} हुई है`]);
    } else if (hasName) {
      restClauses.push([`${refRo} ke ghar ki jaanch hai`, `${refHi} के घर की जाँच है`]);
    } else {
      return pair("Wahan kya hua?", "वहाँ क्या हुआ?");
    }
  }

  if (hbncLeadSentence !== null) {
    sentences.push([capitalizeFirst(hbncLeadSentence[0]), hbncLeadSentence[1]]);
    if (restClauses.length) sentences.push(...chunkSentences(restClauses));
  } else if (hasDanger) {
    if (restClauses.length) {
      const omitAur = restClauses.length === 2 && usedBhi;
      sentences.push(...chunkSentences(restClauses, { prefixAur: true, omitAurForBhi: omitAur }));
    }
  } else {
    sentences.push(...chunkSentences(restClauses));
  }

  const [opRo, opHi] = opener;
  const outRo: string[] = [];
  const outHi: string[] = [];
  if (opRo.endsWith(".") && opHi.endsWith("।")) {
    outRo.push(opRo);
    outHi.push(opHi);
  } else if (opRo.endsWith(",") && opHi.endsWith(",") && sentences.length) {
    const [firstRo, firstHi] = sentences[0];
    sentences[0] = [`${opRo} ${firstRo}`, `${opHi} ${firstHi}`];
  }

  for (const [sRo, sHi] of sentences) {
    outRo.push(/[.?!]$/.test(sRo) ? sRo : `${sRo}.`);
    outHi.push(/[।?!]$/.test(sHi) ? sHi : `${sHi}।`);
  }
  outRo.push(closer[0]);
  outHi.push(closer[1]);
  return pair(outRo.join(" "), outHi.join(" "));
}

export function correctionConfirmation(
  oldFields: Fields | null | undefined,
  newFields: Fields | null | undefined,
  _household: NluHousehold | null,
  lastCloser?: string | null,
): Spoken | null {
  if (!oldFields || !newFields) return null;
  if (oldFields.beneficiary_id !== newFields.beneficiary_id) return null;
  if (oldFields.visit_type !== newFields.visit_type) return null;
  const [oldDanger] = activeDanger(oldFields);
  const [newDanger] = activeDanger(newFields);
  if (newDanger && newDanger !== oldDanger) return null;

  const closer = pickVariant(READBACK_CLOSERS, { lastSpeech: lastCloser, preferred: 1 });
  const changes: [string, string][] = [];

  if (oldFields.pregnancy_month !== newFields.pregnancy_month && newFields.pregnancy_month !== null) {
    const m = newFields.pregnancy_month;
    changes.push([`${numberWordsRoman(m)} (${m}) mahine kar diya`, `${numberWordsHi(m)} महीने कर दिया`]);
  }
  if (oldFields.child_age_days !== newFields.child_age_days && newFields.child_age_days !== null) {
    const [aRo, aHi] = childAge(newFields.child_age_days);
    changes.push([`bachche ki umar ${aRo} kar di`, `बच्चे की उम्र ${aHi} कर दी`]);
  }

  const oldR = oldFields.readings ?? {};
  const newR = newFields.readings ?? {};
  if (JSON.stringify(oldR) !== JSON.stringify(newR)) {
    if (oldR.temp_f !== newR.temp_f && newR.temp_f !== undefined) {
      const [tRo, tHi] = tempSpoken(newR.temp_f);
      changes.push([`bukhar ${tRo} kar diya`, `बुखार ${tHi} कर दिया`]);
    }
    if (oldR.mother_temp_f !== newR.mother_temp_f && newR.mother_temp_f !== undefined) {
      const [tRo, tHi] = tempSpoken(newR.mother_temp_f);
      changes.push([`maa ka bukhar ${tRo} kar diya`, `माँ का बुखार ${tHi} कर दिया`]);
    }
    if ((oldR.bp_sys !== newR.bp_sys || oldR.bp_dia !== newR.bp_dia) && newR.bp_sys !== undefined) {
      const [bpRo, bpHi] = bpSpoken(newR);
      changes.push([`BP ${bpRo} kar diya`, `बीपी ${bpHi} कर दिया`]);
    }
    if (oldR.weight_kg !== newR.weight_kg && newR.weight_kg !== undefined) {
      const [wRo, wHi] = spokenNumber(newR.weight_kg);
      changes.push([`wajan ${wRo} kilo kar diya`, `वज़न ${wHi} किलो कर दिया`]);
    }
    if (oldR.hb !== newR.hb && newR.hb !== undefined) {
      const [hbRo, hbHi] = spokenNumber(newR.hb);
      changes.push([`Hb ${hbRo} kar diya`, `एचबी ${hbHi} कर दिया`]);
    }
    for (const [key, roFmt, hiFmt] of [
      ["feeds_per_day", "doodh {} baar kar diya", "दूध {} बार कर दिया"],
      ["urine_per_day", "peshab {} baar kar diya", "पेशाब {} बार कर दिया"],
      ["pads_per_day", "{} pad kar diya", "{} पैड कर दिया"],
      ["rr", "saans {} kar di", "साँस {} कर दी"],
    ] as const) {
      if (oldR[key] !== newR[key] && newR[key] !== undefined) {
        const n = newR[key]!;
        changes.push([roFmt.replace("{}", String(n)), hiFmt.replace("{}", numberWordsHi(n))]);
      }
    }
  }

  const oldImp = new Set(readingSymptoms(oldR, oldFields.visit_type));
  const newImp = new Set(readingSymptoms(newR, newFields.visit_type));
  const oldSym = (oldFields.symptoms ?? []).filter((s) => !oldImp.has(s));
  const newSym = (newFields.symptoms ?? []).filter((s) => !newImp.has(s));
  if (JSON.stringify(oldSym) !== JSON.stringify(newSym)) {
    const added = newSym.filter((s) => !oldSym.includes(s) && s in SYMPTOM_LABELS);
    const removed = oldSym.filter((s) => !newSym.includes(s) && s in SYMPTOM_LABELS);
    if (added.length === 1 && !removed.length) {
      const [sRo, sHi] = SYMPTOM_LABELS[added[0]];
      changes.push([`${sRo} bhi jod diya`, `${sHi} भी जोड़ दिया`]);
    } else if (removed.length === 1 && !added.length) {
      const [sRo, sHi] = SYMPTOM_LABELS[removed[0]];
      changes.push([`${sRo} hata diya`, `${sHi} हटा दिया`]);
    } else return null;
  }

  const oldSrv = oldFields.services_given ?? [];
  const newSrv = newFields.services_given ?? [];
  if (JSON.stringify(oldSrv) !== JSON.stringify(newSrv)) {
    const added = newSrv.filter((s) => !oldSrv.includes(s) && s in SERVICE_GRAMMAR);
    const removed = oldSrv.filter((s) => !newSrv.includes(s) && s in SERVICE_GRAMMAR);
    if (added.length === 1 && !removed.length) {
      const [, itemRo, itemHi] = SERVICE_GRAMMAR[added[0]];
      changes.push([`${itemRo} jod diya`, `${itemHi} जोड़ दिया`]);
    } else if (removed.length === 1 && !added.length) {
      const [, itemRo, itemHi] = SERVICE_GRAMMAR[removed[0]];
      changes.push([`${itemRo} hata diya`, `${itemHi} हटा दिया`]);
    } else return null;
  }

  if (changes.length !== 1) return null;
  const [ro, hi] = changes[0];
  return pair(`Theek hai, ${ro}. ${closer[0]}`, `ठीक है, ${hi}। ${closer[1]}`);
}

export function questionFor(
  missing: string[],
  candidates: Extraction["candidates"],
  lastQuestion?: Spoken | null,
  index = 0,
): Spoken | null {
  if (!missing.length) return null;
  if (missing[0] === "beneficiary" && candidates.length > 1) {
    return pair(`${join(candidates.map((c) => c.name), "ya")}?`, `${join(candidates.map((c) => c.name_hi || c.name), "या")}?`);
  }
  if (missing[0].startsWith(MISHEARD)) return misheardQuestion(missing[0].slice(MISHEARD.length));
  if (missing[0].startsWith(CHECK)) return checkQuestion(missing[0]);
  const variants = QUESTION_VARIANTS[missing[0]];
  if (!variants) return null;
  const [text, speech] = pickVariant(variants, {
    lastText: lastQuestion?.text,
    lastSpeech: lastQuestion?.speech,
    preferred: index,
  });
  return pair(text, speech);
}

export interface OfflineDraft extends Extraction { readback: Spoken; question: Spoken | null }

/** A draft like POST /visits/draft, or like a correction turn when `previous` fields are given. */
export function draftFrom(transcript: string, households: NluHousehold[], today = new Date(), previous?: Fields): OfflineDraft {
  const extraction = previous ? applyCorrection(previous, transcript, households) : extract(transcript, households, today);
  const { candidates, low_confidence } = extraction;
  const { fields, misheard, unusual } = screen(extraction.fields);
  const half = halfBpMarker(fields.readings);
  if (half && !misheard.includes(half)) misheard.push(half);
  if (fields.visit_type !== null && fields.visit_type !== "ANC") fields.pregnancy_month = null;
  fields.symptoms = [...new Set([...fields.symptoms, ...readingSymptoms(fields.readings, fields.visit_type)])];
  const household = households.find((h) => h.id === fields.beneficiary_id) ?? null;
  // A spoken month or age far from the register's is asked about once; the same value as the draft before is accepted.
  const asked = household ? ([["pregnancy_month", "ANC"], ["child_age_days", "HBNC"]] as const).flatMap(([key, visit]) => {
    const value = fields[key];
    const entry = fields.visit_type === visit && value !== null && value !== previous?.[key] ? contradiction(household, key, value, today) : null;
    return entry ? [entry] : [];
  }).slice(0, 1) : [];
  const missing = [...misheard.slice(0, 1).map((key) => MISHEARD + key), ...asked, ...extraction.missing];
  const shown = household ? [] : candidates;
  const heard = readback(fields, household, { today });
  const flagged = unusual.length ? pair(`${UNUSUAL_NOTE.text} ${heard.text}`, `${UNUSUAL_NOTE.speech} ${heard.speech}`) : heard;
  return { fields, candidates: shown, missing, low_confidence, readback: flagged, question: questionFor(missing, shown) };
}
