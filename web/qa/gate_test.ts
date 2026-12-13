// node --experimental-strip-types qa/gate_test.ts
import assert from "node:assert/strict";
import { GATE, NearVoiceGate } from "../src/voice/gate.ts";

const FLOOR = 0.02; // a room with faint chatter: threshold is 2.2 x 0.02 = 0.044
const frame = (level: number) => new Int16Array(320).fill(Math.round(level * 32768)); // constant, so its rms is the level
/** Runs levels through a fresh gate and returns, per input frame, whether real audio came out (LOOKAHEAD late, so pad the tail). */
function run(levels: number[], floor = FLOOR) {
  const gate = new NearVoiceGate();
  const out: boolean[] = [];
  for (const level of [...levels, ...Array(GATE.LOOKAHEAD).fill(0)]) {
    const sent = gate.push(frame(level), level, floor);
    if (sent) out.push(sent.some((sample) => sample !== 0));
  }
  assert.equal(out.length, levels.length); // timing stays real: one frame out for every frame in
  return out;
}
const quiet = (n: number) => Array(n).fill(0.01);
const voice = (n: number, level = 0.12) => Array(n).fill(level);

// chatter, hiss and a lone loud peak never open the gate
assert.ok(run([...quiet(50), ...Array(2).fill(0.2), ...quiet(50)]).every((open) => !open), "a 2 frame peak is not speech");
assert.ok(run(Array(200).fill(0.04)).every((open) => !open), "steady level under floor x 2.2 stays closed");
assert.ok(run(Array(100).fill(0.003), 0.0001).every((open) => !open), "hiss under MIN stays closed in a silent room");

// speech opens it, the first syllable comes with it (lookahead), a 300 ms hangover follows, then silence again
const levels = [...quiet(20), ...voice(30), ...quiet(40)];
const out = run(levels);
const preroll = 20 + GATE.RUN - 1 - GATE.LOOKAHEAD; // the opening frame is the RUN-th loud one; LOOKAHEAD frames before it go up too
assert.deepEqual(out.slice(0, preroll), Array(preroll).fill(false));
assert.ok(out.slice(preroll, 20).every(Boolean), "a short preroll of the room goes with the first syllable");
assert.ok(out.slice(20, 50).every(Boolean), "every voiced frame passes, including the first");
assert.ok(out.slice(50, 50 + GATE.HANGOVER).every(Boolean), "hangover frames pass");
assert.ok(out.slice(50 + GATE.HANGOVER + 1).every((open) => !open), "silence after the hangover is zeros");

// chatter at less than half the speaker's level is zeroed while he talks: a quiet gap inside the sentence
const sentence = [...voice(20, 0.2), ...Array(30).fill(0.07), ...voice(20, 0.2)]; // 0.07 is above floor x 2.2 but under 0.5 x peak
const inside = run(sentence);
assert.ok(inside.slice(20 + GATE.HANGOVER + 1, 50 + GATE.RUN - 1 - GATE.LOOKAHEAD).every((open) => !open), "chatter between phrases is zeroed");
assert.ok(inside.slice(50).every(Boolean), "the next phrase passes again");

// a soft voice in a quiet room (floor learned near zero) still passes
assert.ok(run([...quiet(5).map(() => 0.001), ...voice(20, 0.01)], 0.001).slice(5, 25).every(Boolean), "soft voice over MIN passes");
console.log("gate ok");
