// Full-duplex voice, on by default (`?duplex=0` turns it off). Same exports as ./index so main.tsx only swaps the import.
// One mic stream -> AudioWorklet -> 16 kHz PCM16 over /api/voice/stream. The server proxies Sarvam streaming
// STT, runs the existing /converse brain turn and streams the reply's speech back.
// Reconnects cleanly after Sarvam's 60 s idle close without losing the draft; falls back to classic (and
// offline Bulbul clips) if Sarvam is out of credits or unavailable.
import { api, ApiError, workspaceId, type ConversationReply, type ConversationScreen } from "../api";
import { wsApiUrl } from "../api-base";
import { isGeminiMode, isLocalOnlyMode } from "../engine";
import { diag } from "./debug";
import * as classic from "./index";
import { whenUnmuted } from "./native-speech.ts";
import { playback, resetPlayback } from "../speech-meter";
import { NearVoiceGate } from "./gate";
import { isGarbledTranscript, MIC_AUDIO_CONSTRAINTS } from "./vad";

export { isGarbledTranscript, MIC_AUDIO_CONSTRAINTS } from "./vad";

type ListenOptions = Parameters<typeof classic.listenOnce>[0];
type Turn = { resolve: (reply: ConversationReply) => void; reject: (error: Error) => void };
type DuplexEvent = { event: string; at: number; value?: string | number };

declare global {
  interface Window { __ashaDuplexLog: DuplexEvent[] }
}

const enabled = typeof location === "undefined" || new URLSearchParams(location.search).get("duplex") !== "0";
// `?gate=0` sends the mic as is (no near-voice gate), for comparing in a noisy room.
const nearGateOn = typeof location === "undefined" || new URLSearchParams(location.search).get("gate") !== "0";
const nearGate = new NearVoiceGate();
const FRAME = 320; // 20 ms at 16 kHz
const SEND_FRAMES = 5; // 100 ms per socket message
const PREROLL_FRAMES = 15; // 300 ms kept so a barge-in's first syllable reaches STT
const BARGE_FRAMES = 4; // 80 ms sustained voice above echo floor -> stops playback well under 200 ms
const ECHO_GRACE_MS = 220; // ignore speaker transient right as Didi starts speaking
const MERGE_MS = 1200; // a story has thinking pauses; a cut-off visit continues as a follow-up turn anyway
const MERGE_QUESTION_MS = 300; // "aaj kahan jaana hai?": a finished question needs no wait
const MERGE_CONTINUES_MS = 3800; // her last word promises more ("aur", "phir", "BP", "ka")
const START_WAIT_MS = 8500;
const LISTEN_LIMIT_MS = 60_000; // a full visit story can run past 25 s
const TURN_TIMEOUT_MS = 11_000; // past the server's own 8 s deadline: a silent socket must not leave her stuck on "soch rahi hoon"
const CONTINUES = /(?:^|\s)(?:aur|or|phir|fir|ki|ka|ke|ko|mein|me|se|par|bp|बीपी|और|फिर|की|का|के|को|में|से|पर|तो|to|ki\s+wajah|matlab|yaani|यानी)[\s,.]*$/i;
const log: DuplexEvent[] = [];
let socket: WebSocket | undefined;
let opening: Promise<WebSocket> | undefined;
let broken = !enabled;
let brokenAt = 0;
let lostMidListen = false; // the live stream died under her: she is asked to repeat, never left in silence
const RETRY_DUPLEX_MS = 60_000; // one failure must not cost the whole demo its duplex voice
let capture: { stream: MediaStream; context: AudioContext } | undefined;
let player: AudioContext | undefined;
let sources: AudioBufferSourceNode[] = [];
let playEnd = 0;
let firstAt = 0; // when the first chunk of this reply starts, on the player's clock
let playing = Promise.resolve(); // decodes run in arrival order; speech_end waits behind them
let gate: "idle" | "listen" | "speak" = "idle";
let speakStartedAt = 0;
let speakFloor = 0.015; // adaptive echo floor while Didi is speaking
let pending: Int16Array[] = [];
let preroll: Int16Array[] = [];
let loudFrames = 0;
let floor = 0.005; // idle-learned room level; the near-voice gate and barge-in both read it
let barged = false;
let turnId = 0;
let lastSpeechText = "";
let speechFailed = false;
let silent = false;
/** Silent replies: the server sends no speech after a turn (a danger line is still asked for with speak()). */
export function setDuplexSilent(on: boolean) { silent = on; }
const turns = new Map<number, Turn>();
let speechDone: ((interrupted: boolean) => void) | undefined;
let speech: Promise<boolean> | undefined; // settles when the streamed reply finished or was interrupted
let listener: {
  onPartial?: (text: string) => void; onFinal: (text: string) => void; onVad: (speaking: boolean) => void;
  onLost: () => void;
} | undefined;
const heard: string[] = []; // finals that arrived while nobody was listening (barge-in speech)

