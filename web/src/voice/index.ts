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
  onend: (() => void) | null;
};
type BrowserSpeech = typeof globalThis & {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition;
  webkitAudioContext?: typeof AudioContext;
};
type ListenOptions = { onPartial?: (text: string) => void; signal?: AbortSignal };
type Capture = { signal: AbortSignal; setStop: (stop: () => void) => void };

const browser = globalThis as BrowserSpeech;
let listening: { abort: () => void; stop: () => void } | undefined;
let speaking: AbortController | undefined;
let healthRequest: Promise<boolean> | undefined;
const audioCache = new Map<string, Blob>();

function recognitionClass() {
  return browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
}

function hasBrowserTts() {
  return typeof speechSynthesis !== "undefined" && typeof SpeechSynthesisUtterance !== "undefined";
}

function sarvamAvailable() {
  if (!healthRequest) {
    healthRequest = fetch("/api/health", { signal: AbortSignal.timeout(1800), cache: "no-store" })
      .then(async (response) => response.ok && (await response.json()).keys?.sarvam === true)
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
    tts: ready ? "sarvam" : hasBrowserTts() ? "browser" : "none",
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

function browserListen({ signal, setStop }: Capture, onPartial?: ListenOptions["onPartial"]): Promise<string> {
  return new Promise((resolve, reject) => {
    const SpeechRecognition = recognitionClass();
    if (!SpeechRecognition) return reject(new Error("unsupported"));
    const recognition = new SpeechRecognition();
    recognition.lang = "hi-IN";
    recognition.interimResults = true;
    recognition.continuous = false;
    let latest = "";
    let final = "";
    let timeout: ReturnType<typeof setTimeout>;

    function finish(error?: Error) {
      clearTimeout(timeout);
      signal.removeEventListener("abort", abort);
      recognition.onresult = recognition.onerror = recognition.onend = null;
      const transcript = (final || latest).trim();
      if (error) reject(error);
      else if (transcript) resolve(transcript);
      else reject(new Error("no-speech"));
    }

    function abort() {
      finish(new Error("no-speech"));
      try { recognition.abort(); } catch { /* already stopped */ }
    }

    function stop() {
      try { recognition.stop(); } catch { finish(); }
    }

    recognition.onresult = ({ results }) => {
      const entries = Array.from(results);
      latest = entries.map((result) => result[0].transcript).join(" ");
      final = entries.filter((result) => result.isFinal).map((result) => result[0].transcript).join(" ");
      onPartial?.(latest);
    };
    recognition.onerror = ({ error }) => finish(recognitionError(error));
    recognition.onend = () => finish();
    signal.addEventListener("abort", abort, { once: true });
    try {
      recognition.start();
      timeout = setTimeout(stop, 12_000);
      setStop(stop);
    } catch (error) {
      finish(recognitionError(error instanceof Error ? error.name : ""));
    }
  });
}

function recordAudio({ signal, setStop }: Capture): Promise<Blob> {
  return new Promise((resolve, reject) => {
    let stream: MediaStream | undefined;
    let recorder: MediaRecorder | undefined;
    let audioContext: AudioContext | undefined;
    let silence: ReturnType<typeof setInterval>;
    let timeout: ReturnType<typeof setTimeout>;
    let finished = false;
    const chunks: Blob[] = [];

    function finish(error?: Error) {
      if (finished) return;
      finished = true;
      clearInterval(silence);
      clearTimeout(timeout);
      signal.removeEventListener("abort", abort);
      if (recorder && recorder.state !== "inactive") recorder.stop();
      stream?.getTracks().forEach((track) => track.stop());
      void audioContext?.close().catch(() => {});
      if (error) reject(error);
      else if (chunks.length) resolve(new Blob(chunks, { type: recorder?.mimeType || chunks[0].type }));
      else reject(new Error("no-speech"));
    }

    function stop() {
      clearInterval(silence);
      clearTimeout(timeout);
      if (recorder?.state === "recording") recorder.stop();
      else if (!recorder) finish();
    }

    function abort() {
      finish(new Error("no-speech"));
    }

    signal.addEventListener("abort", abort, { once: true });
    setStop(stop);
    if (finished) return;
    void navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true } })
      .then((source) => {
        if (finished) {
          source.getTracks().forEach((track) => track.stop());
          return;
        }
        stream = source;
        recorder = new MediaRecorder(source);
        recorder.ondataavailable = ({ data }) => { if (data.size) chunks.push(data); };
        recorder.onerror = () => finish(new Error("no-speech"));
        recorder.onstop = () => finish();
        recorder.start();
        timeout = setTimeout(stop, 12_000);

        try {
          const AudioContext = browser.AudioContext ?? browser.webkitAudioContext;
          if (!AudioContext) return;
          audioContext = new AudioContext();
          const analyser = audioContext.createAnalyser();
          audioContext.createMediaStreamSource(source).connect(analyser);
          void audioContext.resume().catch(() => {});
          const samples = new Float32Array(analyser.fftSize);
          // Wait up to 7 s for her to start speaking; only then stop after 1.5 s of silence.
          const started = performance.now();
          let lastSound = started;
          let heard = false;
          silence = setInterval(() => {
            if (audioContext?.state !== "running") return;
            analyser.getFloatTimeDomainData(samples);
            const rms = Math.sqrt(samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length);
            const now = performance.now();
            if (rms > 0.016) { lastSound = now; heard = true; }
            else if (heard ? now - lastSound >= 1500 : now - started >= 7000) stop();
          }, 75);
        } catch { /* capture still stops on release or timeout */ }
      })
      .catch((error: unknown) => finish(recognitionError(error instanceof Error ? error.name : "")));
  });
}

