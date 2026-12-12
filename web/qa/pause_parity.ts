// Reads {"phrases": [...]} on stdin, prints pauseKind() of each (with one household named Sunita). Driven by backend/tests/test_pause.py.
import { pauseKind } from "../src/nlu/pause.ts";

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => { input += chunk; });
process.stdin.on("end", () => {
  const { phrases } = JSON.parse(input);
  process.stdout.write(JSON.stringify(phrases.map((text: string) => pauseKind(text, [{ name: "Sunita Devi", name_hi: "सुनीता देवी" }]))));
});
