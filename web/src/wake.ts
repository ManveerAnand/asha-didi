// Wakes the sleeping Didi when she hears her name. Only the phone's own recogniser (the app) or the browser's Web Speech:
// never Sarvam, Gemini, /api/stt or the duplex socket. The tap on the idle screen always works without any of this.
import { isNativeApp } from "./api-base.ts";
import { normalizedSet, normalizeToken } from "./nlu/lexicon.ts";
import { diag } from "./voice/debug.ts";
import { checkNativeMicPermission, nativeListen, requestNativeMicPermission } from "./voice/native-speech.ts";

// Recognisers write the name many ways: दीदी, दिदी, दी दी, डीडी; didi, deedi, dedi, di di. "आशा दी" is her name cut short.
const NAME = [
  /(?<![ऀ-ॿ])[दड][ीि]\s?[दड][ीि]/, // दीदी दिदी दीदि डीडी डिडी दी दी
  /(?<![ऀ-ॿ])आशा\s?दी(?![ऀ-ॿ])/,
  /\bd(?:i|ee|e|ea)\s?d{1,2}(?:i|ee|y|ie|e)\b/i, // didi deedi dedi deedee di di diddy
  /\basha\s?d(?:i|ee)\b/i,
];

/** True when what was heard contains her name. Ordinary talk without it never wakes her. */
export const isWakeWord = (heard: string) => NAME.some((pattern) => pattern.test(heard.normalize("NFC")));

const GREETING_WORDS = normalizedSet("hello helo hi hey namaste namaskar suno sunna suniye ok okay asha aasha हेलो हैलो हाय नमस्ते नमस्कार सुनो सुनिए सुनिये ओके आशा");

/** What was said besides the greeting and her name: "Hello Asha Didi, shall we begin?" gives "shall we begin?". */
export function afterName(heard: string): string {
  const text = heard.normalize("NFC");
  const found = NAME.map((pattern) => pattern.exec(text)).filter((match): match is RegExpExecArray => !!match)
    .sort((a, b) => a.index - b.index || b[0].length - a[0].length)[0];
  if (!found) return "";
  const before = text.slice(0, found.index).split(/\s+/).filter((word) => word && !GREETING_WORDS.has(normalizeToken(word.replace(/[,.!?।]+$/u, ""))));
  return [...before, text.slice(found.index + found[0].length)].join(" ").replace(/^[\s,.!?।:;-]+/u, "").trim();
}

/** Wait before the next listen: short after a session that lasted, doubling (to 8 s) while the recogniser keeps failing at once. */
export const nextDelay = (previous: number, lastedMs: number) => lastedMs >= 3_000 ? 300 : Math.min(Math.max(previous, 250) * 2, 8_000);

type Recognition = {
  lang: string; continuous: boolean; interimResults: boolean; maxAlternatives: number;
  start(): void; abort(): void;
  onstart: (() => void) | null; onend: (() => void) | null;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
};
type SpeechWindow = typeof globalThis & { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };

const FATAL = new Set(["not-allowed", "service-not-allowed", "unsupported"]);
/** After her name, the rest of the sentence may still be coming: wait this long for more before waking. */
const SETTLE_MS = 700;
/** After a gap this long the idle screen stops saying she is listening (a quick restart must not make it flicker). */
const GAP_MS = 1_500;

/**
 * Listens until `stop()`. `onWake` fires once, after the mic is released, with everything heard so the rest of the sentence is not lost. `onListening` says whether she is really
 * hearing right now. Gives up quietly (tap only) when there is no recogniser or the mic is refused.
 */
