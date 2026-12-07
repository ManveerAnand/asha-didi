import { numberWordsHi } from "../nlu/numbers.ts";

export type VoiceMode = "sarvam" | "browser" | "none";

type RecognitionResult = { 0: { transcript: string }; isFinal: boolean };
type Recognition = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  start(): void;
  stop(): void;
  abort(): void;
  onresult: ((event: { results: ArrayLike<RecognitionResult> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onspeechstart: (() => void) | null;
  onspeechend: (() => void) | null;
  onstart: (() => void) | null;
  onend: (() => void) | null;
};
type BrowserSpeech = typeof globalThis & {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition;
  webkitAudioContext?: typeof AudioContext;
};
type ListenOptions = {
  onPartial?: (text: string) => void;
  onState?: (state: "opening" | "listening") => void;
  signal?: AbortSignal;
  onRecording?: () => void;
};
type Capture = { signal: AbortSignal; setStop: (stop: () => void) => void; onReady: () => void };
type VoiceEvent = {
  event: "listen-start" | "speech-detected" | "stop-reason" | "stt-status" | "transcript-length";
  at: number;
  value?: string | number;
};
type Microphone = { stream: MediaStream; context?: AudioContext; analyser?: AnalyserNode };

declare global {
  interface Window { __ashaVoiceLog: VoiceEvent[] }
}

const browser = globalThis as BrowserSpeech;
const SILENCE_MS = 2200;
const START_WAIT_MS = 7000;
const LISTEN_LIMIT_MS = 20_000;
const MIN_SPEECH_MS = 150;
const VAD_POLL_MS = 25;
const MIC_IDLE_MS = 60_000;
const TTS_START_WAIT_MS = 2500;
let listening: { abort: () => void; stop: () => void } | undefined;
let speaking: AbortController | undefined;
let healthRequest: Promise<boolean> | undefined;
let healthCache: { ready: boolean; expires: number } | undefined;
let microphone: Microphone | undefined;
let openingMic: Promise<Microphone> | undefined;
let micIdle: ReturnType<typeof setTimeout>;
let micGeneration = 0;
let browserRecognition: Recognition | undefined;
const audioCache = new Map<string, Blob>();
const voiceLog: VoiceEvent[] = [];

if (typeof window !== "undefined") {
  window.__ashaVoiceLog = voiceLog;
  window.addEventListener("pagehide", suspendMicrophone);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) suspendMicrophone();
  });
}

function logVoice(event: VoiceEvent["event"], value?: VoiceEvent["value"]) {
  if (voiceLog.length === 20) voiceLog.shift();
  voiceLog.push({ event, at: performance.now(), ...(value === undefined ? {} : { value }) });
}

function closeMicrophone() {
  micGeneration++;
  clearTimeout(micIdle);
  microphone?.stream.getTracks().forEach((track) => track.stop());
  void microphone?.context?.close().catch(() => {});
  microphone = undefined;
}

function suspendMicrophone() {
  listening?.abort();
  closeMicrophone();
}

function idleMicrophone() {
  clearTimeout(micIdle);
  if (microphone) micIdle = setTimeout(closeMicrophone, MIC_IDLE_MS);
}

function openMicrophone(): Promise<Microphone> {
  if (microphone?.stream.getAudioTracks().some((track) => track.readyState === "live")) {
    return Promise.resolve(microphone);
  }
  if (openingMic) return openingMic;
  closeMicrophone();
  const generation = micGeneration;
  const AudioContextClass = browser.AudioContext ?? browser.webkitAudioContext;
  let context: AudioContext | undefined;
  try {
    context = AudioContextClass && new AudioContextClass();
    void context?.resume().catch(() => {});
  } catch { /* detector availability is checked when recording starts */ }
  openingMic = navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true } })
    .then((stream) => {
      if (generation !== micGeneration) {
        stream.getTracks().forEach((track) => track.stop());
        throw new Error("no-speech");
      }
      stream.getAudioTracks().forEach((track) => { track.enabled = false; });
      let analyser: AnalyserNode | undefined;
      if (context) {
        try {
          analyser = context.createAnalyser();
          context.createMediaStreamSource(stream).connect(analyser);
        } catch { analyser = undefined; }
      }
      microphone = { stream, context, analyser };
      idleMicrophone();
      return microphone;
    })
    .catch((error: unknown) => {
      void context?.close().catch(() => {});
      throw error;
    })
    .finally(() => { openingMic = undefined; });
  return openingMic;
}

