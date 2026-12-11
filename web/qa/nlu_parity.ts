// Reads {"utterances", "corrections", "households"} on stdin, prints the TS offline drafts as JSON.
// Driven by backend/tests/test_nlu_parity.py: `node --experimental-strip-types web/qa/nlu_parity.ts`.
import { draftFrom } from "../src/nlu/speech.ts";
import { namesNobody, navTarget, openRequest, reportRequest } from "../src/nlu/nav.ts";

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => { input += chunk; });
process.stdin.on("end", () => {
  const { utterances, corrections, households, screens = [] } = JSON.parse(input);
  process.stdout.write(JSON.stringify({
    drafts: utterances.map((text: string) => draftFrom(text, households)),
    corrections: corrections.map(([first, then]: [string, string]) =>
      draftFrom(then, households, undefined, draftFrom(first, households).fields)),
    screens: screens.map((text: string) => [navTarget(text), reportRequest(text), openRequest(text), namesNobody(text)]),
  }));
});
