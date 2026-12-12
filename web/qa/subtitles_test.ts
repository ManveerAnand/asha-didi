// Prints the pieces, cues and the cue at a few moments of one reply. Driven by backend/tests/test_display_numbers.py.
import { cueAt, cuesOf, pieces, sentencesOf } from "../src/subtitles.ts";

const long = "Main sab likh kar padh kar sunati hoon, aur khatra dikhe to sabse pehle bolti hoon.";
const cues = cuesOf(sentencesOf(`Haan ji. ${long} Phir paisa.`, "हाँ जी। " + "क".repeat(82) + " फिर पैसा।"));
process.stdout.write(JSON.stringify({
  pieces: pieces(long),
  cues: cues.map((cue) => [cue.text, cue.beat]),
  at: [0, 0.05, 0.5, 0.97, 1].map((p) => cueAt(cues, p)),
}));