function recognitionClass() {
  return browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
}

function sarvamAvailable() {
  if (healthCache && performance.now() < healthCache.expires) return Promise.resolve(healthCache.ready);
  if (!healthRequest) {
    healthRequest = fetch("/api/health", { signal: AbortSignal.timeout(1800), cache: "no-store" })
      .then(async (response) => {
        if (!response.ok) return false;
        const ready = (await response.json()).keys?.sarvam === true;
        healthCache = { ready, expires: performance.now() + MIC_IDLE_MS };
        return ready;
      })
      .catch(() => false)
      .finally(() => { healthRequest = undefined; });
  }
  return healthRequest;
}

export async function voiceStatus(): Promise<{ stt: VoiceMode; tts: VoiceMode }> {
  const ready = await sarvamAvailable();
  const canRecord = typeof MediaRecorder !== "undefined" && typeof navigator !== "undefined"
    && typeof navigator.mediaDevices?.getUserMedia === "function";
  return {
    stt: ready && canRecord ? "sarvam" : recognitionClass() ? "browser" : "none",
    tts: ready ? "sarvam" : "none",
  };
}

function recognitionError(code: string) {
  if (["not-allowed", "service-not-allowed", "NotAllowedError", "SecurityError"].includes(code)) {
    return new Error("not-allowed");
  }
  if (code === "network" || code === "NetworkError") return new Error("network");
  if (["NotFoundError", "NotSupportedError", "audio-capture", "language-not-supported"].includes(code)) {
    return new Error("unsupported");
  }
  return new Error("no-speech");
}

function browserListen({ signal, setStop, onReady }: Capture, onPartial?: ListenOptions["onPartial"]): Promise<string> {
  return new Promise((resolve, reject) => {
    const SpeechRecognition = recognitionClass();
    if (!SpeechRecognition) return reject(new Error("unsupported"));
    const recognition = browserRecognition ??= new SpeechRecognition();
    recognition.lang = "hi-IN";
    recognition.interimResults = true;
    recognition.continuous = false;
    const segments: string[] = [];
    let started: number | undefined;
    let latest = "";
    let final = "";
    let running = false;
    let speakingNow = false;
    let heard = false;
    let lastSound = 0;
    let reason: string | undefined;
    let restart: ReturnType<typeof setTimeout>;
    let stopTimeout: ReturnType<typeof setTimeout>;

    function finish(error?: Error) {
      clearInterval(monitor);
      clearTimeout(restart);
      clearTimeout(stopTimeout);
      signal.removeEventListener("abort", abort);
      recognition.onresult = recognition.onerror = recognition.onstart = recognition.onend = null;
      recognition.onspeechstart = recognition.onspeechend = null;
      if (running) {
        browserRecognition = undefined;
        try { recognition.abort(); } catch { /* already stopped */ }
      }
      const transcript = [...segments, final || latest].join(" ").trim();
      if (error) reject(error);
      else if (transcript) resolve(transcript);
      else reject(new Error("no-speech"));
    }

    function abort() {
      if (!reason) logVoice("stop-reason", "aborted");
      finish(new Error("no-speech"));
    }

    function stop(why: string) {
      if (reason) return;
      reason = why;
      logVoice("stop-reason", why);
      clearTimeout(restart);
      if (!running) return finish();
      try {
        recognition.stop();
        stopTimeout = setTimeout(finish, 900);
      } catch { finish(); }
    }

    function speechActivity() {
      if (!heard) logVoice("speech-detected");
      heard = true;
      lastSound = performance.now();
    }

    function start() {
      if (signal.aborted) return;
      try {
        recognition.start();
        running = true;
      } catch (error) {
        logVoice("stop-reason", "error");
        finish(recognitionError(error instanceof Error ? error.name : ""));
      }
    }

    recognition.onresult = ({ results }) => {
      const entries = Array.from(results);
      latest = entries.map((result) => result[0].transcript).join(" ");
      final = entries.filter((result) => result.isFinal).map((result) => result[0].transcript).join(" ");
      if (latest.trim()) speechActivity();
      onPartial?.([...segments, latest].join(" ").trim());
    };
    recognition.onspeechstart = () => {
      speakingNow = true;
      speechActivity();
    };
    recognition.onspeechend = () => {
      speakingNow = false;
      if (heard) lastSound = performance.now();
    };
    recognition.onstart = () => {
      if (started !== undefined || reason) return;
      started = performance.now();
      logVoice("listen-start", "browser");
      onReady();
    };
    recognition.onerror = ({ error }) => {
      if (error === "no-speech") return;
      if (!reason) logVoice("stop-reason", "error");
      finish(recognitionError(error));
    };
    recognition.onend = () => {
      running = false;
      if (speakingNow && heard) lastSound = performance.now();
      speakingNow = false;
      if (reason) return finish();
      const part = (final || latest).trim();
      if (part) segments.push(part);
      final = latest = "";
      restart = setTimeout(start, 75);
    };
    const monitor = setInterval(() => {
      if (started === undefined) return;
      const now = performance.now();
      if (now - started >= LISTEN_LIMIT_MS) stop("limit");
      else if (!heard && now - started >= START_WAIT_MS) stop("initial-timeout");
      else if (heard && !speakingNow && now - lastSound >= SILENCE_MS) stop("silence");
    }, 50);
    signal.addEventListener("abort", abort, { once: true });
    setStop(() => stop("manual"));
    start();
  });
}

