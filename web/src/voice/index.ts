import { apiUrl, isNativeApp } from "../api-base.ts";
import { isGeminiMode, isLocalOnlyMode, isOnlineForcedMode } from "../engine.ts";
import { numberWordsHi } from "../nlu/numbers.ts";
import { diag, isDebugEnabled, updateDiagState } from "./debug.ts";
import { checkNativeSpeech, nativeListen, whenUnmuted } from "./native-speech.ts";
import { AdaptiveVad, isGarbledTranscript, MIC_AUDIO_CONSTRAINTS, MIN_BURST_MS } from "./vad.ts";

export { AdaptiveVad, isGarbledTranscript, MIC_AUDIO_CONSTRAINTS } from "./vad.ts";

export type VoiceMode = "sarvam" | "browser" | "native" | "none";
export type SarvamStatus = "ok" | "no_credits" | "missing";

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
export type ListenOptions = {
  onPartial?: (text: string) => void;
  onState?: (state: "opening" | "listening") => void;
  onLevel?: (rms: number) => void;
  signal?: AbortSignal;
  onRecording?: () => void;
  hold?: boolean;
};
type Capture = {
  signal: AbortSignal;
  setStop: (stop: () => void) => void;
  onReady: () => void;
  hold?: boolean;
  onLevel?: (rms: number) => void;
};
type VoiceEvent = {
  event: "listen-start" | "speech-detected" | "stop-reason" | "stt-status" | "transcript-length";
  at: number;
  value?: string | number;
};
type Microphone = { stream: MediaStream; context?: AudioContext; analyser?: AnalyserNode };
type BundledIndex = { model: string; speaker: string; keys: Set<string> };

declare global {
  interface Window {
    __ashaVoiceLog: VoiceEvent[];
    __ashaVoiceApi?: {
      startHold: typeof startHold;
      startHoldOffline: typeof startHoldOffline;
      endHold: typeof endHold;
      cancelHold: typeof cancelHold;
      isHolding: typeof isHolding;
      listenOnce: typeof listenOnce;
      stopListening: typeof stopListening;
      isGarbledTranscript: typeof isGarbledTranscript;
      MIC_AUDIO_CONSTRAINTS: typeof MIC_AUDIO_CONSTRAINTS;
    };
  }
}

const browser = globalThis as BrowserSpeech;
const SILENCE_MS = 2200;
const START_WAIT_MS = 8500; // >= 8 s to start speaking; manual stop on tap always works
const LISTEN_LIMIT_MS = 25_000;
const VAD_POLL_MS = 25;
const MIC_IDLE_MS = 60_000;
const TTS_START_WAIT_MS = 2500;

let listening: { abort: () => void; stop: () => void } | undefined;
let holdActive = false;
let speaking: AbortController | undefined;
let healthRequest: Promise<SarvamStatus> | undefined;
// Cached for the session once degraded ("no_credits" or "missing"), so we never send doomed TTS/STT calls.
let sessionSarvamStatus: SarvamStatus | undefined;
let serverHasOtherVoice = false; // the server can still speak a new line when Sarvam cannot
let bundledRequest: Promise<BundledIndex | null> | undefined;
let bundledIndex: BundledIndex | null | undefined;
let microphone: Microphone | undefined;
let openingMic: Promise<Microphone> | undefined;
let micIdle: ReturnType<typeof setTimeout>;
let micGeneration = 0;
let browserRecognition: Recognition | undefined;
let lastAudioRecording: Blob | undefined;
const audioCache = new Map<string, Blob>();
const voiceOf = new WeakMap<Blob, string>();
// Gemini mode has its own entries; other modes keep a clip only when the server says its voice may be replayed there.
const memoryKey = (text: string) => (isGeminiMode() ? `gemini\n${text}` : text);
const mayKeep = (response: Response) => response.headers.get("X-TTS-Keep") !== "no";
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

function phoneSttNotice(): string {
  try {
    const lang = localStorage.getItem("asha-didi:lang");
    if (lang === "en") return "Voice recognition is using your phone right now";
    if (lang === "hinglish") return "Awaaz pehchan abhi phone se ho rahi hai";
  } catch { /* ignore */ }
  return "आवाज़ पहचान अभी फ़ोन से हो रही है";
}

/** Names the provider of every clip played, in the debug overlay and in logcat: they can sound alike. */
export function logPlayed(voice: string): void {
  updateDiagState({ voice });
  diag("voice:play", { voice });
  console.info(`[voice] ${voice}`);
}

const providerOf = (response: Response) =>
  `${response.headers.get("X-TTS-Voice") ?? "unknown"} (${response.headers.get("X-TTS-Cache") ?? "?"})`;

export function lastRecordedAudio(): Blob | undefined {
  return lastAudioRecording;
}

export function getSarvamStatus(): SarvamStatus {
  return sessionSarvamStatus ?? "missing";
}

export function markSarvamUnavailable(reason: string): void {
  if (sessionSarvamStatus !== "no_credits") {
    sessionSarvamStatus = "no_credits";
    updateDiagState({ sarvam: "no_credits" });
    diag("sarvam:degraded", { reason });
  }
}

