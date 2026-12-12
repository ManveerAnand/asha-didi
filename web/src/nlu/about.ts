// Mirror of backend/app/brain/smalltalk.py about_topic(): what Didi answers about herself, without the server.
// about.json is a copy of backend/app/data/about.json (a backend test keeps them identical and checks the matching).
import DATA from "./about.json" with { type: "json" };
import { contains, normalizedSet, normalizeToken, tokenize } from "./lexicon.ts";

type Pair = readonly [string, string];
type Topic = { match: string; card: string; title: Pair; points: string[]; points_hi: string[]; variants: Pair[] };
const { topics: TOPICS, greetings: GREETINGS, wakes: WAKES, thanks: THANKS_LINES, no_answer: NO_ANSWER, commands: COMMANDS } = DATA as unknown as {
  topics: Record<string, Topic>; greetings: Pair[]; wakes: Pair[]; thanks: Pair[]; no_answer: Pair; commands: { start: string; show: string };
};

const ORDER = ["medicine", "limits", "reliable", "offline", "privacy", "danger", "money", "supervisor", "how", "intro"];
const SLEEP = "so jao|so jaiye|so jaao|sojao|aaram karo|aaram kijiye|aram karo|aaram kar lo|rest now|rest karo|you can rest|"
  + "take rest|go to sleep|sleep now|good night|सो जाओ|सो जाइए|सो जाइये|आराम करो|आराम कीजिए|आराम कर लो|गुड नाइट";
const THANKS = "dhanyawad|dhanyavad|shukriya|thank you|thanks|thank u|धन्यवाद|शुक्रिया|थैंक यू|थैंक्यू";
const THANKS_WORDS = normalizedSet("thank thanks you u for your help so much very bahut dhanyawad dhanyavad shukriya asha aasha madad ke liye "
  + "aapki apki aapka karne aaj sab आशा मदद के लिए आपकी आपका करने आज सब बहुत धन्यवाद शुक्रिया थैंक यू");
const SMALL = normalizedSet("didi ji aap tum tu sab theek thik hai hain ho ba bate aur or acha achha bahut accha ok okay to toh "
  + "दीदी जी आप तुम तू सब ठीक है हैं हो बा बाटे और अच्छा बहुत ओके तो");

export type Line = { text: string; speech: string };
type Household = { name?: string; name_hi?: string | null };

/** "sleep", "thanks", a topic of about.json, or null for anything about the work. (The server also lets visit talk through first.) */
export function aboutTopic(transcript: string, households: readonly Household[] = []): string | null {
  const words = tokenize(transcript);
  const tokens = new Set(words.filter((word) => word !== "|").map(normalizeToken));
  const names = new Set(households.flatMap((h) => [h.name, h.name_hi]).flatMap((name) => tokenize(name ?? "")).map(normalizeToken));
  for (const small of SMALL) names.delete(small);
  if (!tokens.size || [...tokens].some((token) => names.has(token)) || /\p{Nd}/u.test(transcript)) return null;
  if (contains(words, SLEEP)) return "sleep";
  if (contains(words, THANKS) && [...tokens].every((token) => THANKS_WORDS.has(token) || SMALL.has(token))) return "thanks";
  return ORDER.find((topic) => contains(words, TOPICS[topic].match)) ?? null;
}

/** Only before sign-in: a short "chaliye shuru karein" is the ask to go to the camera. */
export const isStart = (transcript: string) => {
  const words = tokenize(transcript);
  return words.filter((word) => word !== "|").length <= 6 && contains(words, COMMANDS.start);
};
/** Only before sign-in: "kaise kaam karti ho" / "dikhao" is the ask to see the story. */
export const isShow = (transcript: string) => contains(tokenize(transcript), COMMANDS.show);

// Clip names: greet-N, wake-N, thanks-N, no-answer, about-<topic>-N (baked by backend/scripts/bake_speech.py --about).
// The phone has two baked clips of every topic (the server rotates through all of them); rotation never repeats a line twice running.
const BAKED = 2;
const used: Record<string, number> = {};
const next = (key: string, count: number) => (used[key] = ((used[key] ?? -1) + 1) % count);
const as = ([text, speech]: Pair): Line => ({ text, speech });

export type Spoken = { line: Line; clip: string };
export const greeting = (): Spoken => { const i = next("greeting", GREETINGS.length); return { line: as(GREETINGS[i]), clip: `greet-${i}` }; };
export const wakeLine = (): Spoken => { const i = next("wake", WAKES.length); return { line: as(WAKES[i]), clip: `wake-${i}` }; };
export const noAnswer = (): Spoken => ({ line: as(NO_ANSWER), clip: "no-answer" });

/** The baked answer for "thanks" or a topic, plus its card. */
export function aboutAnswer(topic: string): Spoken & { card?: { topic: string; card: string; points: string[] } } {
  if (topic === "thanks") { const i = next("thanks", THANKS_LINES.length); return { line: as(THANKS_LINES[i]), clip: `thanks-${i}` }; }
  const entry = TOPICS[topic];
  const i = next(topic, Math.min(entry.variants.length, BAKED));
  return { line: as(entry.variants[i]), clip: `about-${topic}-${i}`, card: { topic, card: entry.card, points: entry.points } };
}

/** The card's title and points in the screen's language: Devanagari only on the Hindi screen. */
export function aboutCard(topic: string, hindi: boolean, fallback: string[] = []): { title: string; points: string[] } | null {
  const entry = TOPICS[topic];
  return entry ? { title: entry.title[hindi ? 1 : 0], points: hindi ? entry.points_hi : entry.points } : fallback.length ? { title: "", points: fallback } : null;
}