function recordAudio({ signal, setStop, onReady }: Capture): Promise<Blob> {
  return new Promise((resolve, reject) => {
    let tracks: MediaStreamTrack[] = [];
    let recorder: MediaRecorder | undefined;
    let silence: ReturnType<typeof setInterval>;
    let speechStartTimeout: ReturnType<typeof setTimeout>;
    let timeout: ReturnType<typeof setTimeout>;
    let finished = false;
    let reason: string | undefined;
    let speechMs = 0;
    const chunks: Blob[] = [];

    function finish(error?: Error) {
      if (finished) return;
      finished = true;
      clearInterval(silence);
      clearTimeout(speechStartTimeout);
      clearTimeout(timeout);
      signal.removeEventListener("abort", abort);
      if (recorder) {
        recorder.ondataavailable = recorder.onerror = recorder.onstart = recorder.onstop = null;
        if (recorder.state !== "inactive") {
          try { recorder.stop(); } catch { /* already stopped */ }
        }
      }
      tracks.forEach((track) => { track.enabled = false; });
      idleMicrophone();
      if (!error && (speechMs < MIN_SPEECH_MS || !chunks.length)) {
        reason = "no-speech-detected";
        error = new Error("no-speech");
      }
      logVoice("stop-reason", reason ?? "track-ended");
      if (error) reject(error);
      else resolve(new Blob(chunks, { type: recorder?.mimeType || chunks[0].type }));
    }

    function stop(why: string, error?: Error) {
      if (finished || reason) return;
      reason = why;
      clearInterval(silence);
      clearTimeout(speechStartTimeout);
      clearTimeout(timeout);
      if (error || !recorder || recorder.state === "inactive") finish(error);
      else {
        try { recorder.stop(); } catch { finish(new Error("no-speech")); }
      }
    }

    function abort() {
      reason ??= "aborted";
      finish(new Error("no-speech"));
    }

    signal.addEventListener("abort", abort, { once: true });
    setStop(() => stop("manual"));
    void openMicrophone()
      .then(({ stream, context, analyser }) => {
        if (finished) return;
        clearTimeout(micIdle);
        tracks = stream.getAudioTracks();
        tracks.forEach((track) => { track.enabled = true; });
        recorder = new MediaRecorder(stream);
        recorder.ondataavailable = ({ data }) => { if (data.size) chunks.push(data); };
        recorder.onerror = () => stop("error", new Error("no-speech"));
        recorder.onstop = () => finish();
        recorder.onstart = () => {
          if (finished || reason) return;
          const started = performance.now();
          logVoice("listen-start", "sarvam");
          onReady();
          timeout = setTimeout(() => stop("limit"), LISTEN_LIMIT_MS);
          if (!analyser || !context) return stop("no-speech-detected", new Error("no-speech"));
          if (context.state !== "running") void context.resume().catch(() => {});
          const samples = new Float32Array(analyser.fftSize);
          const frameMs = Math.min(VAD_POLL_MS, analyser.fftSize / context.sampleRate * 1000);
          const baseline: { rms: number; at: number; duration: number }[] = [];
          let lastAudioTime = context.currentTime * 1000;
          let lastSound: number | undefined;
          let threshold: number | undefined;
          speechStartTimeout = setTimeout(() => stop("no-speech-detected", new Error("no-speech")), START_WAIT_MS);
          function hear(at: number, duration: number) {
            if (lastSound === undefined) {
              clearTimeout(speechStartTimeout);
              logVoice("speech-detected");
            }
            lastSound = at;
            speechMs += duration;
          }
          silence = setInterval(() => {
            if (context.state !== "running") return;
            analyser.getFloatTimeDomainData(samples);
            const rms = Math.sqrt(samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length);
            const now = performance.now();
            const audioTime = context.currentTime * 1000;
            // Credit only the sampled audio window. Pauses and delayed timers must not count as speech.
            const duration = Math.min(frameMs, audioTime - lastAudioTime);
            lastAudioTime = audioTime;
            if (threshold === undefined) {
              baseline.push({ rms, at: now, duration });
              if (now - started < 300) return;
              const levels = baseline.map((frame) => frame.rms).sort((a, b) => a - b);
              const floor = levels[Math.floor(levels.length / 4)];
              threshold = Math.max(0.012, floor * 2.5);
              for (const frame of baseline) if (frame.rms > threshold) hear(frame.at, frame.duration);
            } else if (rms > threshold) {
              hear(now, duration);
            }
            if (lastSound !== undefined && now - lastSound >= SILENCE_MS) stop("silence");
          }, VAD_POLL_MS);
        };
        recorder.start();
      })
      .catch((error: unknown) => stop("error", recognitionError(error instanceof Error ? error.name : "")));
  });
}