export function resetVoiceSessionForTest(): void {
  sessionSarvamStatus = undefined;
  healthRequest = undefined;
  bundledIndex = undefined;
  bundledRequest = undefined;
  offlineRecognition = true;
  nativeOfflineRecognition = true;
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
  openingMic = navigator.mediaDevices.getUserMedia({
    audio: MIC_AUDIO_CONSTRAINTS,
  })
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
          analyser.fftSize = 1024;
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

export function resetVoiceServerCache(): void {
  sessionSarvamStatus = undefined;
  bundledIndex = undefined;
  healthRequest = undefined;
  bundledRequest = undefined;
}

export async function sarvamHealth(): Promise<SarvamStatus> {
  if (isLocalOnlyMode()) return "missing";
  // Gemini mode asks the server for every voice call; the server routes it to Gemini and never to Sarvam.
  if (isGeminiMode()) return typeof navigator === "undefined" || navigator.onLine ? "ok" : "missing";
  if (sessionSarvamStatus !== undefined) return sessionSarvamStatus;
  if (typeof navigator !== "undefined" && !navigator.onLine) return "missing";
  if (!healthRequest) {
    healthRequest = fetch(apiUrl("/api/health"), { signal: AbortSignal.timeout(2500), cache: "no-store" })
      .then(async (response) => {
        if (!response.ok) return "missing" as SarvamStatus;
        const data = await response.json();
        const status: SarvamStatus = data.sarvam === "ok" || data.sarvam === "no_credits" || data.sarvam === "missing"
          ? data.sarvam
          : data.keys?.sarvam === true ? "ok" : "missing";
        sessionSarvamStatus = status;
        serverHasOtherVoice = data.providers?.indicf5 === true
          || (data.providers?.gemini === true && Boolean(data.tts_providers?.includes("gemini_live")));
        updateDiagState({ sarvam: status });
        diag("health:sarvam", { status });
        if (status !== "ok") void loadBundledIndex();
        return status;
      })
      .catch(() => "missing" as SarvamStatus)
      .finally(() => { healthRequest = undefined; });
  }
  return healthRequest;
}

async function sarvamAvailable(): Promise<boolean> {
  return (await sarvamHealth()) === "ok";
}

async function loadBundledIndex(): Promise<BundledIndex | null> {
  if (isLocalOnlyMode()) return null;
  if (bundledIndex !== undefined) return bundledIndex;
  if (typeof navigator !== "undefined" && !navigator.onLine) return null;
  if (!bundledRequest) {
    bundledRequest = fetch(apiUrl("/api/tts/bundled"), { signal: AbortSignal.timeout(2500) })
      .then(async (response) => {
        if (!response.ok) return null;
        const data = await response.json() as { model?: string; speaker?: string; keys?: string[] };
        if (!data.model || !data.speaker || !Array.isArray(data.keys)) return null;
        bundledIndex = { model: data.model, speaker: data.speaker, keys: new Set(data.keys) };
        return bundledIndex;
      })
      .catch(() => null)
      .finally(() => { bundledRequest = undefined; });
  }
  return bundledRequest;
}

async function sha256Hex(input: string): Promise<string | null> {
  if (typeof crypto === "undefined" || !crypto.subtle) return null;
  try {
    const bytes = new TextEncoder().encode(input);
    const hash = await crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(hash), (b) => b.toString(16).padStart(2, "0")).join("");
  } catch {
    return null;
  }
}

async function isBundledOnServer(normalizedText: string): Promise<boolean> {
  const index = await loadBundledIndex();
  if (!index || !index.keys.size) return false;
  const identity = `${index.model}\0${index.speaker}\0hi-IN\0${normalizedText}`;
  const key = await sha256Hex(identity);
  return key !== null && index.keys.has(key);
}

export async function voiceStatus(): Promise<{ stt: VoiceMode; tts: VoiceMode; sarvam: SarvamStatus }> {
  const sarvam = await sarvamHealth();
  const ready = sarvam === "ok";
  const canRecord = typeof MediaRecorder !== "undefined" && typeof navigator !== "undefined"
    && typeof navigator.mediaDevices?.getUserMedia === "function";
  let stt: VoiceMode;
  if (isNativeApp()) {
    const nativeInfo = await checkNativeSpeech();
    const nativeOk = Boolean(nativeInfo?.available);
    if (isOnlineForcedMode() || isGeminiMode()) {
      stt = ready && canRecord ? "sarvam" : nativeOk ? "native" : recognitionClass() ? "browser" : "none";
    } else {
      stt = nativeOk ? "native" : ready && canRecord ? "sarvam" : recognitionClass() ? "browser" : "none";
    }
  } else {
    stt = ready && canRecord ? "sarvam" : recognitionClass() ? "browser" : "none";
  }
  updateDiagState({ sarvam, stt });
  return {
    stt,
    tts: ready ? "sarvam" : "none",
    sarvam,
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

function browserListen(
  { signal, setStop, onReady, hold }: Capture,
  onPartial?: ListenOptions["onPartial"],
  options: { offline?: boolean } = {},
): Promise<string> {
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
    let noSpeechCount = 0;
    let emptyEndCount = 0;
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
      const garbled = Boolean(transcript) && isGarbledTranscript(transcript);
      if (garbled) {
        diag("stt:garbled", { source: "browser", len: transcript.length });
      }
      diag("recog:finish", {
        reason: reason ?? (error ? error.message : garbled ? "garbled" : "ok"),
        hasTranscript: Boolean(transcript) && !garbled,
        offline: Boolean(options.offline),
      });
      if (error) reject(error);
      else if (transcript && !garbled) resolve(transcript);
      else reject(new Error("no-speech"));
    }

    function abort() {
      if (!reason) logVoice("stop-reason", "aborted");
      reason ??= "aborted";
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
        const name = error instanceof Error ? error.name : "start-error";
        diag("recog:error", { code: name, phase: "start" });
        logVoice("stop-reason", "error");
        finish(recognitionError(name));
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
      diag("recog:start", { offline: Boolean(options.offline) });
      onReady();
    };
    recognition.onerror = ({ error }) => {
      diag("recog:error", { code: error, heard, offline: Boolean(options.offline) });
      if (error === "no-speech") {
        noSpeechCount += 1;
        // On Android Chrome without an offline pack, SpeechRecognition exits immediately with "no-speech".
        // Don't restart in a beep loop; fail fast so MediaRecorder takes over cleanly.
        if (!heard && (options.offline || noSpeechCount >= 2)) {
          reason = "no-speech-error";
          logVoice("stop-reason", "no-speech-error");
          finish(new Error("no-speech"));
        }
        return;
      }
      if (!reason) logVoice("stop-reason", "error");
      reason ??= `error:${error}`;
      finish(recognitionError(error));
    };
    recognition.onend = () => {
      running = false;
      if (speakingNow && heard) lastSound = performance.now();
      speakingNow = false;
      const part = (final || latest).trim();
      diag("recog:end", { reason: reason ?? "onend", hasPart: Boolean(part), heard, emptyEndCount });
      if (reason) return finish();
      if (part) {
        segments.push(part);
        emptyEndCount = 0;
      } else if (!heard) {
        emptyEndCount += 1;
        // Offline Android Chrome often fires onend with zero results instead of error "network".
        if (options.offline) {
          reason = "offline-empty-end";
          return finish(new Error("no-speech"));
        }
        if (emptyEndCount >= 2) {
          reason = "empty-end";
          return finish(new Error("no-speech"));
        }
      }
      final = latest = "";
      restart = setTimeout(start, 75);
    };
    const monitor = setInterval(() => {
      if (started === undefined) return;
      const now = performance.now();
      if (now - started >= LISTEN_LIMIT_MS) stop("limit");
      else if (!hold && !heard && now - started >= START_WAIT_MS) stop("initial-timeout");
      else if (!hold && heard && !speakingNow && now - lastSound >= SILENCE_MS) stop("silence");
    }, 50);
    signal.addEventListener("abort", abort, { once: true });
    setStop(() => stop(hold ? "hold-release" : "manual"));
    start();
  });
}