if (typeof window !== "undefined") window.__ashaDuplexLog = log;

function mark(event: string, value?: string | number) {
  if (log.length === 200) log.shift();
  log.push({ event, at: performance.now(), ...(value === undefined ? {} : { value }) });
  console.info(`[asha] duplex:${event}${value === undefined ? "" : ` ${value}`}`);
}

const WORKLET = `registerProcessor("pcm-tap", class extends AudioWorkletProcessor {
  constructor() { super(); this.buffer = new Float32Array(${FRAME}); this.size = 0; }
  process([input]) {
    const channel = input[0];
    if (channel) for (const sample of channel) {
      this.buffer[this.size++] = sample;
      if (this.size === ${FRAME}) { this.port.postMessage(this.buffer.slice()); this.size = 0; }
    }
    return true;
  }
});`;

function beginSpeech() {
  resetPlayback();
  gate = "speak";
  speakStartedAt = performance.now();
  speakFloor = Math.max(0.015, floor * 2);
  speechFailed = false;
  preroll = [];
  loudFrames = 0;
  speech = new Promise<boolean>((resolve) => {
    speechDone = (interrupted) => { speechDone = undefined; resolve(interrupted); };
  });
}

function stopPlayback() {
  for (const source of sources) { try { source.stop(); } catch { /* already ended */ } }
  sources = [];
  playEnd = 0;
}

function frame(samples: Float32Array) {
  let sumSq = 0;
  for (let i = 0; i < samples.length; i++) sumSq += samples[i] * samples[i];
  const rms = Math.sqrt(sumSq / samples.length);
  const pcm = Int16Array.from(samples, (sample) => Math.max(-32768, Math.min(32767, sample * 32768)));
  if (gate === "speak") {
    preroll.push(pcm);
    if (preroll.length > PREROLL_FRAMES) preroll.shift();
    const elapsed = performance.now() - speakStartedAt;
    if (elapsed < ECHO_GRACE_MS) {
      // Learn initial speaker-bleed echo level right as playback begins so Didi doesn't barge in on herself.
      speakFloor = Math.max(speakFloor, rms * 1.15);
      loudFrames = 0;
      return;
    }
    // Adaptive Android echo gate: requires voice energy significantly above both ambient and speaker echo floor.
    const bargeThreshold = Math.max(0.04, floor * 4.5, speakFloor * 1.8);
    if (rms > bargeThreshold) {
      loudFrames += 1;
    } else {
      loudFrames = 0;
      speakFloor = speakFloor * 0.92 + rms * 0.08;
    }
    if (loudFrames >= BARGE_FRAMES) {
      const bargeAt = performance.now();
      mark("barge-detected");
      stopPlayback();
      const stopLatencyMs = Math.round(
        (performance.now() - bargeAt) + ((player?.outputLatency ?? 0) + (player?.baseLatency ?? 0)) * 1000,
      );
      mark("barge-stopped", stopLatencyMs);
      diag("duplex:barge", { stopMs: stopLatencyMs, rms: Number(rms.toFixed(4)), threshold: Number(bargeThreshold.toFixed(4)) });
      if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "interrupt" }));
      barged = true;
      gate = "listen";
      pending = preroll;
      preroll = [];
      nearGate.reset();
      speechDone?.(true);
    }
    return;
  }
  if (gate === "idle") {
    floor = floor * 0.95 + rms * 0.05;
    return;
  }
  // Not a near voice: zeros go up instead, so Sarvam's VAD hears silence at the real pace and ends the utterance.
  const out = nearGateOn ? nearGate.push(pcm, rms, floor) : pcm;
  if (out) pending.push(out);
  if (pending.length >= SEND_FRAMES && socket?.readyState === WebSocket.OPEN) {
    const out = new Int16Array(pending.reduce((size, chunk) => size + chunk.length, 0));
    let offset = 0;
    for (const chunk of pending) { out.set(chunk, offset); offset += chunk.length; }
    socket.send(out.buffer);
    pending = [];
  }
}