export function watchForName(onWake: (heard: string) => void, onListening: (on: boolean) => void): () => void {
  let live = true;
  let abortSession: (() => void) | undefined;
  let session = 0; // a callback of a session that was halted must not touch the next one
  let timer: number | undefined;
  let settle: number | undefined;
  let last = "";
  let gap: number | undefined;
  let delay = 0;
  let offline = true;
  const native = isNativeApp();
  const Browser = (globalThis as SpeechWindow).SpeechRecognition ?? (globalThis as SpeechWindow).webkitSpeechRecognition;

  const listening = (on: boolean) => {
    clearTimeout(gap);
    if (on) onListening(true);
    else gap = window.setTimeout(() => live && onListening(false), GAP_MS);
  };
  const halt = () => { clearTimeout(timer); session++; abortSession?.(); abortSession = undefined; };
  const giveUp = () => { live = false; halt(); clearTimeout(gap); clearTimeout(settle); onListening(false); };
  const wake = () => {
    if (!live) return;
    live = false;
    halt(); // the mic is let go before the intro's first clip is even queued
    clearTimeout(gap);
    onListening(false);
    onWake(last);
  };
  const heard = (text: string, over = false) => {
    if (!live || !isWakeWord(text)) return;
    last = text;
    clearTimeout(settle);
    if (over) wake();
    else settle = window.setTimeout(wake, SETTLE_MS);
  };
  const again = (mine: number, started: number, fatal?: string) => {
    if (!live || mine !== session) return;
    abortSession = undefined;
    if (fatal && FATAL.has(fatal)) return giveUp();
    if (fatal === "language-not-supported") offline = false; // no on-device pack: the phone's own online recogniser instead
    delay = nextDelay(delay, Date.now() - started);
    listening(false);
    clearTimeout(timer);
    if (!document.hidden) timer = window.setTimeout(run, delay);
  };

  function run() {
    if (!live || document.hidden || abortSession) return;
    const started = Date.now();
    const mine = ++session;
    if (native) {
      const control = new AbortController();
      abortSession = () => control.abort();
      nativeListen({ signal: control.signal, setStop: () => {}, onReady: () => listening(true) }, heard, { lang: "hi-IN", preferOffline: offline, quiet: true })
        .then((text) => { if (text) diag("wake:heard", { text: text.slice(0, 80), name: isWakeWord(text) }); heard(text, true); again(mine, started); }, (error: Error) => again(mine, started, error.message));
    } else if (Browser) {
      const recognition = new Browser();
      Object.assign(recognition, { lang: "hi-IN", continuous: true, interimResults: true, maxAlternatives: 3 });
      let failure: string | undefined;
      abortSession = () => { recognition.onend = recognition.onresult = recognition.onerror = null; try { recognition.abort(); } catch { /* already stopped */ } };
      recognition.onstart = () => listening(true);
      recognition.onresult = (event) => {
        const results = Array.from(event.results);
        const said = results.map((alternatives) => alternatives[0].transcript).join(" ");
        if (isWakeWord(said)) return heard(said);
        for (const alternatives of results) for (const one of Array.from(alternatives)) heard(one.transcript);
      };
      recognition.onerror = (event) => { failure = event.error; };
      recognition.onend = () => again(mine, started, failure);
      try { recognition.start(); } catch { again(mine, started, "unsupported"); }
    } else giveUp();
  }

  const onVisible = () => {
    if (document.hidden) { halt(); listening(false); } // let go of the mic while the app is away
    else if (live) { delay = 0; run(); }
  };
  document.addEventListener("visibilitychange", onVisible);

  void (async () => {
    if (native) {
      // the app asks for the mic as the idle screen opens; refused means the tap only, with no message
      const asked = await checkNativeMicPermission() === "granted" || (await requestNativeMicPermission({ skipNativeRationale: true })).granted;
      if (!asked) return giveUp();
    } else {
      // the browser asks for the mic as the idle screen opens (owner's call); refused or no recogniser means the tap only
      if (!Browser) return giveUp();
      const mic = await navigator.permissions?.query({ name: "microphone" as PermissionName }).catch(() => null);
      if (mic?.state === "denied") return giveUp();
      if (mic?.state !== "granted") {
        const stream = await navigator.mediaDevices?.getUserMedia({ audio: true }).catch(() => null);
        if (!stream) return giveUp();
        stream.getTracks().forEach((track) => track.stop()); // only the permission was wanted; Web Speech opens its own mic
      }
    }
    if (live) run();
  })();

  return () => {
    live = false;
    document.removeEventListener("visibilitychange", onVisible);
    halt();
    clearTimeout(gap);
    clearTimeout(settle);
  };
}