function recordAudio(
  { signal, setStop, onReady, hold, onLevel }: Capture,
  options: { allowLowSignalKeep?: boolean } = {},
): Promise<Blob> {
  return new Promise((resolve, reject) => {
    let tracks: MediaStreamTrack[] = [];
    let recorder: MediaRecorder | undefined;
    let silence: ReturnType<typeof setInterval>;
    let speechStartTimeout: ReturnType<typeof setTimeout>;
    let timeout: ReturnType<typeof setTimeout>;
    let finished = false;
    let reason: string | undefined;
    let vad: AdaptiveVad | undefined;
    let hasAnalyser = false;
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
      const mimeType = recorder?.mimeType || chunks[0]?.type || "audio/webm";
      const blob = chunks.length ? new Blob(chunks, { type: mimeType }) : new Blob([], { type: mimeType });
      const peakRms = vad?.peak ?? 0;
      const avgRms = vad?.averageRms ?? 0;
      const speechMs = vad?.totalSpeechMs ?? 0;
      const calibratedFloor = vad?.ambientFloor ?? 0;
      const calibratedThreshold = vad?.speechThreshold ?? 0;
      const burstsIgnored = vad?.burstsIgnored ?? 0;

      // Never discard what the user said when recording locally/offline or in push-to-talk hold:
      // keep any non-empty recording unless it is truly near-silent (dead mic / zero energy).
      const manualStop = reason === "manual" || reason === "hold-release";
      const hasSignal = options.allowLowSignalKeep
        ? (peakRms >= 0.0025 || speechMs >= 60 || (manualStop && (peakRms >= 0.001 || !hasAnalyser)))
        : hold
          ? (peakRms >= 0.004 || speechMs >= 120 || !hasAnalyser)
          : (speechMs >= MIN_BURST_MS || (manualStop && peakRms >= 0.004));

      if (!error && (!blob.size || !hasSignal)) {
        reason = "no-speech-detected";
        error = new Error("no-speech");
      }
      diag("rec:stop", {
        reason: reason ?? "track-ended",
        mime: mimeType,
        bytes: blob.size,
        peakRms: Number(peakRms.toFixed(4)),
        avgRms: Number(avgRms.toFixed(4)),
        floor: Number(calibratedFloor.toFixed(4)),
        threshold: Number(calibratedThreshold.toFixed(4)),
        speechMs: Math.round(speechMs),
        burstsIgnored,
        hold: Boolean(hold),
        kept: !error,
      });
      logVoice("stop-reason", reason ?? "track-ended");
      if (error) reject(error);
      else {
        lastAudioRecording = blob;
        resolve(blob);
      }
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
    setStop(() => stop(hold ? "hold-release" : "manual"));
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
          logVoice("listen-start", hold ? "sarvam-hold" : "sarvam");
          diag("rec:start", { mime: recorder?.mimeType || "default", offlineKeep: Boolean(options.allowLowSignalKeep), hold: Boolean(hold) });
          onReady();
          timeout = setTimeout(() => stop("limit"), LISTEN_LIMIT_MS);
          if (!analyser || !context) {
            if (options.allowLowSignalKeep || hold) {
              // Still record until manual/hold stop or limit even if AnalyserNode is unavailable.
              return;
            }
            return stop("no-speech-detected", new Error("no-speech"));
          }
          hasAnalyser = true;
          if (context.state !== "running") void context.resume().catch(() => {});
          const samples = new Float32Array(analyser.fftSize);
          const frameMs = Math.min(VAD_POLL_MS, analyser.fftSize / context.sampleRate * 1000);
          vad = new AdaptiveVad(started);
          let lastAudioTime = context.currentTime * 1000;
          if (!hold) {
            speechStartTimeout = setTimeout(() => {
              if (options.allowLowSignalKeep && (vad?.peak ?? 0) >= 0.0025) stop("start-timeout-keep");
              else stop("no-speech-detected", new Error("no-speech"));
            }, START_WAIT_MS);
          }
          silence = setInterval(() => {
            if (context.state !== "running" || !vad) return;
            analyser.getFloatTimeDomainData(samples);
            let sumSq = 0;
            for (let i = 0; i < samples.length; i++) sumSq += samples[i] * samples[i];
            const rms = Math.sqrt(sumSq / samples.length);
            onLevel?.(rms);
            const now = performance.now();
            const audioTime = context.currentTime * 1000;
            // Credit only the sampled audio window. Pauses and delayed timers must not count as speech.
            const duration = Math.max(0, Math.min(frameMs, audioTime - lastAudioTime));
            lastAudioTime = audioTime;
            const tick = vad.push(rms, now, duration);
            if (tick.calibratedNow) {
              diag("vad:calibrated", {
                floor: Number(tick.calibratedNow.floor.toFixed(4)),
                threshold: Number(tick.calibratedNow.threshold.toFixed(4)),
              });
            }
            if (tick.burstIgnoredMs !== undefined) {
              diag("vad:burst-ignored", { ms: tick.burstIgnoredMs });
            }
            if (tick.speechStarted) {
              clearTimeout(speechStartTimeout);
              logVoice("speech-detected");
              diag("vad:speech-start", {
                rms: Number(vad.peak.toFixed(4)),
                threshold: Number(vad.speechThreshold.toFixed(4)),
              });
            }
            if (!hold && vad.hasSpeech && vad.lastSpeechAt !== undefined && now - vad.lastSpeechAt >= SILENCE_MS) {
              stop("silence");
            }
          }, VAD_POLL_MS);
        };
        recorder.start(250);
      })
      .catch((error: unknown) => {
        const name = error instanceof Error ? error.name : "mic-error";
        diag("rec:error", { name });
        stop("error", recognitionError(name));
      });
  });
}

