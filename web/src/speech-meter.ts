// What the orb hears: the mic level while she talks, the reply's level and progress while Didi talks.
import type { OrbLevel } from "./orb";

/** Shared by every conversation orb; only one of mic or speech is ever live. */
export const orbLevel: OrbLevel = { current: 0 };

const normalise = (rms: number) => Math.min(1, Math.max(0, (rms - 0.012) * 4.8));
export const hearMic = (rms: number) => { orbLevel.current = normalise(rms); };

// The voice layer does not expose its <audio> element, so remember whichever one last played.
let player: HTMLAudioElement | null = null;
const play = HTMLMediaElement.prototype.play;
HTMLMediaElement.prototype.play = function (this: HTMLMediaElement) {
  if (this instanceof HTMLAudioElement) player = this;
  return play.call(this);
};

let context: AudioContext | undefined;
const analysers = new WeakMap<HTMLAudioElement, AnalyserNode | null>();

// captureStream taps the sound without rerouting it, so a suspended context can never mute Didi.
function analyserFor(element: HTMLAudioElement) {
  if (!analysers.has(element)) {
    let analyser: AnalyserNode | null = null;
    const stream = (element as HTMLAudioElement & { captureStream?: () => MediaStream }).captureStream?.();
    if (stream?.getAudioTracks().length) {
      context ??= new AudioContext();
      void context.resume().catch(() => {});
      analyser = context.createAnalyser();
      analyser.fftSize = 512;
      context.createMediaStreamSource(stream).connect(analyser);
    }
    if (!stream || stream.getAudioTracks().length) analysers.set(element, analyser);
  }
  return analysers.get(element) ?? null;
}

/** What the duplex voice has scheduled (voice/duplex.ts): when its first sound starts, how much is queued, and whether it is all in. */
export const playback = { start: 0, queued: 0, done: false };
export const resetPlayback = () => { playback.start = playback.queued = 0; playback.done = false; };

// How long she takes per character of speech, learned from the replies she has finished (a phone's voice speed barely moves).
const RATE_KEY = "asha-didi:ms-per-char";
const readRate = () => { try { const rate = Number(localStorage.getItem(RATE_KEY)); return rate >= 40 && rate <= 160 ? rate : 75; } catch { return 75; } };
let msPerChar = readRate();
const learn = (ms: number, chars: number) => {
  msPerChar = Math.min(160, Math.max(40, msPerChar * 0.5 + (ms / chars) * 0.5));
  try { localStorage.setItem(RATE_KEY, String(Math.round(msPerChar))); } catch { /* storage unavailable */ }
};

/**
 * Feeds orbLevel while Didi speaks and reports 0..1 progress through her speech, the clock the subtitles and cards follow.
 * Exact when one <audio> plays it; for the duplex stream the first sound and the queued length; otherwise (stitched clips)
 * a guess from the characters at the learned pace, which snaps to the real end because the stage leaves "speaking" with the sound.
 */
export function followSpeech(text: string, onProgress: (progress: number) => void) {
  const started = performance.now();
  const chars = Math.max(1, text.length);
  const samples = new Float32Array(512);
  let frame = 0;
  let known = 0; // ms of the whole speech, once something has said so
  let reached = 0;
  const tick = () => {
    const now = performance.now();
    const live = player && !player.paused && player.duration > 0 && Number.isFinite(player.duration) ? player : null;
    const analyser = live && analyserFor(live);
    const elapsed = now - started;
    if (analyser) {
      analyser.getFloatTimeDomainData(samples);
      let sum = 0;
      for (const sample of samples) sum += sample * sample;
      orbLevel.current = normalise(Math.sqrt(sum / samples.length));
    } else {
      // No tap on the sound (clip playback): a speech-like envelope keeps the orb alive.
      orbLevel.current = 0.2 + 0.5 * Math.abs(Math.sin(elapsed / 130) * Math.sin(elapsed / 470));
    }
    // a stream from an earlier reply is stale once its own length and a margin have passed
    const streaming = playback.start > 0 && now - playback.start < playback.queued * 1000 + 4000;
    let progress: number;
    if (live) {
      known = live.duration * 1000;
      progress = live.currentTime / live.duration;
    } else if (streaming) {
      if (playback.done) known = playback.queued * 1000;
      progress = (now - playback.start) / (known || Math.max(chars * msPerChar, playback.queued * 1000));
    } else progress = elapsed / (chars * msPerChar);
    reached = Math.min(1, Math.max(0, progress));
    onProgress(reached);
    frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
  return () => {
    cancelAnimationFrame(frame);
    orbLevel.current = 0;
    if (known && reached > 0.9 && chars > 15) learn(known, chars);
  };
}
