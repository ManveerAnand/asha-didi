// What the stage writes while she speaks: one short line at a time, in step with her voice.
import { sentences } from "./nlu/about.ts";

export type Sentence = { text: string; chars: number };
/** `beat`: the sentence it belongs to; `weight`: its share of the speech. */
export type Cue = { text: string; weight: number; beat: number };

const MAX = 64; // two lines of the stage's subtitle type on a phone

/** A sentence in pieces of at most MAX characters, cut at the comma nearest the middle, else the space nearest it. */
export function pieces(text: string, max = MAX): string[] {
  if (text.length <= max) return [text];
  const mid = text.length / 2;
  const nearest = (found: number[]) => found.reduce((best, at) => Math.abs(at - mid) < Math.abs(best - mid) ? at : best, found[0] ?? -1);
  const commas = [...text.matchAll(/[,;] /g)].map((m) => m.index! + 1).filter((at) => Math.abs(at - mid) <= text.length * 0.3);
  const at = commas.length ? nearest(commas) : nearest([...text.matchAll(/ /g)].map((m) => m.index!));
  return at <= 0 ? [text] : [...pieces(text.slice(0, at).trim(), max), ...pieces(text.slice(at).trim(), max)];
}

/** The reply's sentences as shown, each with the length of what is said for it (the clock's weight). */
export function sentencesOf(caption: string, speech: string): Sentence[] {
  const shown = sentences(caption.trim()).filter(Boolean);
  const spoken = sentences(speech.trim()).filter(Boolean);
  return shown.map((text, i) => ({ text, chars: spoken.length === shown.length ? spoken[i].length : text.length }));
}

export function cuesOf(list: Sentence[]): Cue[] {
  return list.flatMap(({ text, chars }, beat) => pieces(text).map((piece) => ({ text: piece, weight: Math.max(1, chars) * piece.length / Math.max(1, text.length), beat })));
}

/** The cue being spoken at `progress` (0..1 of the whole speech). */
export function cueAt(cues: Cue[], progress: number): number {
  const at = progress * cues.reduce((sum, cue) => sum + cue.weight, 0);
  let end = 0;
  for (let i = 0; i < cues.length; i++) {
    end += cues[i].weight;
    if (at < end) return i;
  }
  return Math.max(0, cues.length - 1);
}
