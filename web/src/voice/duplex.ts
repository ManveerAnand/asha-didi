// Full-duplex voice prototype behind `?duplex=1`. Same exports as ./index so main.tsx only swaps the import.
// One mic stream -> AudioWorklet -> 16 kHz PCM16 over /api/voice/stream. The server proxies Sarvam streaming
// STT, runs the existing /converse brain turn and streams the reply's speech back. Any socket failure falls
// back to the classic walkie-talkie path for the rest of the page session.
import { api, ApiError, type ConversationReply, type ConversationScreen } from "../api";
import * as classic from "./index";

type ListenOptions = Parameters<typeof classic.listenOnce>[0];
type Turn = { resolve: (reply: ConversationReply) => void; reject: (error: Error) => void };
type DuplexEvent = { event: string; at: number; value?: string | number };

declare global {
  interface Window { __ashaDuplexLog: DuplexEvent[] }
}

const enabled = typeof location !== "undefined" && new URLSearchParams(location.search).get("duplex") === "1";
const FRAME = 320; // 20 ms at 16 kHz
const SEND_FRAMES = 5; // 100 ms per socket message
const PREROLL_FRAMES = 15; // 300 ms kept so a barge-in's first syllable reaches STT
const BARGE_FRAMES = 3; // 60 ms of loud frames while Didi talks
const MERGE_MS = 300; // a final followed by new speech this soon is one utterance with a pause
const START_WAIT_MS = 7000;
const LISTEN_LIMIT_MS = 20_000;
const log: DuplexEvent[] = [];
let socket: WebSocket | undefined;
let opening: Promise<WebSocket> | undefined;
let broken = !enabled;
let capture: { stream: MediaStream; context: AudioContext } | undefined;
let player: AudioContext | undefined;
let sources: AudioBufferSourceNode[] = [];
let playEnd = 0;
let playing = Promise.resolve(); // decodes run in arrival order; speech_end waits behind them
let gate: "idle" | "listen" | "speak" = "idle";
let pending: Int16Array[] = [];
let preroll: Int16Array[] = [];
let loudFrames = 0;
let floor = 0.01;
let barged = false;
let turnId = 0;
const turns = new Map<number, Turn>();
let speechDone: ((interrupted: boolean) => void) | undefined;
let speech: Promise<boolean> | undefined; // settles when the streamed reply finished or was interrupted
let listener: {
  onPartial?: (text: string) => void; onFinal: (text: string) => void; onVad: (speaking: boolean) => void;
} | undefined;
const heard: string[] = []; // finals that arrived while nobody was listening (barge-in speech)

if (typeof window !== "undefined") window.__ashaDuplexLog = log;

function mark(event: string, value?: string | number) {
  if (log.length === 200) log.shift();
  log.push({ event, at: performance.now(), ...(value === undefined ? {} : { value }) });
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
  gate = "speak";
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
  const rms = Math.sqrt(samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length);
  const pcm = Int16Array.from(samples, (sample) => Math.max(-32768, Math.min(32767, sample * 32768)));
  if (gate === "speak") {
    preroll.push(pcm);
    if (preroll.length > PREROLL_FRAMES) preroll.shift();
    // shortcut: fixed energy gate tuned on desktop fake capture; calibrate echo residue on real Android phones.
    loudFrames = rms > Math.max(0.03, floor * 4) ? loudFrames + 1 : 0;
    if (loudFrames >= BARGE_FRAMES) {
      mark("barge-detected");
      stopPlayback();
      mark("barge-stopped", Math.round(((player?.outputLatency ?? 0) + (player?.baseLatency ?? 0)) * 1000));
      socket?.send(JSON.stringify({ type: "interrupt" }));
      barged = true;
      gate = "listen";
      pending = preroll;
      preroll = [];
      speechDone?.(true);
    }
    return;
  }
  if (gate === "idle") {
    floor = floor * 0.95 + rms * 0.05;
    return;
  }
  pending.push(pcm);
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
  if (!sources.length && !playEnd) mark("first-audio");
  source.start(at);
  playEnd = at + buffer.duration;
  sources.push(source);
  source.onended = () => { sources = sources.filter((item) => item !== source); };
}

