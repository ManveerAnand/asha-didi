// Reads {"utterances": [...], "households": [...]} on stdin, prints the TS offline drafts as JSON.
// Driven by backend/tests/test_nlu_parity.py: `node --experimental-strip-types web/qa/nlu_parity.ts`.
import { draftFrom } from "../src/nlu/speech.ts";

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => { input += chunk; });
process.stdin.on("end", () => {
  const { utterances, households } = JSON.parse(input);
  process.stdout.write(JSON.stringify(utterances.map((text: string) => draftFrom(text, households))));
});
