// Numbers on screen are digits. Her speech keeps its words ("gyarah (11) ghar", "ग्यारह घर"): only what is shown changes.
import { HINDI, ROMAN } from "./nlu/numbers.ts";

const ROMAN_WORD = [...new Set([...ROMAN, "sau"])].join("|");
// "gyarah (11)" and "ek sau chaalees (140)": the words are dropped, the digits are the number.
const ROMAN_COUNT = new RegExp(`\\b(?:(?:${ROMAN_WORD})\\s+)*(?:${ROMAN_WORD})\\s*\\((\\d+)\\)`, "gi");

// Devanagari number words and what each is worth: 1..99, then sau, hazaar, lakh, crore.
const VALUE = new Map<string, number>(HINDI.map((word, n) => [word, n] as const).filter(([, n]) => n > 0));
for (const [word, value] of [["हज़ार", 1_000], ["हजार", 1_000], ["लाख", 100_000], ["करोड़", 10_000_000]] as const) VALUE.set(word, value);
const WORD = [...VALUE.keys()].sort((a, b) => b.length - a.length).join("|");
const RUN = new RegExp(`(?<![\\u0900-\\u097F])(?:${WORD})(?: (?:${WORD}))*(?![\\u0900-\\u097F])`, "gu");
// "एक" and "दो" are also "a" and "give": alone they become digits only in front of what is counted.
const COUNTED = /^\s+(?:घर|दिन|महीन|विज़िट|रुपय|साल|हो\s|बाकी|बाक़ी)/u;

/** "एक हज़ार छह सौ पचहत्तर" -> 1675. */
function parse(words: string[]): number {
  let total = 0, part = 0;
  for (const word of words) {
    const value = VALUE.get(word)!;
    if (value === 100) part = (part || 1) * 100;
    else if (value >= 1_000) { total += (part || 1) * value; part = 0; }
    else part += value;
  }
  return total + part;
}

/** Digits in place of number words, in the language of the line: Roman "(11)" notes, or Devanagari words. */
export function digitsOnScreen(text: string, hindi: boolean): string {
  if (!hindi) return text.replace(ROMAN_COUNT, "$1");
  return text.replace(RUN, (run, at: number) => {
    // a new number starts unless the word before ended in a multiplier (sau, hazaar...) or this word is one: "दो तीन" stays two numbers
    const groups: string[][] = [];
    for (const word of run.split(" ")) {
      const before = groups.at(-1)?.at(-1);
      if (before !== undefined && (VALUE.get(before)! >= 100 || VALUE.get(word)! >= 100)) groups.at(-1)!.push(word); else groups.push([word]);
    }
    let end = at;
    return groups.map((group, i) => {
      end += group.join(" ").length + (i ? 1 : 0);
      const value = parse(group);
      const alone = group.length === 1;
      const stays = alone && (value >= 100 || (value <= 2 && !COUNTED.test(text.slice(end))));
      return stays ? group.join(" ") : value.toLocaleString("en-IN");
    }).join(" ");
  });
}
