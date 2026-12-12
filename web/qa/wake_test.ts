// node --experimental-strip-types qa/wake_test.ts
import assert from "node:assert/strict";
import { isWakeWord, nextDelay } from "../src/wake.ts";

for (const heard of ["दीदी", "नमस्ते दीदी", "आशा दीदी", "दिदी", "दी दी", "डीडी", "आशा दी", "didi", "Namaste Didi", "hello deedi", "dedi", "deedee", "di di",
  "Asha Didi", "asha di", "अरे दीदी उठिए", "namaste, didi!"]) assert.ok(isWakeWord(heard), `should wake: ${heard}`);
for (const heard of ["", "नमस्ते", "आशा", "आशा ने दवा दी", "मैंने दवा दी", "सदी दीन", "hello", "did I", "didn't", "daddy", "dinner", "ASHA worker", "बीस दिन", "यह दीदार है", "diddle"]) {
  assert.ok(!isWakeWord(heard), `should not wake: ${heard}`);
}
// a recogniser that fails at once backs off and is capped; one that listened a while restarts quickly
assert.equal(nextDelay(0, 100), 500);
assert.equal(nextDelay(500, 100), 1_000);
assert.equal(nextDelay(8_000, 100), 8_000);
assert.equal(nextDelay(4_000, 20_000), 300);
console.log("OK wake: name matcher, backoff");
