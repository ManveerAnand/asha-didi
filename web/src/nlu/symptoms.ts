// Port of backend/app/nlu/symptoms.py.
import * as lex from "./lexicon.ts";
import type { Span, Words } from "./lexicon.ts";

const full = (source: string) => new RegExp(`^(?:${source})$`, "u");
const HEAD = lex.normalizedSet("sir sar matha mathe kapar kapaar kapal head सिर सर माथा माथे मत्था कपार कपाल");
const HEAD_DISCOMFORT = full("(?:दर्द|दरद|पीडा|pain|dard|darad|heavy|bhari(?:pan)?|भार(?:ा|े|ी)(?:पन)?|"
  + "dukh(?:t|at|ta|ata|ti|ati|te|ate|a|i|e)?|दुख(?:त|ात|ता|ाता|ती|ाती|ते|ाते|ा|ी|े)?)");
const SWELLING = full("(?:सूज|सुज|suj)(?:न|ना|ने|ा|ी|े|ल|लन|लवा|an|na|ne|a|e|i|al|la)?");
const PUFFED = full("(?:फूल(?:ा|ी|े|ल|ना|ने)?|(?:phul|ful)(?:a|i|e|al|na|ne)?)");
const BODY = lex.normalizedSet("deh badan tan sharir body देह देहिया बदन तन शरीर");
const SWOLLEN_PART = new Set([...BODY, ...lex.normalizedSet(
  "haath hathon pair pairon paon pav panv chehra chehre takhna takhne lips honth "
  + "हाथ हाथों पैर पैरों पैरवा पाँव पाँवों चेहरा चेहरे टखना टखने होंठ",
)]);
const WARM = full("(?:गरम|गर्म|गरमा(?:इल)?|garam|garm|garma(?:il)?|तप|tap)");
const FEVER_VERB = full("(?:तपत(?:ा|ी|े)?|tapat(?:a|i|e)?)");
const CORD = lex.normalizedSet("naal nal nabhi naabhi navel umbilicus नाल नाभि");
const INFECTION = lex.normalizedSet("pus peep pip mawaad mavaad laal lal लाल लाली पीप पस मवाद");
const BREATH = lex.normalizedSet("saans sans saansein svaas swas साँस सांस साँसें सांसें श्वास breathing breath");
const QUICK = lex.normalizedSet("jaldi jalde जल्दी फटाफट fatafat");
const FAST = lex.normalizedSet("tez tej tezi तेज तेज़ तेजी fast");
const LINKS = lex.normalizedSet(
  "me mein se par ki ka ke ko bhi bahut bilkul thoda abhi ho chal hai lag men aaj kal zyada jyada ab hua hui hue "
  + "में से पर की का के को भी बहुत बिल्कुल थोड़ा अभी हो चल है लग एकदम बहुतै आज कल ज्यादा ज़्यादा अब हुआ हुई हुए "
  // how bad it is sits between the body part and the complaint: "sir mein bahut tez dard"
  + "tez tej taiz bhayankar zor jor zordar jordar severe bad very तेज तेज़ भयंकर ज़ोर जोर ज़ोरदार जोरदार",
);
const LIST_LINKS = lex.normalizedSet("aur or and ya tatha bhi na naa और या तथा भी ना न");
const NEGATORS = lex.normalizedSet([...lex.NEGATIONS].join(" "));
const MORPHOLOGY_LINKS = new Set([...LINKS, ...NEGATORS]);
const SHORT_NEGATORS = lex.normalizedSet("na naa ना न");
const ASPECT = lex.normalizedSet("hai hain ba bate hua hui hue the tha thi gaya gayi gaye है हैं बा बाटे हुआ हुई हुए थे था थी गया गई गए");
const SYMPTOM_FILLERS = new Set([...lex.NEGATION_FILLERS, ...(
  "jaisa jaisi koi taklif takleef dikkat pareshani hua hue aata ati jaise samasya होता हुआ "
  + "होती जैसी जैसे तकलीफ परेशानी दिक्कत समस्या आया आए आता आती").split(" ")]);

function near(words: Words, left: Span[], right: Span[], bothOrders = false): [Span[], Span[]] {
  const matches: Span[] = [], denied: Span[] = [];
  for (const [before, after] of bothOrders ? [[left, right], [right, left]] : [[left, right]]) {
    for (const [start, leftEnd] of before) {
      for (const [rightStart, end] of after) {
        const gap = words.slice(leftEnd, rightStart);
        if (!(rightStart - leftEnd >= 0 && rightStart - leftEnd <= 4) || gap.some((w) => !MORPHOLOGY_LINKS.has(w))) continue;
        matches.push([start, end]);
        if (gap.some((w) => NEGATORS.has(w))) denied.push([start, end]);
      }
    }
  }
  return [lex.uniq(matches), lex.uniq(denied)];
}

