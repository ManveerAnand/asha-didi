// Prints, for each prompt, [isYesNo, isOpenQuestion]. Driven by backend/tests/test_pause.py.
import { isOpenQuestion, isYesNo } from "../src/quick-reply.ts";

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => { input += chunk; });
process.stdin.on("end", () => {
  process.stdout.write(JSON.stringify(JSON.parse(input).prompts.map((text: string) => [isYesNo(text), isOpenQuestion(text)])));
});
