// Reads {"rules", "cases"} on stdin, prints the offline alert texts per case as JSON.
// Driven by backend/tests/test_danger_parity.py: `node --experimental-strip-types web/qa/danger_parity.ts`.
import { offlineAlerts } from "../src/offline.ts";

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => { input += chunk; });
process.stdin.on("end", () => {
  const { rules, cases } = JSON.parse(input);
  process.stdout.write(JSON.stringify(cases.map((c: any) =>
    offlineAlerts(rules, c.household, c.visit_type, c.symptoms, new Date(c.recorded_at), c.child_age_days)
      .map((alert) => alert.text))));
});