function fail() {
  broken = true;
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
  opening = (async () => {
    if (!capture) {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true } });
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
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/voice/stream`);
    ws.binaryType = "arraybuffer";
    await new Promise<void>((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error("network")), 6000);
      ws.onmessage = ({ data }) => {
        if (typeof data === "string" && JSON.parse(data).type === "ready") { clearTimeout(timeout); resolve(); }
      };
      ws.onclose = () => { clearTimeout(timeout); reject(new Error("network")); };
    });
    ws.onmessage = ({ data }) => {
      if (typeof data !== "string") {
        if (gate === "speak") playing = playing.then(() => play(data as ArrayBuffer)).catch(() => {});
        return;
      }
      const message = JSON.parse(data);
      if (message.type === "partial") listener?.onPartial?.(message.text);
      else if (message.type === "vad") listener?.onVad(message.speaking);
      else if (message.type === "final") {
        mark("final", message.text.length);
        if (listener) listener.onFinal(message.text);
        else if (!NOISE.test(message.text)) heard.push(message.text);
      } else if (message.type === "turn") {
        mark("turn-result", message.status);
        const turn = turns.get(message.turn);
        turns.delete(message.turn);
        if (message.status === 200) turn?.resolve(message.result);
        else turn?.reject(new ApiError(message.status, String(message.error)));
      } else if (message.type === "speech_end" && gate === "speak") {
        mark("speech-end");
        void playing.then(() => {
          const wait = player && playEnd ? Math.max(0, (playEnd - player.currentTime) * 1000) : 0;
          setTimeout(() => speechDone?.(false), wait);
        });
      }
    };
    // The server closes after Sarvam's 60 s no-audio timeout; reconnect lazily instead of falling back.
    ws.onclose = () => { if (socket === ws) { socket = undefined; turns.forEach(({ reject }) => reject(new Error("network"))); turns.clear(); speechDone?.(false); listener?.onFinal(""); } };
    socket = ws;
    mark("socket-open");
    return ws;
  })().catch((error) => { fail(); throw error; }).finally(() => { opening = undefined; });
  return opening;
}

// Streaming STT emits lone exclamations ("अरे", "हैं") from breaths and room noise; they are never a turn.
const NOISE = /^(?:\s|[.,!?।]|arre|are|arey|oh|o|hai|hain|hmm|hm|um|uh|अरे|ओह|ओ|है|हैं|हम्म|ह्म्म|अं)*$/i;

export async function listenOnce(opts: ListenOptions = {}): Promise<string> {
  if (broken) return classic.listenOnce(opts);
  opts.onState?.("opening");
  try { await open(); } catch { return classic.listenOnce(opts); }
  if (opts.signal?.aborted) throw new Error("no-speech");
  barged = false;
  gate = "listen";
  opts.onState?.("listening");
  mark("listen-start");
  return new Promise<string>((resolve, reject) => {
    const parts = [...heard.splice(0)];
    let latest = "";
    let merge: ReturnType<typeof setTimeout> | undefined;
    let speaking = false;
    const startWait = setTimeout(() => { if (!parts.length && !speaking) finish(new Error("no-speech")); }, START_WAIT_MS);
    const limit = setTimeout(() => finish(), LISTEN_LIMIT_MS);
    function finish(error?: Error) {
      clearTimeout(merge);
      clearTimeout(startWait);
      clearTimeout(limit);
      opts.signal?.removeEventListener("abort", abort);
      listener = undefined;
      gate = "idle";
      const text = [...parts, latest].join(" ").trim();
      mark("transcript", text.length);
      if (error || !text) reject(error ?? new Error(socket ? "no-speech" : "network"));
      else resolve(text);
    }
    function abort() { finish(new Error("no-speech")); }
    function settle() { clearTimeout(merge); merge = setTimeout(() => finish(), MERGE_MS); }
    opts.signal?.addEventListener("abort", abort, { once: true });
    listener = {
      onPartial: (text) => { latest = text; opts.onPartial?.([...parts, text].join(" ").trim()); },
      onVad: (now) => { speaking = now; if (now) clearTimeout(merge); },
      onFinal: (text) => {
        if (!socket) return finish();
        latest = "";
        if (!NOISE.test(text)) parts.push(text.trim());
        if (!speaking) settle();
      },
    };
    stopNow = () => finish();
    if (parts.length) settle();
  });
}

let stopNow: () => void = () => {};

export function stopListening(): void {
  if (broken) return classic.stopListening();
  stopNow();
}

export async function converse(session_id: string | null, transcript: string, screen: ConversationScreen,
  household_id?: number, guided?: boolean): Promise<ConversationReply> {
  if (broken || socket?.readyState !== WebSocket.OPEN) return api.converse(session_id, transcript, screen, household_id, guided);
  const id = ++turnId;
  beginSpeech(); // the server streams speech right after the reply, before React calls speak()
  mark("turn-sent");
  socket.send(JSON.stringify({ type: "turn", turn: id, request: { session_id, transcript, screen, household_id, guided: !!guided } }));
  return new Promise((resolve, reject) => turns.set(id, { resolve, reject }));
}

export async function speak(text: string, localAudio?: HTMLAudioElement): Promise<void> {
  if (broken || localAudio || socket?.readyState !== WebSocket.OPEN) {
    gate = "idle";
    speech = undefined;
    return classic.speak(text, localAudio);
  }
  if (!speech) {
    // Speech not already streaming from a turn (e.g. a retry): ask for it explicitly.
    beginSpeech();
    socket.send(JSON.stringify({ type: "speak", text, turn: ++turnId }));
  }
  const interrupted = await speech!;
  speech = undefined;
  if (!interrupted && gate === "speak") gate = "idle";
}

export function cancelSpeech(): void {
  classic.cancelSpeech();
  if (gate === "speak") {
    stopPlayback();
    socket?.send(JSON.stringify({ type: "interrupt" }));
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
