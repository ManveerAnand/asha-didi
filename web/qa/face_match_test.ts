// Threshold check on real descriptors: `node --experimental-strip-types web/qa/face_match_test.ts` (also run by pytest).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { averageDescriptor, faceDistance, matchFace, MATCH_THRESHOLD, type KnownFace } from "../src/face-match.ts";

const photos: Record<string, number[]> = JSON.parse(readFileSync(new URL("./fixtures/face-descriptors.json", import.meta.url), "utf8"));
const names = Object.keys(photos);
const person = (name: string) => name.slice(0, -1);
const same: number[] = [];
const different: number[] = [];
names.forEach((a, i) => names.slice(i + 1).forEach((b) => (person(a) === person(b) ? same : different).push(faceDistance(photos[a], photos[b]))));
assert.equal(same.length, 4);
assert.ok(Math.max(...same) < MATCH_THRESHOLD - 0.05, `same person too far: ${Math.max(...same)}`);
assert.ok(Math.min(...different) > MATCH_THRESHOLD + 0.05, `different people too close: ${Math.min(...different)}`);

const face = (name: string): KnownFace => ({ name: person(name), role: "asha", descriptor: photos[name] });
const known = [face("collins1"), face("ride1")];
assert.equal(matchFace(photos.collins2, known)?.name, "collins");
assert.equal(matchFace(photos.ride2, known)?.name, "ride");
assert.equal(matchFace(photos.jemison1, known), null);
assert.equal(matchFace(photos.collins1, []), null);
assert.deepEqual(averageDescriptor([[1, 3], [3, 5]]), [2, 4]);
console.log(`OK face match: same <= ${Math.max(...same).toFixed(3)}, different >= ${Math.min(...different).toFixed(3)}, threshold ${MATCH_THRESHOLD}`);