async function sarvamListen(capture: Capture): Promise<string> {
  if (isLocalOnlyMode()) throw new Error("local-only");
  const audio = await recordAudio(capture, { allowLowSignalKeep: false });
  const extension = audio.type.includes("mp4") ? "mp4" : audio.type.includes("ogg") ? "ogg" : "webm";
  const form = new FormData();
  form.append("audio", audio, `visit.${extension}`);
  if (isGeminiMode()) form.append("engine", "gemini");
  let status: number | undefined;
  try {
    const response = await fetch(apiUrl("/api/stt"), {
      method: "POST",
      body: form,
      signal: AbortSignal.any([capture.signal, AbortSignal.timeout(15_000)]),
    });
    status = response.status;
    logVoice("stt-status", status);
    diag("stt:http", { status });
    if (status === 401 || status === 402 || status === 403) {
      markSarvamUnavailable(`stt-${status}`);
      throw new Error("stt-recorded-fallback");
    }
    if (status === 429 || status >= 500) {
      // Never show 429 / try-later to the ASHA: keep the recorded audio locally for transcription later.
      throw new Error("stt-recorded-fallback");
    }
    if (!response.ok) throw new Error("network");
    const data = await response.json() as { transcript?: unknown; garbled?: boolean };
    if (data.garbled) {
      diag("stt:garbled", { source: "sarvam-server" });
      throw new Error("no-speech");
    }
    if (typeof data.transcript !== "string") throw new Error("network");
    const cleaned = data.transcript.trim();
    if (isGarbledTranscript(cleaned)) {
      diag("stt:garbled", { source: "sarvam", len: cleaned.length });
      throw new Error("no-speech");
    }
    return cleaned;
  } catch (error) {
    if (error instanceof Error && (
      error.message === "sarvam-no-credits"
      || error.message === "stt-recorded-fallback"
      || error.message === "no-speech"
    )) throw error;
    if (status === undefined) logVoice("stt-status", capture.signal.aborted ? "aborted" : "network");
    if (!capture.signal.aborted && lastAudioRecording?.size) throw new Error("stt-recorded-fallback");
    throw new Error(capture.signal.aborted ? "no-speech" : "network");
  }
}

function warmAudioContext() {
  if (typeof AudioContext === "undefined") return;
  try {
    audioContext ??= new AudioContext();
    if (audioContext.state === "suspended") void audioContext.resume().catch(() => {});
  } catch { /* ignore */ }
}