async function sarvamListen(capture: Capture): Promise<string> {
  const audio = await recordAudio(capture);
  const extension = audio.type.includes("mp4") ? "mp4" : audio.type.includes("ogg") ? "ogg" : "webm";
  const form = new FormData();
  form.append("audio", audio, `visit.${extension}`);
  let status: number | undefined;
  try {
    const response = await fetch("/api/stt", {
      method: "POST",
      body: form,
      signal: AbortSignal.any([capture.signal, AbortSignal.timeout(15_000)]),
    });
    status = response.status;
    logVoice("stt-status", status);
    if (!response.ok) throw new Error("network");
    const { transcript } = await response.json();
    if (typeof transcript !== "string") throw new Error("network");
    return transcript.trim();
  } catch {
    if (status === undefined) logVoice("stt-status", capture.signal.aborted ? "aborted" : "network");
    throw new Error(capture.signal.aborted ? "no-speech" : "network");
  }
}

export async function listenOnce(opts: ListenOptions = {}): Promise<string> {
  if (speaking || listening || opts.signal?.aborted || (typeof document !== "undefined" && document.hidden)) {
    throw new Error("no-speech");
  }
  const controller = new AbortController();
  const abort = () => controller.abort();
  const session = { abort, stop: abort };
  listening = session;
  opts.signal?.addEventListener("abort", abort, { once: true });
  try {
    opts.onState?.("opening");
    const stt = microphone ? "sarvam" : (await voiceStatus()).stt;
    if (controller.signal.aborted) throw new Error("no-speech");
    if (stt === "none") throw new Error("unsupported");
    const capture = {
      signal: controller.signal,
      setStop: (stop: () => void) => { session.stop = stop; },
      onReady: () => opts.onState?.("listening"),
    };
    const transcript = stt === "sarvam" ? await sarvamListen(capture) : await browserListen(capture, opts.onPartial)
      .then((text) => { logVoice("stt-status", "ok"); return text; })
      .catch((error: Error) => { logVoice("stt-status", error.message); throw error; });
    if (!transcript || controller.signal.aborted) throw new Error("no-speech");
    logVoice("transcript-length", transcript.length);
    return transcript;
  } finally {
    opts.signal?.removeEventListener("abort", abort);
    listening = undefined;
  }
}

// Offline turns: the browser's own recogniser while it works without network, else a recording to send later.
let offlineRecognition = true;