async function play(data: ArrayBuffer) {
  player ??= new AudioContext();
  if (player.state !== "running") await player.resume().catch(() => {});
  if (!sources.length) await whenUnmuted(); // first chunk only: the recogniser's beep mute must be lifted
  const bytes = new Uint8Array(data);
  let buffer: AudioBuffer;
  if (bytes[0] === 2) {
    const pcm = new Int16Array(data.slice(1));
    buffer = player.createBuffer(1, pcm.length, 16000);
    buffer.getChannelData(0).set(Float32Array.from(pcm, (sample) => sample / 32768));
  } else {
    buffer = await player.decodeAudioData(data.slice(1));
  }
  if (gate !== "speak") return; // interrupted while decoding
  const source = player.createBufferSource();
  source.buffer = buffer;
  source.connect(player.destination);
  const at = Math.max(player.currentTime + 0.02, playEnd);
  if (!sources.length && !playEnd) {
    mark("first-audio");
    classic.logPlayed("bulbul (duplex)");
  }
  source.start(at);
  if (!sources.length && !playEnd) { firstAt = at; playback.start = performance.now() + (at - player.currentTime) * 1000; }
  playEnd = at + buffer.duration;
  playback.queued = playEnd - firstAt;
  sources.push(source);
  source.onended = () => { sources = sources.filter((item) => item !== source); };
}

function fail() {
  broken = true;
  brokenAt = Date.now();
  socket = undefined;
  gate = "idle";
  stopPlayback();
  turns.forEach(({ reject }) => reject(new Error("network")));
  turns.clear();
  speechDone?.(false);
  listener?.onFinal("");
  capture?.stream.getTracks().forEach((track) => track.stop());
  void capture?.context.close().catch(() => {});
  capture = undefined;
}

async function open(): Promise<WebSocket> {
  if (socket?.readyState === WebSocket.OPEN) return socket;
  if (opening) return opening;
  // Don't open doomed duplex sockets when Sarvam is out of credits or missing.
  const health = await classic.sarvamHealth();
  if (health !== "ok") {
    broken = true;
    brokenAt = Date.now();
    throw new Error("no-credits");
  }
  opening = (async () => {
    if (!capture) {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: MIC_AUDIO_CONSTRAINTS,
      });
      const context = new AudioContext({ sampleRate: 16000 });
      const url = URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" }));
      await context.audioWorklet.addModule(url);
      URL.revokeObjectURL(url);
      const tap = new AudioWorkletNode(context, "pcm-tap");
      tap.port.onmessage = ({ data }) => frame(data as Float32Array);
      context.createMediaStreamSource(stream).connect(tap);
      capture = { stream, context };
    }
    await capture.context.resume();
    const ws = new WebSocket(
      wsApiUrl(`/api/voice/stream?ws=${encodeURIComponent(workspaceId)}`),
    );
    ws.binaryType = "arraybuffer";
    await new Promise<void>((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error("network")), 6000);
      ws.onmessage = ({ data }) => {
        if (typeof data === "string" && JSON.parse(data).type === "ready") { clearTimeout(timeout); resolve(); }
      };
      ws.onclose = (ev) => {
        clearTimeout(timeout);
        if (ev.code === 4402) {
          classic.markSarvamUnavailable("duplex-4402");
          reject(new Error("no-credits"));
          return;
        }
        reject(new Error("network"));
      };
    });
    ws.onmessage = ({ data }) => {
      if (typeof data !== "string") {
        if (gate === "speak") playing = playing.then(() => play(data as ArrayBuffer)).catch(() => {});
        return;
      }
      const message = JSON.parse(data);
      if (message.type === "partial") listener?.onPartial?.(message.text);
      else if (message.type === "vad") listener?.onVad(message.speaking);
      else if (message.type === "stt_failed") {
        // Server tried reconnect, then batch transcription, and nothing heard her: use /api/stt next, retry duplex later.
        mark("stt-failed");
        broken = true;
        brokenAt = Date.now();
        lostMidListen = true;
        listener?.onLost();
        ws.close(1000);
      } else if (message.type === "final") {
        mark("final", message.text.length);
        if (listener) listener.onFinal(message.text);
        else if (!NOISE.test(message.text)) heard.push(message.text);
      } else if (message.type === "turn") {
        mark("turn-result", message.status);
        const turn = turns.get(message.turn);
        turns.delete(message.turn);
        if (message.status === 200) {
          lastSpeechText = message.result?.reply?.speech ?? "";
          turn?.resolve(message.result);
        } else {
          turn?.reject(new ApiError(message.status, String(message.error)));
        }
      } else if (message.type === "speech_end" && gate === "speak") {
        mark("speech-end");
        if (message.error === "tts") {
          speechFailed = true;
          speechDone?.(false);
          return;
        }
        void playing.then(() => {
          playback.done = true;
          const wait = player && playEnd ? Math.max(0, (playEnd - player.currentTime) * 1000) : 0;
          setTimeout(() => speechDone?.(false), wait);
        });
      }
    };
    // The server closes after Sarvam's 60 s no-audio timeout; reconnect lazily without losing the draft.
    ws.onclose = (ev) => {
      if (socket === ws) {
        socket = undefined;
        diag("duplex:close", { code: ev.code });
        if (ev.code === 4402) {
          classic.markSarvamUnavailable("duplex-4402");
          fail();
          return;
        }
        turns.forEach(({ reject }) => reject(new Error("reconnect")));
        turns.clear();
        if (gate === "speak") speechFailed = true;
        speechDone?.(false);
        if (listener && ev.code !== 1000) {
          // Closed under a live listen: the next utterance goes through REST /api/stt for a minute, then duplex retries.
          broken = true;
          brokenAt = Date.now();
          lostMidListen = true;
        }
        listener?.onLost();
      }
    };
    socket = ws;
    mark("socket-open");
    diag("duplex:open");
    return ws;
  })().catch((error) => { fail(); throw error; }).finally(() => { opening = undefined; });
  return opening;
}

