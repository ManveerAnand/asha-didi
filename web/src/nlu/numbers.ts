// Port of backend/app/nlu/numbers.py.
import { normalizedSet, normalizeToken } from "./lexicon.ts";

export const HINDI = (
  "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
  + "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस "
  + "चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस "
  + "छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन "
  + "उनसठ साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर "
  + "तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी अस्सी इक्यासी बयासी तिरासी चौरासी "
  + "पचासी छियासी सतासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे "
  + "सत्तानवे अट्ठानवे निन्यानवे सौ"
).split(" ");
export const ROMAN = (
  "shunya ek do teen chaar paanch chhe saat aath nau das gyarah baarah terah chaudah pandrah solah "
  + "satrah atharah unnees bees ikkees baees teis chaubees pachchees chhabbees sattaees atthaees "
  + "untees tees iktees battees taintees chauntees paintees chhattees saintees adtees untaalees "
  + "chaalees iktaalees bayaalees taintaalees chavaalees paintaalees chhiyaalees saintaalees "
  + "adtaalees unchaas pachaas ikyavan baavan tirpan chauvan pachpan chhappan sattaavan atthaavan "
  + "unsath saath iksath baasath tirsath chaunsath painsath chhiyaasath sadsath adsath unhattar "
  + "sattar ikhattar bahattar tihattar chauhattar pachhattar chhihattar satahattar athahattar unaasi "
  + "assee ikyaasee bayaasee tiraasee chauraasee pachaasee chhiyaasee sataasee atthaasee navaasee "
  + "nabbe ikyaanave baanave tiraanave chauraanave pachaanave chhiyaanave sattaanave atthaanave ninyaanave sau"
).split(" ");

const VALUES = new Map<string, number>();
for (const words of [HINDI, ROMAN]) words.forEach((word, n) => VALUES.set(word.normalize("NFKC"), n));
const EXTRA: Record<number, string> = {
  0: "zero जीरो", 1: "aik एगो एगो one", 2: "du dui दू दुई two", 3: "tin तिन तीनों three",
  4: "char चारि four", 5: "panch panchh पांच पाँचे five", 6: "chah che chhah chha छ छः six",
  7: "sat seven", 8: "ath eight", 9: "nav nao nava नव nine", 10: "dus ten", 11: "gyaarah giyarah igarah एगारह eleven",
  12: "barah twelve", 13: "tera", 14: "chouda chauda", 15: "pandara पन्द्रह पंदरह", 16: "sola",
  17: "satra सतरह", 18: "attharah athara", 19: "unnis unis उनिस", 20: "bis",
  21: "ikkis ekees एकीस", 22: "bais baais", 23: "teees तेइस", 24: "chaubis choubis",
  25: "pachis pacchis", 26: "chabbis chhabbis", 27: "sattais satais सताईस",
  28: "atthais athais अट्ठाइस", 29: "untis unatis उन्तीस", 30: "tis", 31: "iktis ikattis इकत्तीस",
};
for (const [value, forms] of Object.entries(EXTRA)) for (const form of forms.split(" ")) VALUES.set(form, Number(value));

const FOLDED = new Map<string, Set<number>>();
for (const [word, value] of VALUES) {
  const folded = normalizeToken(word);
  if (!FOLDED.has(folded)) FOLDED.set(folded, new Set());
  FOLDED.get(folded)!.add(value);
}

const ORDINALS = new Map<string, number>();
[
  "pehla pahla pehle pahle pehli पहला पहले पहली first",
  "doosra dusra doosre dusre doosri दूसरा दूसरे दूसरी second",
  "teesra tisra teesre tisre teesri तीसरा तीसरे तीसरी third",
  "chautha chauthaa chauthe chauthi चौथा चौथे चौथी fourth",
  "paanchvan paanchva paanchwan panchvan panchva paanchve पांचवां पाँचवां पांचवाँ पाँचवाँ पांचवें पाँचवें पांचवीं पाँचवीं fifth",
  "chhatha chhata chhathaa chhattha chhathe chhathi छठा छठे छठी sixth",
  "saatvan satvan saatva satva saatwan saatwaan saatve saatven सातवां सातवाँ सातवें सातवीं seventh",
  "aathvan athvan aathva aathwan aathwaan aathve aathven आठवां आठवाँ आठवें आठवीं eighth",
  "nauvan nauva nauwan nauwaan nauve nauven navan नौवां नौवाँ नौवें नौवीं ninth",
].forEach((forms, i) => forms.split(" ").forEach((word) => ORDINALS.set(normalizeToken(word), i + 1)));

const ORDINAL_STEMS = new Map<string, number>();
for (const [value, forms] of [[4, "chauth चौथ"], [5, "paanch panch पाँच पंच"], [7, "saat सात सत"], [8, "aath आठ अठ"], [9, "nau nav नौ नव"]] as const) {
  for (const stem of normalizedSet(forms)) ORDINAL_STEMS.set(stem, value);
}

export const MONTH_UNITS = normalizedSet("mahina mahine mahinaon mahino maheena maheene mahinaa mahinae month months महीना महीने महीनों महिना महिने माह मास मासा");
export const DAY_UNITS = normalizedSet("din dino days day दिन दिनों दिनवा दिवस");

// ASCII and Devanagari digits; Python's int() reads both.
export function decimalValue(word: string): number | null {
  if (!/^\p{Nd}+$/u.test(word) || Array.from(word).length > 5) return null;
  const ascii = word.replace(/[०-९]/g, (digit) => String(digit.charCodeAt(0) - 0x966));
  return /^\d+$/.test(ascii) ? Number(ascii) : null;
}

export function parseNumber(word: string, allowOrdinal = false): number | null {
  word = word.normalize("NFKC").toLowerCase();
  const decimal = decimalValue(word);
  if (decimal !== null) return decimal;
  if (VALUES.has(word)) return VALUES.get(word)!;
  word = normalizeToken(word);
  const values = FOLDED.get(word);
  if (values) return values.size === 1 ? [...values][0] : null;
  if (!allowOrdinal) return null;
  if (ORDINALS.has(word)) return ORDINALS.get(word)!;
  // Strip the inflected ordinal ending after folding nasal marks and Roman vowel length.
  const root = word.replace(/(?:व[ाेी]|v[aei]n?)$/u, "");
  return root !== word ? ORDINAL_STEMS.get(root) ?? null : null;
}

export function numberWordsHi(n: number): string {
  if (n >= 0 && n < HINDI.length) return HINDI[n];
  if (n > 100 && n <= 999) {
    const hundreds = Math.floor(n / 100), remainder = n % 100;
    return `${HINDI[hundreds]} सौ` + (remainder ? ` ${HINDI[remainder]}` : "");
  }
  return String(n).replace(/\d/g, (digit) => String.fromCharCode(0x966 + Number(digit)));
}

export function numberWordsRoman(n: number): string {
  if (n >= 0 && n < ROMAN.length) return ROMAN[n];
  if (n > 100 && n <= 999) {
    const hundreds = Math.floor(n / 100), remainder = n % 100;
    return `${ROMAN[hundreds]} sau` + (remainder ? ` ${ROMAN[remainder]}` : "");
  }
  return String(n);
}
