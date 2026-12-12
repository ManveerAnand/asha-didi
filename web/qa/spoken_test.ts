// node --experimental-strip-types qa/spoken_test.ts
import assert from "node:assert/strict";
import { heardRole, heardYes, renamed, spelledName, spokenName } from "../src/spoken.ts";

assert.equal(spokenName("मेरा नाम रवि है"), "रवि");
for (const heard of ["तो मैंने already", "to maine already", "ok", "haan", "नहीं", "accha theek hai", "wait", "kya", "ye wo", "and the", "so", "yes no", "अच्छा तो"]) {
  assert.equal(spokenName(heard), "", `${heard} is not a name`);
}
for (const [heard, name] of [["Ravi", "Ravi"], ["Ravi Kumar", "Ravi Kumar"], ["सुनीता देवी", "सुनीता देवी"], ["मेरा नाम मनवीर आनंद है", "मनवीर आनंद"],
  ["haan Sunita Devi", "Sunita Devi"], ["Asha", "Asha"]]) assert.equal(spokenName(heard), name, heard);
assert.equal(renamed("naam galat hai, तो मैंने already"), "");
for (const heard of ["M A N V E E R", "m-a-n-v-e-e-r", "em ay en vee ee ee ar", "em ay en vee double e are",
  "एम ए एन वी ई ई आर", "एम ए एन वी डबल ई आर", "mera naam M A N V E E R hai", "spelling M. A. N. V. E. E. R."]) {
  assert.equal(spelledName(heard), "Manveer", heard);
}
assert.equal(spelledName("double u ay"), "", "two letters are not a name");
assert.equal(spelledName("double u ay em"), "Wam");
for (const heard of ["Manveer", "mera naam Ravi Kumar hai", "सुनीता देवी", "aasha"]) assert.equal(spelledName(heard), "", heard);
for (const heard of ["aasha", "ASHA", "मैं आशा हूँ"]) assert.equal(heardRole(heard), "asha", heard);
for (const heard of ["supervisor", "सुपरवाइज़र", "ANM"]) assert.equal(heardRole(heard), "supervisor", heard);
assert.equal(heardRole("haan"), null);
assert.ok(heardYes("haan ji") && heardYes("हाँ") && !heardYes("hansa"));
assert.equal(renamed("supervisor"), null);
assert.equal(renamed("naam galat hai"), "");
assert.equal(renamed("नाम गलत है"), "");
assert.equal(renamed("mera naam Manveer hai"), "Manveer");
assert.equal(renamed("naam badlo, mera naam Manveer hai"), "Manveer");
assert.equal(renamed("नाम बदलो, मेरा नाम मनवीर है"), "मनवीर");
assert.equal(renamed("naam galat hai, M A N V E E R"), "Manveer");
console.log("OK spoken: name, spelling, role, rename");
