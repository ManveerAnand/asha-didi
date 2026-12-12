// Reads {"phrases"} on stdin, prints aboutTopic() of each. Driven by backend/tests/test_about_parity.py.
import { aboutTopic } from "../src/nlu/about.ts";

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => { input += chunk; });
process.stdin.on("end", () => {
  const { phrases } = JSON.parse(input);
  process.stdout.write(JSON.stringify(phrases.map((text: string) => aboutTopic(text))));
});
