// Mirror of pause_kind() in backend/app/brain/smalltalk.py: people talking among themselves, an ask to wait, or a bare
// "abhi nahi". Backend test test_pause_parity keeps the two answering alike.
import { contains, normalizedSet, normalizeToken, tokenize } from "./lexicon.ts";

const TALKING = "hum log baat kar|hum log baat kr|hum log aapas|hum aapas|hum apas|hum baat kar rahe|hum baat kar rahi|"
  + "aapas mein baat|apas mein baat|aapas me baat|apas me baat|we are talking|we re talking|we were talking|"
  + "talking among|talking to each other|not you|not talking to you|not for you|aapse nahi baat|aap se nahi baat|"
  + "aapse baat nahi|aapko nahi bol|"
  + "हम लोग बात कर|हम लोग आपस|हम आपस|हम बात कर रहे|हम बात कर रही|आपस में बात|वी आर टॉकिंग|नॉट यू|"
  + "आपसे नहीं बात|आप से नहीं बात|आपसे बात नहीं|आपको नहीं बोल";
const HOLD = "ek minute|ek min|ek second|ek sec|ruko|ruk jao|rukiye|thoda ruko|zara ruko|jara ruko|wait|hold on|"
  + "chup|chup raho|chup ho jao|shant|stop talking|be quiet|quiet|just a second|just a minute|just a sec|one second|"
  + "one minute|give us a second|give us a minute|please wait|you wait|abhi ruko|"
  + "एक मिनट|एक सेकंड|रुको|रुक जाओ|रुकिए|थोड़ा रुको|ज़रा रुको|जरा रुको|चुप|चुप रहो|चुप हो जाओ|शांत|ठहरो|जस्ट अ सेकंड|जस्ट अ मिनट|वन सेकंड|वन मिनट|प्लीज़ वेट|वेट|अभी रुको";
const HOLD_WORDS = normalizedSet("ek min minute sec second ruko ruk jao rukiye thoda zara jara wait hold on "
  + "chup raho ho shant stop talking be quiet please thahro just a one us give you abhi "
  + "एक मिनट सेकंड रुको रुक जाओ रुकिए थोड़ा ज़रा जरा चुप रहो हो शांत ठहरो प्लीज़ जस्ट अ वन वेट अभी");
const WAIT_IDLE = "abhi nahi|abhi nahin|not now|अभी नहीं|अभी नही";
const WAIT_WORDS = normalizedSet("abhi nahi nahin not now please अभी नहीं नही प्लीज़");
const SMALL = normalizedSet("didi ji aap tum tu sab theek thik hai hain ho ba bate aur or acha achha bahut accha ok okay to toh "
  + "दीदी जी आप तुम तू सब ठीक है हैं हो बा बाटे और अच्छा बहुत ओके तो");

type Household = { name?: string; name_hi?: string | null };

/** "hold": stay quiet and wait. "wait_idle": the same, but only when nothing was asked of her. null: carry on. */
export function pauseKind(transcript: string, households: readonly Household[] = []): "hold" | "wait_idle" | null {
  const words = tokenize(transcript);
  const tokens = new Set(words.filter((word) => word !== "|").map(normalizeToken));
  const names = new Set(households.flatMap((h) => [h.name, h.name_hi]).flatMap((name) => tokenize(name ?? "")).map(normalizeToken));
  for (const small of SMALL) names.delete(small);
  if (!tokens.size || [...tokens].some((token) => names.has(token)) || /\p{Nd}/u.test(transcript)) return null;
  const within = (allowed: Set<string>[]) => [...tokens].every((token) => allowed.some((set) => set.has(token)));
  if (contains(words, TALKING) || (contains(words, HOLD) && tokens.size <= 5 && within([HOLD_WORDS, SMALL]))) return "hold";
  return contains(words, WAIT_IDLE) && within([WAIT_WORDS, SMALL]) ? "wait_idle" : null;
}