const tokens = (words: Words, stems: Set<string>): Span[] =>
  words.flatMap((word, i) => [...stems].some((stem) => lex.tokenMatches(word, stem)) ? [[i, i + 1] as Span] : []);
const spanMatches = (words: Words, pattern: RegExp): Span[] =>
  words.flatMap((word, i) => pattern.test(word) ? [[i, i + 1] as Span] : []);

function deniedGroups(words: Words, spans: Span[]): Span[] {
  const normalized = words.map(lex.normalizeToken);
  const groups: Span[][] = [];
  for (const span of [...spans].sort((a, b) => a[0] - b[0] || a[1] - b[1])) {
    const last = groups.at(-1);
    if (last && normalized.slice(last.at(-1)![1], span[0]).every((w) => LIST_LINKS.has(w))) last.push(span);
    else groups.push([span]);
  }
  const denied: Span[] = [];
  let previousEnd = 0;
  let previousDenial: number | null = null;
  groups.forEach((group, i) => {
    const start = group[0][0], end = Math.max(...group.map(([, right]) => right));
    const stop = i + 1 < groups.length ? groups[i + 1][0][0] : words.length;
    let tail = lex.trailingNegation(words, end, stop, SYMPTOM_FILLERS, 7);
    if (tail === stop - 1 && stop < words.length && SHORT_NEGATORS.has(normalized[tail])) tail = null;
    let prefix = false;
    for (let j = start - 1; j > Math.max(previousEnd - 1, start - 5); j--) {
      if (NEGATORS.has(normalized[j])) {
        prefix = j !== previousDenial;
        break;
      }
      if (!lex.NEGATION_FILLERS.has(words[j])) break;
    }
    const listNegated = group.slice(1).some(([rightStart], k) =>
      normalized.slice(group[k][1], rightStart).some((w) => NEGATORS.has(w)));
    if (prefix || tail !== null || listNegated) denied.push(...group);
    previousEnd = end;
    previousDenial = tail;
  });
  return denied;
}

export function symptomsIn(words: Words): [string[], boolean] {
  const normalized = words.map(lex.normalizeToken);
  const mentions = new Map<string, Span[]>(Object.entries(lex.SYMPTOMS).map(([code, forms]) => [code, lex.mentions(words, forms, true)]));
  const add = (code: string, spans: Span[]) => mentions.set(code, lex.uniq([...mentions.get(code)!, ...spans]));
  add("swelling", spanMatches(normalized, SWELLING));
  const puffed = spanMatches(normalized, PUFFED);
  if (puffed.length && normalized.some((w) => !["फूल", "phul", "ful", "|"].includes(w))
    && normalized.every((w) => ASPECT.has(w) || NEGATORS.has(w) || w === "|" || PUFFED.test(w))) add("swelling", puffed);
  add("fever", spanMatches(normalized, FEVER_VERB));

  const tempo = lex.uniq([...tokens(normalized, FAST), ...normalized.slice(0, -1).flatMap((w, i) =>
    QUICK.has(w) && QUICK.has(normalized[i + 1]) ? [[i, i + 2] as Span] : [])]);
  const breath = tokens(normalized, BREATH);
  const insideDenials: Span[] = [];
  for (const [code, [matches, denied]] of [
    ["swelling", near(normalized, tokens(normalized, SWOLLEN_PART), puffed, true)],
    ["headache", near(normalized, tokens(normalized, HEAD), spanMatches(normalized, HEAD_DISCOMFORT))],
    ["fever", near(normalized, tokens(normalized, BODY), spanMatches(normalized, WARM), true)],
    ["umbilical_infection", near(normalized, tokens(normalized, CORD), tokens(normalized, INFECTION))],
    ["fast_breathing", near(normalized, breath, lex.uniq([...tempo, ...puffed]), true)],
  ] as const) {
    add(code, matches);
    insideDenials.push(...denied);
  }

  const all = lex.uniq([...mentions.values()].flat());
  const longest = all.filter(([start, end]) =>
    !all.some(([left, right]) => left <= start && end <= right && (left !== start || right !== end)));
  const deniedSpans = [...insideDenials, ...deniedGroups(words, longest)];
  const accepted = longest.filter((span) => !lex.hasSpan(deniedSpans, span));
  const ordered: [string, number][] = [];
  for (const [code, spans] of mentions) {
    const starts = spans.filter((span) => lex.hasSpan(accepted, span)).map(([start]) => start);
    if (starts.length) ordered.push([code, Math.min(...starts)]);
  }
  const clear = lex.contains(words, "koi lakshan nahi|koi dikkat nahi|no symptoms|koi taklif nahi|koi takleef nahi|"
    + "कोई लक्षण नहीं|कोई दिक्कत नहीं|कोई तकलीफ नहीं|कोई परेशानी नहीं");
  return [ordered.sort((a, b) => a[1] - b[1]).map(([code]) => code), all.length > 0 || clear];
}