export async function listenOnce(opts: ListenOptions = {}): Promise<string> {
  if (isLocalOnlyMode()) throw new Error("local-only");
  if (speaking || listening || opts.signal?.aborted || (typeof document !== "undefined" && document.hidden)) {
    throw new Error("no-speech");
  }
  warmAudioContext();
  const controller = new AbortController();
  const abort = () => controller.abort();
  const session = { abort, stop: abort };
  listening = session;
  opts.signal?.addEventListener("abort", abort, { once: true });
  try {
    opts.onState?.("opening");
    const capture: Capture = {
      signal: controller.signal,
      setStop: (stop: () => void) => { session.stop = stop; },
      onReady: () => opts.onState?.("listening"),
      hold: opts.hold,
      onLevel: opts.onLevel,
    };
    let triedNative = false;
    if (isNativeApp() && !isOnlineForcedMode() && !isGeminiMode() && nativeOfflineRecognition) {
      triedNative = true;
      try {
        const transcript = await nativeListen(capture, opts.onPartial, {
          lang: "hi-IN",
          preferOffline: true,
          skipNativeRationale: true,
        });
        if (!transcript || controller.signal.aborted || isGarbledTranscript(transcript)) {
          if (transcript && isGarbledTranscript(transcript)) diag("stt:garbled", { source: "native", len: transcript.length });
          throw new Error("no-speech");
        }
        logVoice("stt-status", "native");
        logVoice("transcript-length", transcript.length);
        return transcript;
      } catch (error) {
        if (controller.signal.aborted) throw new Error("no-speech");
        const code = error instanceof Error ? error.message : "no-speech";
        if (code === "not-allowed" || code === "no-speech") throw error;
        if (code === "unsupported") nativeOfflineRecognition = false;
        diag("native:online-fallback", { reason: code });
        // Fall through to Sarvam / MediaRecorder when offline Hindi pack is missing or plugin unavailable.
      }
    }
    const status = await voiceStatus();
    if (controller.signal.aborted) throw new Error("no-speech");
    const canRecordNow = typeof MediaRecorder !== "undefined" && typeof navigator !== "undefined"
      && typeof navigator.mediaDevices?.getUserMedia === "function";
    const stt = triedNative && status.stt === "native"
      ? (status.sarvam === "ok" && canRecordNow ? "sarvam" : recognitionClass() ? "browser" : "none")
      : status.stt;
    if (stt === "none") throw new Error("unsupported");
    if (stt === "sarvam") {
      try {
        const transcript = await sarvamListen(capture);
        if (!transcript || controller.signal.aborted) throw new Error("no-speech");
        logVoice("transcript-length", transcript.length);
        return transcript;
      } catch (error) {
        if (error instanceof Error && error.message === "stt-recorded-fallback") throw error;
        if (!(error instanceof Error) || error.message !== "sarvam-no-credits") throw error;
        // Sarvam just ran out of credits; fall through to phone recognition if available (with honest notice).
        if (!triedNative && isNativeApp() && nativeOfflineRecognition) {
          const transcript = await nativeListen(capture, opts.onPartial, {
            lang: "hi-IN",
            preferOffline: true,
            skipNativeRationale: true,
          });
          if (!transcript || controller.signal.aborted || isGarbledTranscript(transcript)) throw new Error("no-speech");
          logVoice("stt-status", "native");
          logVoice("transcript-length", transcript.length);
          return transcript;
        }
        if (!recognitionClass()) throw new Error("unsupported");
        opts.onPartial?.(phoneSttNotice());
      }
    } else if (!triedNative && stt === "native" && isNativeApp() && nativeOfflineRecognition) {
      const transcript = await nativeListen(capture, opts.onPartial, {
        lang: "hi-IN",
        preferOffline: true,
        skipNativeRationale: true,
      });
      if (!transcript || controller.signal.aborted || isGarbledTranscript(transcript)) throw new Error("no-speech");
      logVoice("stt-status", "native");
      logVoice("transcript-length", transcript.length);
      return transcript;
    } else {
      // Honest one-line notice before browser recognition starts (so Android's Google beep is expected).
      opts.onPartial?.(phoneSttNotice());
    }
    // Keep a local MediaRecorder copy alongside browser STT when possible so audio can be re-transcribed later.
    const bgAbort = new AbortController();
    let bgStop = () => bgAbort.abort();
    const canRecord = typeof MediaRecorder !== "undefined" && typeof navigator.mediaDevices?.getUserMedia === "function";
    const bgRecord = canRecord
      ? recordAudio(
        { signal: bgAbort.signal, setStop: (s) => { bgStop = s; }, onReady: () => {} },
        { allowLowSignalKeep: true },
      ).catch(() => undefined)
      : Promise.resolve(undefined);
    try {
      const transcript = await browserListen(capture, opts.onPartial)
        .then((text) => { logVoice("stt-status", "ok"); return text; })
        .catch((error: Error) => { logVoice("stt-status", error.message); throw error; });
      bgStop();
      void bgRecord;
      if (!transcript || controller.signal.aborted) throw new Error("no-speech");
      logVoice("transcript-length", transcript.length);
      return transcript;
    } catch (error) {
      bgAbort.abort();
      throw error;
    }
  } finally {
    opts.signal?.removeEventListener("abort", abort);
    listening = undefined;
  }
}

// Offline turns: on native Capacitor, run on-device Android SpeechRecognizer first;
// in browsers, always capture with MediaRecorder and run browser recognition only as a bonus.
let offlineRecognition = true;
let nativeOfflineRecognition = true;

export async function listenOffline(opts: ListenOptions = {}): Promise<{ transcript: string; audio?: Blob }> {
  if (speaking || listening || opts.signal?.aborted || (typeof document !== "undefined" && document.hidden)) {
    throw new Error("no-speech");
  }
  warmAudioContext();
  const controller = new AbortController();
  const abort = () => controller.abort();
  const session = { abort, stop: abort };
  listening = session;
  opts.signal?.addEventListener("abort", abort, { once: true });
  const canRecord = typeof MediaRecorder !== "undefined" && typeof navigator !== "undefined"
    && typeof navigator.mediaDevices?.getUserMedia === "function";
  try {
    opts.onState?.("opening");
    if (isNativeApp() && nativeOfflineRecognition) {
      const nativeCapture: Capture = {
        signal: controller.signal,
        setStop: (stop) => { session.stop = stop; },
        onReady: () => opts.onState?.("listening"),
      };
      try {
        const transcript = await nativeListen(nativeCapture, opts.onPartial, {
          lang: "hi-IN",
          preferOffline: true,
          skipNativeRationale: true,
        });
        if (isGarbledTranscript(transcript)) {
          diag("stt:garbled", { source: "offline-native", len: transcript.length });
          throw new Error("no-speech");
        }
        logVoice("stt-status", "offline-native");
        logVoice("transcript-length", transcript.length);
        return { transcript };
      } catch (error) {
        if (controller.signal.aborted) throw new Error("no-speech");
        const reason = error instanceof Error ? error.message : "unknown";
        if (reason === "not-allowed" || reason === "no-speech") throw error;
        if (reason === "unsupported") nativeOfflineRecognition = false;
        diag("native:offline-fallback", { reason });
        // Fall through cleanly to local MediaRecorder capture or tap form.
      }
    }
    if (offlineRecognition && recognitionClass()) {
      const recAbort = new AbortController();
      let recStop: (() => void) | undefined;
      let recReady = false;
      let recFailed = false;
      let recogStop: (() => void) | undefined;

      // Start MediaRecorder in parallel if supported, so we never lose what the user started saying.
      const recPromise: Promise<Blob | undefined> = canRecord
        ? recordAudio(
          {
            signal: AbortSignal.any([controller.signal, recAbort.signal]),
            setStop: (stop) => { recStop = stop; },
            onReady: () => { recReady = true; },
            hold: opts.hold,
            onLevel: opts.onLevel,
          },
          { allowLowSignalKeep: true },
        ).catch(() => { recFailed = true; return undefined; })
        : Promise.resolve(undefined);

      let notifiedReady = false;
      const onReady = () => {
        if (!notifiedReady) {
          notifiedReady = true;
          opts.onState?.("listening");
        }
      };
      session.stop = () => {
        recogStop?.();
        recStop?.();
      };
      try {
        const transcript = await browserListen(
          { signal: controller.signal, setStop: (stop) => { recogStop = stop; }, onReady, hold: opts.hold },
          opts.onPartial,
          { offline: true },
        );
        logVoice("stt-status", "offline-browser");
        // Keep the recorded audio if MediaRecorder captured any, else stop it quietly.
        if (recStop) recStop();
        else recAbort.abort();
        const audio = await Promise.race([recPromise, new Promise<undefined>((r) => setTimeout(() => r(undefined), 250))]);
        return { transcript, ...(audio ? { audio } : {}) };
      } catch (error) {
        if (controller.signal.aborted) {
          recAbort.abort();
          throw new Error("no-speech");
        }
        // Any offline recognition failure with zero transcript (including Android "no-speech" / empty onend)
        // means offline speech recognition is unavailable on this phone — disable for the session & record locally.
        const reason = error instanceof Error ? error.message : "unknown";
        offlineRecognition = false;
        diag("recog:disabled", { reason, offline: true });
        if (!canRecord) {
          recAbort.abort();
          throw new Error("unsupported");
        }
        opts.onRecording?.();
        if (recReady && !recFailed && recStop) {
          // Parallel MediaRecorder is already running; hand stop control to it and keep capturing!
          onReady();
          session.stop = () => recStop?.();
          const audio = await recPromise;
          if (audio) return { transcript: "", audio };
        } else {
          recAbort.abort();
        }
        // Parallel capture couldn't share the mic with SpeechRecognition (common on Android); start clean now.
        const capture: Capture = {
          signal: controller.signal,
          setStop: (stop) => { session.stop = stop; },
          onReady,
          hold: opts.hold,
          onLevel: opts.onLevel,
        };
        return { transcript: "", audio: await recordAudio(capture, { allowLowSignalKeep: true }) };
      }
    }
    if (controller.signal.aborted) throw new Error("no-speech");
    if (!canRecord) throw new Error("unsupported");
    opts.onRecording?.();
    const capture: Capture = {
      signal: controller.signal,
      setStop: (stop) => { session.stop = stop; },
      onReady: () => opts.onState?.("listening"),
      hold: opts.hold,
      onLevel: opts.onLevel,
    };
    return { transcript: "", audio: await recordAudio(capture, { allowLowSignalKeep: true }) };
  } finally {
    opts.signal?.removeEventListener("abort", abort);
    listening = undefined;
  }
}