async function sarvamListen(capture: Capture): Promise<string> {
  const audio = await recordAudio(capture);
  const extension = audio.type.includes("mp4") ? "mp4" : audio.type.includes("ogg") ? "ogg" : "webm";
  const form = new FormData();
  form.append("audio", audio, `visit.${extension}`);
  try {
    const response = await fetch("/api/stt", {
      method: "POST",
      body: form,
      signal: AbortSignal.any([capture.signal, AbortSignal.timeout(15_000)]),
    });
    if (!response.ok) throw new Error("network");
    const { transcript } = await response.json();
    if (typeof transcript !== "string") throw new Error("network");
    return transcript.trim();
  } catch {
    throw new Error(capture.signal.aborted ? "no-speech" : "network");
  }
}

export async function listenOnce(opts: ListenOptions = {}): Promise<string> {
  if (speaking || listening || opts.signal?.aborted) throw new Error("no-speech");
  const controller = new AbortController();
  const abort = () => controller.abort();
  const session = { abort, stop: abort };
  listening = session;
  opts.signal?.addEventListener("abort", abort, { once: true });
  try {
    const { stt } = await voiceStatus();
    if (controller.signal.aborted) throw new Error("no-speech");
    if (stt === "none") throw new Error("unsupported");
    const capture = {
      signal: controller.signal,
      setStop: (stop: () => void) => { session.stop = stop; },
    };
    const transcript = stt === "sarvam" ? await sarvamListen(capture) : await browserListen(capture, opts.onPartial);
    if (!transcript || controller.signal.aborted) throw new Error("no-speech");
    return transcript;
  } finally {
    opts.signal?.removeEventListener("abort", abort);
    listening = undefined;
  }
}

export function stopListening(): void {
  listening?.stop();
}

async function playAudio(audioData: Blob, signal: AbortSignal): Promise<boolean> {
  const url = URL.createObjectURL(audioData);
  try {
    const player = new Audio(url);
    return await new Promise<boolean>((resolve) => {
      function finish(played: boolean) {
        signal.removeEventListener("abort", abort);
        player.onended = player.onerror = null;
        resolve(played);
      }
      function abort() {
        player.pause();
        finish(false);
      }
      player.onended = () => finish(true);
      player.onerror = () => finish(false);
      signal.addEventListener("abort", abort, { once: true });
      void player.play().catch(() => finish(false));
    });
  } finally {
    URL.revokeObjectURL(url);
  }
}