export async function listenOffline(opts: ListenOptions = {}): Promise<{ transcript: string; audio?: Blob }> {
  if (speaking || listening || opts.signal?.aborted || (typeof document !== "undefined" && document.hidden)) {
    throw new Error("no-speech");
  }
  const controller = new AbortController();
  const abort = () => controller.abort();
  const session = { abort, stop: abort };
  listening = session;
  opts.signal?.addEventListener("abort", abort, { once: true });
  const capture = {
    signal: controller.signal,
    setStop: (stop: () => void) => { session.stop = stop; },
    onReady: () => opts.onState?.("listening"),
  };
  try {
    opts.onState?.("opening");
    if (offlineRecognition && recognitionClass()) {
      try {
        const transcript = await browserListen(capture, opts.onPartial);
        logVoice("stt-status", "offline-browser");
        return { transcript };
      } catch (error) {
        // Detect, don't assume: most Android Chrome builds need the network for this.
        if (!(error instanceof Error) || !["network", "unsupported"].includes(error.message)) throw error;
        offlineRecognition = false;
      }
    }
    if (controller.signal.aborted) throw new Error("no-speech");
    if (typeof MediaRecorder === "undefined" || typeof navigator.mediaDevices?.getUserMedia !== "function") {
      throw new Error("unsupported");
    }
    opts.onRecording?.();
    return { transcript: "", audio: await recordAudio(capture) };
  } finally {
    opts.signal?.removeEventListener("abort", abort);
    listening = undefined;
  }
}

export const offlineRecognitionWorks = () => offlineRecognition && !!recognitionClass();

export function stopListening(): void {
  listening?.stop();
}

async function playAudio(audioData: Blob | HTMLAudioElement, signal: AbortSignal): Promise<boolean> {
  if (signal.aborted) return false;
  const url = audioData instanceof Blob ? URL.createObjectURL(audioData) : undefined;
  try {
    const player = audioData instanceof Blob ? new Audio(url) : audioData;
    if (player.error) return false;
    if (player.currentTime > 0) player.currentTime = 0;
    return await new Promise<boolean>((resolve) => {
      let finished = false;
      let started = false;
      let fallback = setTimeout(() => finish(false), TTS_START_WAIT_MS);
      function finish(played: boolean) {
        if (finished) return;
        finished = true;
        clearTimeout(fallback);
        signal.removeEventListener("abort", abort);
        player.onended = player.onerror = null;
        player.onplaying = player.ondurationchange = null;
        player.pause();
        resolve(played);
      }
      function abort() {
        finish(false);
      }
      function armFallback() {
        if (!started || finished) return;
        if (!Number.isFinite(player.duration) || player.duration <= 0) {
          finish(false);
          return;
        }
        clearTimeout(fallback);
        fallback = setTimeout(() => finish(true), Math.max(0, (player.duration - player.currentTime) * 1000) + 300);
      }
      function playing() {
        started = true;
        armFallback();
      }
      player.onended = () => finish(started);
      player.onerror = () => finish(false);
      player.onplaying = playing;
      player.ondurationchange = armFallback;
      signal.addEventListener("abort", abort, { once: true });
      try { void player.play().catch(() => finish(false)); } catch { finish(false); }
    });
  } catch {
    return false;
  } finally {
    if (url) URL.revokeObjectURL(url);
  }
}

function speechText(text: string): string {
  return text.replace(/₹\s*(\p{Nd}[\p{Nd},]*(?:\.\p{Nd}+)?)/gu, "$1 रुपये")
    .replace(/\s*₹/g, " रुपये")
    .replace(/\b(PHC|ANM|BP)\b/gi, (abbr) => ({
      PHC: "पी एच सी", ANM: "ए एन एम", BP: "बी पी",
    })[abbr.toUpperCase()] ?? abbr);
}