// The duplex socket is Sarvam STT and TTS, so local-only and Gemini modes use the classic functions.
const bypass = () => {
  if (broken && enabled && Date.now() - brokenAt > RETRY_DUPLEX_MS) broken = false;
  return broken || isLocalOnlyMode() || isGeminiMode();
};

// Streaming STT emits lone exclamations ("अरे", "हैं") from breaths and room noise; they are never a turn.
/** How long to wait for more speech after a final: questions go at once, a trailing "aur"/"BP" waits longest. */
export function mergeWait(last: string): number {
  if (CONTINUES.test(last)) return MERGE_CONTINUES_MS;
  return /[?？]\s*$/.test(last) ? MERGE_QUESTION_MS : MERGE_MS;
}

const NOISE = /^(?:\s|[.,!?।]|arre|are|arey|oh|o|hai|hain|hmm|hm|um|uh|अरे|ओह|ओ|है|हैं|हम्म|ह्म्म|अं)*$/i;

export async function listenOnce(opts: ListenOptions = {}): Promise<string> {
  if (bypass()) return classic.listenOnce(opts);
  opts.onState?.("opening");
  try { await open(); } catch { return classic.listenOnce(opts); }
  if (opts.signal?.aborted) throw new Error("no-speech");
  barged = false;
  lostMidListen = false;
  nearGate.reset();
  gate = "listen";
  opts.onState?.("listening");
  mark("listen-start");
  const hold = Boolean(opts.hold);
  return new Promise<string>((resolve, reject) => {
    const parts = [...heard.splice(0)];
    let latest = "";
    let merge: ReturnType<typeof setTimeout> | undefined;
    let speaking = false;
    const startWait = hold ? undefined : setTimeout(() => { if (!parts.length && !speaking) finish(new Error("no-speech")); }, START_WAIT_MS);
    const limit = setTimeout(() => finish(), LISTEN_LIMIT_MS);
    function finish(error?: Error) {
      clearTimeout(merge);
      if (startWait) clearTimeout(startWait);
      clearTimeout(limit);
      opts.signal?.removeEventListener("abort", abort);
      listener = undefined;
      gate = "idle";
      const text = [...parts, latest].join(" ").trim();
      mark("transcript", text.length);
      if (error || !text) reject(error ?? new Error(lostMidListen ? "stt-retry" : socket ? "no-speech" : "network"));
      else if (isGarbledTranscript(text)) {
        diag("stt:garbled", { source: "duplex", len: text.length });
        reject(new Error("no-speech"));
      } else resolve(text);
    }
    function abort() { finish(new Error("no-speech")); }
    function settle() {
      if (hold) return;
      clearTimeout(merge);
      merge = setTimeout(() => finish(), mergeWait(parts.at(-1) ?? ""));
    }
    opts.signal?.addEventListener("abort", abort, { once: true });
    listener = {
      onLost: () => { latest = ""; finish(); }, // what she already finished saying still counts; an empty turn becomes "stt-retry"
      onPartial: (text) => { latest = text; opts.onPartial?.([...parts, text].join(" ").trim()); },
      onVad: (now) => { speaking = now; if (now) clearTimeout(merge); },
      onFinal: (text) => {
        if (!socket) return finish();
        latest = "";
        if (!NOISE.test(text) && !isGarbledTranscript(text)) parts.push(text.trim());
        if (!speaking) settle();
      },
    };
    stopNow = () => finish();
    if (parts.length && !hold) settle();
  });
}

let stopNow: () => void = () => {};
let duplexHoldActive = false;

export function stopListening(): void {
  duplexHoldActive = false;
  if (bypass()) return classic.stopListening();
  stopNow();
}

