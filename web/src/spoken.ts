// What the new-face screen understands by voice: a name, its spelling, and the role. qa/spoken_test.ts checks it.
const FILLERS = new Set(["मेरा", "नाम", "है", "मैं", "हूँ", "हूं", "जी", "my", "name", "is", "i", "am", "i'm", "mera", "naam", "hai", "main", "hoon", "ji",
  // a greeting to Didi is not a name: "hello didi" must not be saved as one
  "hello", "hi", "hey", "namaste", "namaskar", "didi", "हेलो", "हैलो", "हलो", "नमस्ते", "नमस्कार", "दीदी",
  // a misheard reply is not a name: "तो मैंने already" -> "" and she is asked again
  "to", "toh", "तो", "maine", "mene", "मैंने", "मैने", "already", "ऑलरेडी", "ओके", "ok", "okay", "haan", "han", "हाँ", "हां", "yes", "yeah", "येस",
  "nahi", "nahin", "नहीं", "नही", "no", "नो", "accha", "acha", "अच्छा", "theek", "thik", "ठीक", "wait", "वेट", "ruko", "रुको",
  "kya", "क्या", "ye", "yeh", "yah", "ये", "यह", "wo", "woh", "vo", "वो", "वह", "and", "aur", "और", "the", "so", "but", "then", "this", "that", "what",
  "bhi", "भी", "please", "sorry", "thanks", "thank", "you", "bas", "बस", "abhi", "अभी", "kuch", "कुछ"]);
const words = (heard: string) => heard.normalize("NFC").replace(/[।.,!?\-–_]/g, " ").split(/\s+/).filter(Boolean);

/** "मेरा नाम रवि है" -> "रवि". Whole words only, so a name that contains one of these is left alone. */
export const spokenName = (heard: string) => words(heard).filter((word) => !FILLERS.has(word.toLowerCase())).slice(0, 3).join(" ");

// Letter names as a recogniser writes them, in Latin and in Devanagari.
const LETTERS: Record<string, string> = {
  a: "ay ey ए", b: "bee be बी", c: "see sea cee सी", d: "dee डी", e: "ee ई इ", f: "ef eff एफ एफ़", g: "gee जी",
  h: "aitch haitch ech एच", i: "eye आई आइ", j: "jay जे", k: "kay के", l: "el ell एल", m: "em एम", n: "en एन", o: "oh ओ",
  p: "pee pea पी", q: "cue queue क्यू", r: "ar are आर", s: "es ess एस", t: "tee tea टी", u: "you yu यू", v: "vee वी",
  w: "doubleyou डब्ल्यू डबल्यू", x: "ex एक्स", y: "why wai वाई", z: "zed zee ज़ेड जेड",
};
const LETTER = new Map(Object.entries(LETTERS).flatMap(([letter, names]) =>
  [letter, ...names.split(" ")].map((name) => [name.normalize("NFC"), letter] as const)));
const DOUBLE = /^(double|डबल)$/i;
// not the name fillers: "i" is a letter here
const AROUND = new Set(["spelling", "स्पेलिंग", "mera", "my", "name", "naam", "नाम", "मेरा", "is", "hai", "है"]);

/** "M A N V E E R" or "एम ए एन वी ई ई आर" -> "Manveer". Empty unless every word is a letter, three or more. */
export function spelledName(heard: string) {
  const said = words(heard).map((word) => word.toLowerCase()).filter((word) => !AROUND.has(word));
  let name = "";
  for (let i = 0; i < said.length; i++) {
    const twice = DOUBLE.test(said[i]);
    const letter = LETTER.get(said[twice ? ++i : i] ?? "");
    if (!letter) return "";
    name += !twice ? letter : letter === "u" ? "w" : letter + letter;
  }
  return name.length < 3 ? "" : name[0].toUpperCase() + name.slice(1);
}

export const heardRole = (heard: string): "asha" | "supervisor" | null => {
  const text = heard.normalize("NFC");
  return /supervisor|\banm\b|सुपरवाइ|एएनएम/i.test(text) ? "supervisor" : /\ba?asha\b|आशा/i.test(text) ? "asha" : null;
};

/** A yes to "क्या आप सुपरवाइज़र बनकर देखेंगे?" */
export const heardYes = (heard: string) => /^(haan|han|yes|ji haan|zaroor|हाँ|हां|जी हाँ|ज़रूर)(\s|$)/i.test(words(heard).join(" "));

// words around a name change: "naam galat hai", "mera naam badlo, Manveer hai"
const CHANGE = new Set(["galat", "ghalat", "गलत", "ग़लत", "badlo", "badal", "badliye", "badalna", "बदलो", "बदल", "बदलिए", "बदलना",
  "change", "wrong", "nahi", "nahin", "नहीं", "theek", "thik", "ठीक", "sahi", "सही", "karo", "kijiye", "करो", "कीजिए", "do", "दो",
  "please", "to", "तो", "ka", "का", "ki", "की", "ke", "के", "aur", "और", "actually", "not", "it's", "its", "the", "my", "your",
  "aapne", "आपने", "suna", "सुना", "likha", "लिखा", "should", "be", "kar", "कर", "dijiye", "दीजिए", "it", "रखो", "rakho", "rakhiye", "रखिए"]);

/**
 * On the role question: null when she is not talking about her name; "" when she wants it changed but gave none
 * ("naam galat hai"); else the new name ("mera naam Manveer hai", "naam badlo, M A N V E E R").
 */
export function renamed(heard: string): string | null {
  if (!/naam|name|नाम/i.test(heard)) return null;
  const spelled = spelledName(words(heard).filter((word) => !CHANGE.has(word.toLowerCase())).join(" "));
  if (spelled) return spelled;
  return spokenName(words(heard).filter((word) => !CHANGE.has(word.toLowerCase())).join(" "));
}
