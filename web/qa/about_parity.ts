// Reads {"phrases", "beats": [[topic, variant]]} on stdin, prints {"topics", "beats"}: aboutTopic() of each phrase and
// aboutBeats() of each variant. Driven by backend/tests/test_about_parity.py.
import { aboutBeats, aboutTopic } from "../src/nlu/about.ts";

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => { input += chunk; });
process.stdin.on("end", () => {
  const { phrases, beats } = JSON.parse(input);
  process.stdout.write(JSON.stringify({
    topics: phrases.map((text: string) => aboutTopic(text)),
    beats: beats.map(([topic, index]: [string, number]) => aboutBeats(topic, index)),
  }));
});
