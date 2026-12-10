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

/** Feeds orbLevel while Didi speaks and reports 0..1 progress for the word highlight. Returns stop(). */
export function followSpeech(text: string, onProgress: (progress: number) => void) {
  const started = performance.now();
  const estimate = Math.max(1, text.length) * 75; // ms; used for stitched clips, which have no element
  const samples = new Float32Array(512);
  let frame = 0;
  const tick = () => {
    const live = player && !player.paused && player.duration > 0 && Number.isFinite(player.duration) ? player : null;
    const analyser = live && analyserFor(live);
    const elapsed = performance.now() - started;
    if (analyser) {
      analyser.getFloatTimeDomainData(samples);
      let sum = 0;
      for (const sample of samples) sum += sample * sample;
      orbLevel.current = normalise(Math.sqrt(sum / samples.length));
    } else {
      // No tap on the sound (clip playback): a speech-like envelope keeps the orb alive.
      orbLevel.current = 0.2 + 0.5 * Math.abs(Math.sin(elapsed / 130) * Math.sin(elapsed / 470));
    }
    onProgress(Math.min(1, live ? live.currentTime / live.duration : elapsed / estimate));
    frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
  return () => { cancelAnimationFrame(frame); orbLevel.current = 0; };
}
