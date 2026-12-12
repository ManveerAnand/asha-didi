// Which of her prompts get Haan / Nahi buttons. Only a true yes/no question does; a question that asks who, which,
// where or what is answered by voice (or by picking a house), never by a yes.
const OPEN = /\b(?:kaun|kaunsa|kaunse|kaunsi|kis|kise|kisse|kisko|kiske|kiska|kiski|kinhe|kinka|kitne|kitna|kitni|kahan|kahaan|kab|kaise|kyun|kyon|naam|batayiye|bataiye|boliye|batao|bolo|which|what|who|where|when|how|why)\b|कौन|किस|कितन|कहाँ|कहां|कब|कैसे|क्यों|क्यूँ|नाम|बताइए|बताइये|बताईये|बोलिए/iu;
// "Kya" in the middle of a sentence asks what ("Aaj kya hua?"); a leading one only opens a yes/no when it is not "Kya badalna hai?".
const KYA_INSIDE = /\S\s+(?:kya|क्या)(?:\s|$)/iu;
const CHOICE = /\s(?:ya|या|or)\s/iu;
const OFFER = /(?:\b(?:doon|dun|du|karoon|karun|loon|lun)|दूँ|दूं|करूँ|करूं|लूँ|लूं)\s*\?$/iu; // "Likh doon?"
const CONFIRM = /(?:\b(?:sahi|theek|thik)\s+hai|(?:सही|ठीक)\s+है)(?:\s+(?:na|ना))?\s*\?$/iu; // "Sahi hai na?"
const GOING_ON = /\b(?:raha|rahi|rahe)\s+(?:hai|hain)\s*\?$|(?:रहा|रही|रहे)\s+(?:है|हैं)\s*\?$/iu; // "Aaj bhi khoon aa raha hai?"
const KYA_HAI = /^(?:kya|क्या)\s.*(?:\b(?:hai|hain|tha|thi)|(?:है|हैं|था|थी))\s*\?$/iu;
const INFINITIVE = /\S(?:na|ne|ना|ने)\s+(?:hai|hain|है|हैं)\s*\?$/iu; // "Kya badalna hai?" asks what to change

/** The last question of what she said: that is what the buttons would answer. */
export const lastQuestion = (prompt: string) => prompt.trim().split(/(?<=[.!?।])\s+/).filter((part) => part.endsWith("?")).pop() ?? "";

export function isOpenQuestion(prompt: string): boolean {
  const ask = lastQuestion(prompt) || prompt;
  return OPEN.test(ask) || KYA_INSIDE.test(ask) || (/^(?:kya|क्या)\s/iu.test(ask) && INFINITIVE.test(ask));
}

export function isYesNo(prompt: string): boolean {
  const ask = lastQuestion(prompt);
  if (!ask || isOpenQuestion(ask) || CHOICE.test(ask)) return false;
  return OFFER.test(ask) || CONFIRM.test(ask) || GOING_ON.test(ask) || KYA_HAI.test(ask);
}
