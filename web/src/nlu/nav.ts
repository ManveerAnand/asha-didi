// Offline copy of nav_target / report_request / open_request in backend/app/brain/rules_brain.py.
import * as lex from "./lexicon.ts";
import { symptomsIn } from "./symptoms.ts";

export type NavTarget = "settings" | "anm" | "home" | "back";

const ADD = /^\s*(?:didi[ ,]+|दीदी[ ,]+)?(?:(?:ek|एक)\s+)?(?:(?:naya|nayi|nai|new|नया|नई|नयी)\s|ghar jodo|add household|घर जोड़ो)/i;
const core = (transcript: string) => lex.tokenize(transcript.replace(/ए\s*एन\s*एम|\ba\.?\s*n\.?\s*m\b/giu, "anm"))
  .filter((word) => word !== "|").map(lex.normalizeToken);
const hasClinical = (words: string[]) => symptomsIn(words)[1] || Object.values(lex.SERVICES).some((forms) => lex.contains(words, forms));

/** The screen she asked for, only when the whole utterance is a navigation command. */
export function navTarget(transcript: string): NavTarget | null {
  const tokens = core(transcript);
  const fillers = lex.normalizedSet(lex.NAV_FILLERS);
  const targets = Object.entries(lex.NAV_TARGETS).map(([name, words]) => [name, lex.normalizedSet(words)] as const);
  if (!tokens.length || tokens.some((token) => !fillers.has(token) && !targets.some(([, words]) => words.has(token)))) return null;
  return (targets.find(([, words]) => tokens.some((token) => words.has(token)))?.[0] ?? null) as NavTarget | null;
}

/** She wants to see a house's report or last visit, not to narrate one. */
export function reportRequest(transcript: string): boolean {
  const words = lex.tokenize(transcript);
  if (!lex.contains(words, lex.REPORT_CUES) || hasClinical(words) || ADD.test(transcript)) return false;
  return transcript.includes("?") || lex.contains(words, lex.ASK_CUES)
    || (core(transcript).length <= 5 && !lex.contains(words, lex.TOLD_VERBS));
}

/** Asking to open a house ("X ke ghar ko khol dijiye"), with no visit facts in it. */
export function openRequest(transcript: string): boolean {
  const words = lex.tokenize(transcript);
  if (!lex.contains(words, lex.OPEN_CUES) && !lex.contains(words, lex.HOUSE_SHOW)) return false;
  return core(transcript).length <= 10 && !ADD.test(transcript) && !hasClinical(words);
}

/** No unrecognised word is left over, so "pichli visit" can mean the house already open. */
export function namesNobody(transcript: string): boolean {
  const known = lex.normalizedSet(lex.REPORT_FILLERS);
  return core(transcript).every((token) => known.has(token));
}