export function isHolding(): boolean {
  return duplexHoldActive || classic.isHolding();
}

export async function startHold(opts: Omit<ListenOptions, "hold"> = {}): Promise<string> {
  if (bypass()) return classic.startHold(opts);
  duplexHoldActive = true;
  // Open first: if duplex cannot start, the classic hold takes over so releasing the button still ends the turn.
  try { await open(); } catch {
    if (!duplexHoldActive) throw new Error("no-speech"); // released while the socket was opening
    duplexHoldActive = false;
    return classic.startHold(opts);
  }
  if (!duplexHoldActive) throw new Error("no-speech");
  try {
    return await listenOnce({ ...opts, hold: true });
  } finally {
    duplexHoldActive = false;
  }
}

export function endHold(): void {
  if (duplexHoldActive) {
    duplexHoldActive = false;
    stopNow();
    return;
  }
  classic.endHold();
}

export function cancelHold(): void {
  if (duplexHoldActive) {
    duplexHoldActive = false;
    stopNow();
    return;
  }
  classic.cancelHold();
}

export const startHoldOffline = classic.startHoldOffline;

export async function converse(session_id: string | null, transcript: string, screen: ConversationScreen,
  household_id?: number, guided?: boolean, turn_id?: string): Promise<ConversationReply> {
  if (bypass()) return api.converse(session_id, transcript, screen, household_id, guided, turn_id);
  if (socket?.readyState !== WebSocket.OPEN) {
    // Reconnect transparently after Sarvam's 60 s idle close, keeping session_id and draft intact.
    try { await open(); } catch { return api.converse(session_id, transcript, screen, household_id, guided, turn_id); }
  }
  if (!socket || socket.readyState !== WebSocket.OPEN) {
    return api.converse(session_id, transcript, screen, household_id, guided, turn_id);
  }
  const id = ++turnId;
  if (!silent) beginSpeech(); // the server streams speech right after the reply, before React calls speak()
  mark("turn-sent");
  socket.send(JSON.stringify({ type: "turn", turn: id, silent, request: { session_id, transcript, screen, household_id, guided: !!guided, turn_id } }));
  try {
    return await new Promise<ConversationReply>((resolve, reject) => {
      turns.set(id, { resolve, reject });
      setTimeout(() => {
        if (!turns.delete(id)) return;
        diag("duplex:turn-timeout");
        reject(new Error("reconnect"));
      }, TURN_TIMEOUT_MS);
    });
  } catch (err) {
    // Socket closed as we sent the turn, or the server never answered: preserve the draft via REST /api/converse.
    // The same turn_id makes the REST replay safe: a turn the server already ran returns its first result.
    if (err instanceof Error && (err.message === "reconnect" || err.message === "network")) {
      gate = "idle";
      speech = undefined;
      return api.converse(session_id, transcript, screen, household_id, guided, turn_id);
    }
    throw err;
  }
}

export async function speak(text: string, localAudio?: HTMLAudioElement): Promise<void> {
  if (bypass() || localAudio || socket?.readyState !== WebSocket.OPEN) {
    gate = "idle";
    speech = undefined;
    return classic.speak(text, localAudio);
  }
  if (!speech) {
    // Speech not already streaming from a turn (e.g. a retry): ask for it explicitly.
    lastSpeechText = text;
    beginSpeech();
    socket.send(JSON.stringify({ type: "speak", text, turn: ++turnId }));
  }
  const interrupted = await speech!;
  speech = undefined;
  const failed = speechFailed;
  speechFailed = false;
  if (!interrupted && gate === "speak") gate = "idle";
  // Never be silent: if duplex TTS errored while online with credits, try whole-reply /api/tts
  // via classic.speak; only fall back to stitched offline clips when offline, local-only, or out of credits.
  if (failed && !interrupted) {
    const fallbackText = text || lastSpeechText;
    const online = typeof navigator === "undefined" || navigator.onLine;
    // ask (cached after the first call): duplex never fills the classic status, so "unknown" must not mean offline clips
    if (online && !isLocalOnlyMode() && await classic.sarvamHealth() === "ok") {
      await classic.speak(fallbackText);
    } else {
      await classic.speakOffline(fallbackText);
    }
  }
}

export function cancelSpeech(): void {
  classic.cancelSpeech();
  if (gate === "speak") {
    stopPlayback();
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "interrupt" }));
    gate = "idle";
    speechDone?.(false);
  }
  speech = undefined;
}

/** True once after the user talked over Didi; main.tsx then keeps listening even if no reply was expected. */
export function bargedIn(): boolean {
  const value = barged;
  barged = false;
  return value;
}