async function hindiVoice(signal: AbortSignal): Promise<SpeechSynthesisVoice | undefined> {
  if (!hasBrowserTts() || signal.aborted) return;
  if (!speechSynthesis.getVoices().length) {
    await new Promise<void>((resolve) => {
      const timeout = setTimeout(done, 1000);
      function done() {
        clearTimeout(timeout);
        speechSynthesis.removeEventListener("voiceschanged", changed);
        signal.removeEventListener("abort", done);
        resolve();
      }
      function changed() {
        if (speechSynthesis.getVoices().length) done();
      }
      signal.addEventListener("abort", done, { once: true });
      speechSynthesis.addEventListener("voiceschanged", changed);
      changed();
    });
  }
  const hindi = speechSynthesis.getVoices().filter((voice) => /^hi(?:-|_|$)/i.test(voice.lang));
  const preferred = hindi.filter((voice) =>
    !voice.localService || !/microsoft|kalpana|hemant/i.test(voice.name) || /natural|online/i.test(voice.name),
  );
  const choices = preferred.length ? preferred : hindi;
  return choices.find((voice) => /natural|online/i.test(voice.name))
    ?? choices.find((voice) => /google/i.test(voice.name))
    ?? choices.find((voice) => voice.localService === false)
    ?? choices[0];
}

async function browserSpeak(speech: string, signal: AbortSignal): Promise<void> {
  const voice = await hindiVoice(signal);
  if (!voice) return;
  const sentences = speech.match(/[^।?!\.]+[।?!\.]*/gu) ?? [];
  for (const sentence of sentences) {
    if (signal.aborted) return;
    if (!sentence.trim()) continue;
    await new Promise<void>((resolve) => {
      const utterance = new SpeechSynthesisUtterance(sentence.trim());
      utterance.lang = "hi-IN";
      utterance.voice = voice;
      utterance.rate = 1.0;
      utterance.pitch = 1.0;
      function done() {
        signal.removeEventListener("abort", done);
        utterance.onend = utterance.onerror = null;
        resolve();
      }
      signal.addEventListener("abort", done, { once: true });
      utterance.onend = utterance.onerror = done;
      speechSynthesis.speak(utterance);
    });
  }
}

function speechText(text: string): string {
  return text.replace(/₹\s*(\p{Nd}[\p{Nd},]*(?:\.\p{Nd}+)?)/gu, "$1 रुपये")
    .replace(/\s*₹/g, " रुपये")
    .replace(/\b(PHC|ANM|BP)\b/gi, (abbr) => ({
      PHC: "पी एच सी", ANM: "ए एन एम", BP: "बी पी",
    })[abbr.toUpperCase()] ?? abbr);
}

export async function speak(speech: string): Promise<void> {
  if (!speech.trim()) return;
  cancelSpeech();
  listening?.abort();
  const controller = new AbortController();
  const { signal } = controller;
  speaking = controller;
  try {
    const text = speechText(speech);
    const cached = audioCache.get(text);
    if (cached) {
      if (await playAudio(cached, signal)) return;
    } else if (await sarvamAvailable() && !signal.aborted) {
      try {
        const response = await fetch("/api/tts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, lang: "hi-IN" }),
          signal: AbortSignal.any([signal, AbortSignal.timeout(15_000)]),
        });
        if (response.ok) {
          const audio = await response.blob();
          if (audio.size) {
            if (audioCache.size >= 32) audioCache.delete(audioCache.keys().next().value!);
            audioCache.set(text, audio);
          }
          if (!signal.aborted && await playAudio(audio, signal)) return;
        }
      } catch { /* use browser synthesis */ }
    }
    await browserSpeak(text, signal);
  } catch { /* speech is optional */ }
  finally {
    if (speaking === controller) speaking = undefined;
  }
}

export function cancelSpeech(): void {
  speaking?.abort();
  speaking = undefined;
  try { if (hasBrowserTts()) speechSynthesis.cancel(); } catch { /* already stopped */ }
}