export async function speak(speech: string, localAudio?: HTMLAudioElement): Promise<void> {
  if (!speech.trim()) return;
  cancelSpeech();
  listening?.abort();
  clearTimeout(micIdle);
  const controller = new AbortController();
  const { signal } = controller;
  speaking = controller;
  const text = speechText(speech);
  const lineCap = Math.max(6000, 90 * text.length);
  async function clipFallback() {
    const hardCap = setTimeout(() => controller.abort(), lineCap);
    // Bulbul clips only (never speechSynthesis/OS robotic voice); words without a clip stay on screen.
    try { await playClips(text, signal); }
    finally { clearTimeout(hardCap); }
  }
  try {
    if (localAudio) {
      if (!await playAudio(localAudio, signal)) await clipFallback();
      return;
    }
    const cached = audioCache.get(text);
    let audio = cached;
    if (!audio && await sarvamAvailable() && !signal.aborted) {
      try {
        const response = await fetch("/api/tts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, lang: "hi-IN" }),
          signal: AbortSignal.any([signal, AbortSignal.timeout(Math.min(15_000, lineCap))]),
        });
        if (response.ok) audio = await response.blob();
      } catch { /* fall back to baked Bulbul clips */ }
    }
    if (audio?.size && !signal.aborted) {
      if (await playAudio(audio, signal)) {
        if (!cached) {
          if (audioCache.size >= 32) audioCache.delete(audioCache.keys().next().value!);
          audioCache.set(text, audio);
        }
        return;
      }
      if (cached && !signal.aborted) audioCache.delete(text);
    }
    await clipFallback();
  } catch { /* speech is optional */ }
  finally {
    if (speaking === controller) {
      speaking = undefined;
      idleMicrophone();
    }
  }
}

// Offline speech is Bulbul only: baked clips (web/public/audio/offline, precached; see bake_speech.py --offline)
// plus each household's name fetched from /api/tts while online. Never the phone's own synthetic voice.
let clipIndex: Promise<Record<string, string>> | undefined;
const NAME_CACHE = "asha-names";
const nameUrl = (key: string) => `/name-audio/${encodeURIComponent(key)}`;

function offlineClips() {
  clipIndex ??= fetch("/audio/offline/manifest.json").then((response) => response.ok ? response.json() : { clips: {} })
    .then((manifest: { clips?: Record<string, string> }) => manifest.clips ?? {})
    .catch(() => { clipIndex = undefined; return {}; });
  return clipIndex;
}

// Must match offline_key() in backend/scripts/bake_speech.py.
export const clipKey = (text: string) => text.normalize("NFC").replace(/[।?!.,:]/gu, " ").replace(/\s+/g, " ").trim();

const HINDI_DIGITS = "शून्य एक दो तीन चार पाँच छह सात आठ नौ".split(" ");
function spokenNumbers(text: string) {
  return text.replace(/\d+(?:\.\d+)?/g, (number) => {
    const [whole, fraction] = number.split(".");
    return numberWordsHi(Number(whole)) + (fraction ? ` दशमलव ${Array.from(fraction, (digit) => HINDI_DIGITS[Number(digit)]).join(" ")}` : "");
  });
}

/** While online: keep a Bulbul clip of every household name so offline readbacks can say it. */
export async function cacheNameClips(names: string[]): Promise<void> {
  if (typeof caches === "undefined" || !navigator.onLine) return;
  try {
    const cache = await caches.open(NAME_CACHE);
    for (const name of new Set(names.map(clipKey).filter(Boolean))) {
      if (await cache.match(nameUrl(name))) continue;
      const response = await fetch("/api/tts", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: name, lang: "hi-IN" }), signal: AbortSignal.timeout(15_000),
      });
      if (!response.ok) return; // No key or Sarvam down: try again on the next refresh.
      await cache.put(nameUrl(name), new Response(await response.blob(), { headers: { "Content-Type": response.headers.get("Content-Type") ?? "audio/mpeg" } }));
    }
  } catch { /* offline readbacks then skip the name; it stays on screen */ }
}

let audioContext: AudioContext | undefined;
const decoded = new Map<string, Promise<AudioBuffer | null>>();

// Bulbul clips carry ~100-300 ms of silence at each end; cut it and fade edges so stitched words run cleanly.
function trimmed(context: AudioContext, buffer: AudioBuffer): AudioBuffer {
  const data = buffer.getChannelData(0);
  const threshold = 0.01, pad = Math.round(buffer.sampleRate * 0.02);
  let start = 0, end = data.length - 1;
  while (start < end && Math.abs(data[start]) < threshold) start++;
  while (end > start && Math.abs(data[end]) < threshold) end--;
  start = Math.max(0, start - pad);
  end = Math.min(data.length, end + pad);
  if (end - start < pad * 2) return buffer;
  const length = end - start;
  const fade = Math.min(Math.round(buffer.sampleRate * 0.005), Math.floor(length / 4));
  const out = context.createBuffer(buffer.numberOfChannels, length, buffer.sampleRate);
  for (let channel = 0; channel < buffer.numberOfChannels; channel++) {
    const slice = buffer.getChannelData(channel).slice(start, end);
    for (let i = 0; i < fade; i++) {
      const gain = i / fade;
      slice[i] *= gain;
      slice[length - 1 - i] *= gain;
    }
    out.copyToChannel(slice, channel);
  }
  return out;
}