export const offlineRecognitionWorks = () =>
  (isNativeApp() && nativeOfflineRecognition) || (offlineRecognition && !!recognitionClass());

export function stopListening(): void {
  holdActive = false;
  listening?.stop();
}

/** True while a push-to-talk hold turn is active. */
export function isHolding(): boolean {
  return holdActive;
}

/**
 * Push-to-talk (online): call on pointerdown / touchstart of the mic orb.
 * Keeps listening through ambient noise without auto-stopping on silence until `endHold()` is called.
 */
export async function startHold(opts: Omit<ListenOptions, "hold"> = {}): Promise<string> {
  holdActive = true;
  diag("ptt:start");
  try {
    return await listenOnce({ ...opts, hold: true });
  } finally {
    holdActive = false;
  }
}

/**
 * Push-to-talk (offline / local-only): call on pointerdown / touchstart when offline.
 * Records until `endHold()` is called and returns `{ transcript, audio }`.
 */
export async function startHoldOffline(opts: Omit<ListenOptions, "hold"> = {}): Promise<{ transcript: string; audio?: Blob }> {
  holdActive = true;
  diag("ptt:start", { offline: true });
  try {
    return await listenOffline({ ...opts, hold: true });
  } finally {
    holdActive = false;
  }
}

/** Push-to-talk release: call on pointerup / touchend to finish the hold turn and transcribe. */
export function endHold(): void {
  if (!holdActive) return;
  holdActive = false;
  diag("ptt:end");
  listening?.stop();
}

/** Cancel an active push-to-talk turn without submitting (e.g. pointercancel). */
export function cancelHold(): void {
  if (!holdActive) return;
  holdActive = false;
  diag("ptt:cancel");
  listening?.abort();
}

if (typeof window !== "undefined" && isDebugEnabled()) {
  window.__ashaVoiceApi = {
    startHold,
    startHoldOffline,
    endHold,
    cancelHold,
    isHolding,
    listenOnce,
    stopListening,
    isGarbledTranscript,
    MIC_AUDIO_CONSTRAINTS,
  };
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
  return text.normalize("NFC")
    .replace(/₹\s*(\p{Nd}[\p{Nd},]*(?:\.\p{Nd}+)?)/gu, "$1 रुपये")
    .replace(/\s*₹/g, " रुपये")
    .replace(/ए\s*\.?\s*एन\s*\.?\s*एम\.?|एएनएम(?:\s+दीदी)?/g, "सुपरवाइज़र")
    .replace(/\b(PHC|ANM|BP)\b/gi, (abbr) => ({
      PHC: "पी एच सी", ANM: "सुपरवाइज़र", BP: "बी पी",
    })[abbr.toUpperCase()] ?? abbr)
    .replace(/\s+/g, " ")
    .trim();
}

