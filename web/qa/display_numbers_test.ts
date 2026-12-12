// Reads {"cases": [[text, hindi]]} on stdin, prints digitsOnScreen() of each. Driven by backend/tests/test_display_numbers.py.
import { digitsOnScreen } from "../src/spoken-digits.ts";

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => { input += chunk; });
process.stdin.on("end", () => {
  const { cases } = JSON.parse(input);
  process.stdout.write(JSON.stringify(cases.map(([text, hindi]: [string, boolean]) => digitsOnScreen(text, hindi))));
});