function clipBuffer(context: AudioContext, url: string) {
  let buffer = decoded.get(url);
  if (!buffer) {
    buffer = (url.startsWith("/name-audio/") ? caches.open(NAME_CACHE).then((cache) => cache.match(url)) : fetch(url))
      .then((response) => response?.ok ? response.arrayBuffer() : null)
      .then((bytes) => bytes && context.decodeAudioData(bytes))
      .then((audio) => audio && trimmed(context, audio))
      .catch(() => null);
    buffer.then((audio) => { if (!audio) decoded.delete(url); });
    decoded.set(url, buffer);
  }
  return buffer;
}

/** Clip URLs for `speech`, with a pause marker (null) after each phrase; words with no clip are skipped. */
async function clipPlan(speech: string): Promise<(string | null)[]> {
  const clips = await offlineClips();
  const names = typeof caches === "undefined" ? [] : await caches.open(NAME_CACHE).then((cache) => cache.keys()).catch(() => []);
  const urls: Record<string, string> = {};
  for (const [key, file] of Object.entries(clips)) urls[key] = `/audio/offline/${file}`;
  for (const request of names) {
    const path = new URL(request.url).pathname;
    urls[decodeURIComponent(path.slice("/name-audio/".length))] = path;
  }
  const plan: (string | null)[] = [];
  for (const segment of speech.split(/[,।?!:]/u)) {
    const tokens = clipKey(spokenNumbers(segment)).split(" ").filter(Boolean);
    for (let i = 0; i < tokens.length;) {
      let end = Math.min(tokens.length, i + 14);
      while (end > i && !urls[tokens.slice(i, end).join(" ")]) end--;
      if (end === i) { i++; continue; }
      plan.push(urls[tokens.slice(i, end).join(" ")]);
      i = end;
    }
    if (plan.length && plan.at(-1) !== null) plan.push(null);
  }
  return plan;
}

const WORD_GAP = 0.04, PHRASE_GAP = 0.22;

/** Plays the stitched clips back to back; false when nothing could be played. */
async function playClips(speech: string, signal: AbortSignal): Promise<boolean> {
  const plan = await clipPlan(speech);
  if (!plan.length || signal.aborted || typeof AudioContext === "undefined") return false;
  audioContext ??= new AudioContext();
  const context = audioContext;
  await context.resume().catch(() => {});
  const buffers = await Promise.all(plan.map((url) => url ? clipBuffer(context, url) : null));
  if (signal.aborted || !buffers.some(Boolean)) return false;
  const sources: AudioBufferSourceNode[] = [];
  let at = context.currentTime + 0.05;
  for (const [index, buffer] of buffers.entries()) {
    if (!buffer) {
      if (plan[index] === null) at += PHRASE_GAP - WORD_GAP;
      continue;
    }
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(context.destination);
    source.start(at);
    sources.push(source);
    at += buffer.duration + WORD_GAP;
  }
  await new Promise<void>((resolve) => {
    const timer = setTimeout(done, Math.max(0, (at - context.currentTime) * 1000));
    function done() {
      clearTimeout(timer);
      signal.removeEventListener("abort", stop);
      resolve();
    }
    function stop() {
      for (const source of sources) try { source.stop(); } catch { /* not started */ }
      done();
    }
    signal.addEventListener("abort", stop, { once: true });
  });
  return true;
}

/** Speak without network: Bulbul clips only; anything without a clip stays as text on screen. */
export async function speakOffline(speech: string): Promise<void> {
  if (!speech.trim()) return;
  cancelSpeech();
  listening?.abort();
  clearTimeout(micIdle);
  const controller = new AbortController();
  speaking = controller;
  try { await playClips(speech, controller.signal); }
  catch { /* speech is optional */ }
  finally {
    if (speaking === controller) {
      speaking = undefined;
      idleMicrophone();
    }
  }
}

export function cancelSpeech(): void {
  if (speaking) {
    speaking.abort();
    speaking = undefined;
    idleMicrophone();
  }
}