/** The clip to play, or the still-open response when a new Gemini line is streaming in. */
async function fetchTtsBlob(normalizedText: string, signal: AbortSignal, timeoutMs: number): Promise<Blob | Response | undefined> {
  if (isLocalOnlyMode()) return undefined;
  const cached = audioCache.get(memoryKey(normalizedText));
  if (cached) return cached;
  if (signal.aborted || (typeof navigator !== "undefined" && !navigator.onLine)) return undefined;
  const sarvam = await sarvamHealth();
  if (sarvam !== "ok" && !serverHasOtherVoice) {
    // Never send doomed Sarvam requests; only fetch /api/tts if the exact line is already baked in BUNDLED_DIR.
    if (!await isBundledOnServer(normalizedText)) return undefined;
  }
  // Limits the wait for an answer and for a whole clip; a stream, once answered, plays for as long as it runs.
  const limit = new AbortController();
  const timer = setTimeout(() => limit.abort(), timeoutMs);
  try {
    const response = await fetch(apiUrl("/api/tts"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: normalizedText, lang: "hi-IN", ...(isGeminiMode() && { engine: "gemini", stream: true }) }),
      signal: AbortSignal.any([signal, limit.signal]),
    });
    if (response.status === 401 || response.status === 402 || response.status === 403) {
      markSarvamUnavailable(`tts-${response.status}`);
      return undefined;
    }
    if (response.status === 429) {
      // Transient rate limit: degrade silently to stitched Bulbul clips without latching no_credits.
      diag("tts:rate-limited");
      return undefined;
    }
    if (!response.ok) {
      diag("tts:http-fail", { status: response.status });
      return undefined;
    }
    if (response.headers.get("Content-Type")?.startsWith("audio/pcm")) return response;
    const blob = await response.blob();
    if (blob.size) {
      voiceOf.set(blob, providerOf(response));
      if (isGeminiMode() || mayKeep(response)) {
        if (audioCache.size >= 48) audioCache.delete(audioCache.keys().next().value!);
        audioCache.set(memoryKey(normalizedText), blob);
      }
      return blob;
    }
  } catch {
    diag("tts:fetch-error");
  } finally {
    clearTimeout(timer);
  }
  return undefined;
}

/** Plays raw 24 kHz PCM16 as it arrives, each piece queued behind the last; false when nothing could be played. */
async function playStream(response: Response, signal: AbortSignal): Promise<boolean> {
  if (!response.body || signal.aborted || typeof AudioContext === "undefined") return false;
  const context = audioContext ??= new AudioContext();
  await context.resume().catch(() => {});
  const reader = response.body.getReader();
  const cancel = () => { void reader.cancel().catch(() => {}); };
  signal.addEventListener("abort", cancel, { once: true });
  const sources: AudioBufferSourceNode[] = [];
  let at = 0;
  let odd = new Uint8Array(0); // a network piece can end halfway through a sample
  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read();
      if (done) break;
      const bytes = new Uint8Array(odd.length + value.length);
      bytes.set(odd);
      bytes.set(value, odd.length);
      const count = bytes.length >> 1;
      odd = bytes.slice(count * 2);
      if (!count) continue;
      const samples = new DataView(bytes.buffer);
      const buffer = context.createBuffer(1, count, 24_000);
      const channel = buffer.getChannelData(0);
      for (let i = 0; i < count; i++) channel[i] = samples.getInt16(i * 2, true) / 32768;
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(context.destination);
      at = Math.max(at, context.currentTime + 0.05);
      source.start(at);
      at += buffer.duration;
      if (!sources.length) logPlayed("gemini (stream)");
      sources.push(source);
    }
  } catch { /* dropped mid-sentence: what arrived still plays, and is not repeated from clips */ }
  signal.removeEventListener("abort", cancel);
  await untilPlayed(context, at, sources, signal);
  return sources.length > 0;
}

/** Resolves when the scheduled sources have played out; an abort silences them at once. */
function untilPlayed(context: AudioContext, end: number, sources: AudioBufferSourceNode[], signal: AbortSignal) {
  return new Promise<void>((resolve) => {
    const timer = setTimeout(done, Math.max(0, (end - context.currentTime) * 1000));
    function done() {
      clearTimeout(timer);
      signal.removeEventListener("abort", stop);
      resolve();
    }
    function stop() {
      for (const source of sources) try { source.stop(); } catch { /* not started */ }
      done();
    }
    if (signal.aborted) stop();
    else signal.addEventListener("abort", stop, { once: true });
  });
}

// Local-only mode's one server voice: IndicF5 on the server machine, when /api/health says it is up. No cloud API.
async function playIndicF5(text: string, signal: AbortSignal): Promise<boolean> {
  try {
    const health = await fetch(apiUrl("/api/health"), {
      signal: AbortSignal.any([signal, AbortSignal.timeout(2500)]), cache: "no-store",
    });
    if (!(await health.json()).providers?.indicf5) return false;
    const response = await fetch(apiUrl("/api/tts"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, lang: "hi-IN", engine: "local" }),
      signal: AbortSignal.any([signal, AbortSignal.timeout(20_000)]),
    });
    if (!response.ok) return false;
    logPlayed(providerOf(response));
    return await playAudio(await response.blob(), signal);
  } catch {
    return false;
  }
}

export async function speak(speech: string, localAudio?: HTMLAudioElement): Promise<void> {
  if (!speech.trim()) return;
  cancelSpeech();
  listening?.abort();
  clearTimeout(micIdle);
  warmAudioContext();
  const controller = new AbortController();
  const { signal } = controller;
  speaking = controller;
  const fullNormalized = speechText(speech);
  const lineCap = Math.max(8000, 95 * fullNormalized.length);

  async function clipFallback(raw: string) {
    const hardCap = setTimeout(() => controller.abort(), Math.max(6000, 95 * raw.length));
    // Bulbul clips only (never speechSynthesis/OS robotic voice); words without a clip stay on screen.
    try { await playClips(raw, signal); }
    finally { clearTimeout(hardCap); }
  }

  try {
    await whenUnmuted();
    if (signal.aborted) return;
    if (localAudio) {
      logPlayed("bulbul (baked line)");
      if (!await playAudio(localAudio, signal)) await clipFallback(speech);
      return;
    }
    if (isLocalOnlyMode()) {
      if (!await playIndicF5(fullNormalized, signal) && !signal.aborted) await clipFallback(speech);
      return;
    }
    const online = typeof navigator === "undefined" || navigator.onLine;
    if (!online) {
      await clipFallback(speech);
      return;
    }
    // Whole-reply in-memory cache hit plays in one shot.
    const wholeCached = audioCache.get(memoryKey(fullNormalized));
    if (wholeCached) {
      diag("tts:whole", { source: "memory", chars: fullNormalized.length });
      logPlayed(voiceOf.get(wholeCached) ?? "unknown");
      if (await playAudio(wholeCached, signal)) return;
      if (!signal.aborted) audioCache.delete(memoryKey(fullNormalized));
    }

    const sarvam = await sarvamHealth();
    if (signal.aborted) return;

    if (sarvam === "ok" || serverHasOtherVoice) {
      // Online with a server voice: always fetch ONE whole-reply audio from /api/tts (server checks
      // bundled/runtime cache first, otherwise calls Sarvam once). Never split or stitch clips online.
      const wholeBlob = await fetchTtsBlob(fullNormalized, signal, Math.min(15_000, lineCap));
      if (signal.aborted) return;
      if (wholeBlob instanceof Response) {
        if (await playStream(wholeBlob, signal) || signal.aborted) return;
      } else if (wholeBlob?.size) {
        diag("tts:whole", { source: "api", chars: fullNormalized.length, bytes: wholeBlob.size });
        logPlayed(voiceOf.get(wholeBlob) ?? "unknown");
        if (await playAudio(wholeBlob, signal)) return;
        if (!signal.aborted) audioCache.delete(memoryKey(fullNormalized));
      }
      // Only fall back to offline clips if /api/tts itself failed (402, 429, 5xx, timeout).
      diag("tts:fallback-clips", { reason: "api-failed" });
      await clipFallback(speech);
      return;
    }

    // Online without Sarvam credits (no_credits / missing): check server bundled whole-reply first.
    if (await isBundledOnServer(fullNormalized)) {
      const wholeBlob = await fetchTtsBlob(fullNormalized, signal, Math.min(10_000, lineCap));
      if (signal.aborted) return;
      if (wholeBlob instanceof Blob && wholeBlob.size) {
        diag("tts:whole", { source: "bundled", chars: fullNormalized.length, bytes: wholeBlob.size });
        logPlayed(voiceOf.get(wholeBlob) ?? "unknown");
        if (await playAudio(wholeBlob, signal)) return;
      }
    }
    // Stitched Bulbul offline clips are allowed when all Sarvam keys are out of credits / missing.
    diag("tts:fallback-clips", { reason: sarvam });
    await clipFallback(speech);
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
  return text.replace(/₹\s*(\p{Nd}[\p{Nd},]*(?:\.\p{Nd}+)?)/gu, "$1 रुपये")
    .replace(/\s*₹/g, " रुपये")
    .replace(/बी\s+पी/gu, "बीपी")
    .replace(/पी\s+एच\s+सी/gu, "पीएचसी")
    .replace(/एस\s+एन\s+सी\s+यू/gu, "एसएनसीयू")
    .replace(/\bBP\b/gi, "बीपी")
    .replace(/\bPHC\b/gi, "पीएचसी")
    .replace(/\bSNCU\b/gi, "एसएनसीयू")
    .replace(/\bHb\b/gi, "एचबी")
    .replace(/\d+(?:\.\d+)?/g, (number) => {
      const [whole, fraction] = number.split(".");
      return numberWordsHi(Number(whole)) + (fraction ? ` दशमलव ${Array.from(fraction, (digit) => HINDI_DIGITS[Number(digit)]).join(" ")}` : "");
    });
}

const MAX_NAME_CLIP_FETCHES = 20;
const NAME_CLIP_THROTTLE_MS = 150;

/** While online: keep a capped, throttled set of Bulbul household-name clips so offline readbacks never trip TTS rate limits. */
export async function cacheNameClips(names: string[], maxFetches = MAX_NAME_CLIP_FETCHES): Promise<void> {
  if (isLocalOnlyMode() || isGeminiMode()) return; // name prefetching would call Sarvam (or burn Gemini quota)
  const sarvamOutOfCredits = () => sessionSarvamStatus === "no_credits";
  if (typeof caches === "undefined" || !navigator.onLine) return;
  if (sarvamOutOfCredits()) return;
  try {
    const cache = await caches.open(NAME_CACHE);
    let fetched = 0;
    for (const name of new Set(names.map(clipKey).filter(Boolean))) {
      if (fetched >= maxFetches) break;
      if (await cache.match(nameUrl(name))) continue;
      if (fetched > 0) await new Promise((resolve) => window.setTimeout(resolve, NAME_CLIP_THROTTLE_MS));
      if (!navigator.onLine || sarvamOutOfCredits() || isLocalOnlyMode()) return; // switched to local-only mid-way
      const response = await fetch(apiUrl("/api/tts"), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: name, lang: "hi-IN" }), signal: AbortSignal.timeout(15_000),
      });
      if (response.status === 401 || response.status === 402 || response.status === 403) {
        markSarvamUnavailable(`name-cache-${response.status}`);
        return;
      }
      if (response.status === 429 || !response.ok) return; // Rate-limited or Sarvam down: stop immediately.
      if (!mayKeep(response)) return; // name clips are kept for good
      await cache.put(nameUrl(name), new Response(await response.blob(), { headers: { "Content-Type": response.headers.get("Content-Type") ?? "audio/mpeg" } }));
      fetched += 1;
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
  const clipCount = plan.filter(Boolean).length;
  diag("tts:clips", { matched: clipCount });
  if (!clipCount || signal.aborted || typeof AudioContext === "undefined") return false;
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
  if (typeof window !== "undefined") {
    window.__ashaClipPlays = (window.__ashaClipPlays ?? 0) + sources.length;
  }
  logPlayed("bulbul (baked clips)");
  await untilPlayed(context, at, sources, signal);
  return true;
}

/** Speak without network: Bulbul clips only; anything without a clip stays as text on screen. */
export async function speakOffline(speech: string): Promise<void> {
  if (!speech.trim()) return;
  cancelSpeech();
  listening?.abort();
  clearTimeout(micIdle);
  warmAudioContext();
  const controller = new AbortController();
  speaking = controller;
  try {
    await whenUnmuted();
    if (controller.signal.aborted) return;
    const spoken = isLocalOnlyMode() && await playIndicF5(speechText(speech), controller.signal);
    if (!spoken && !controller.signal.aborted) await playClips(speech, controller.signal);
  }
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
