// Noise-proof microphone constraints, adaptive ambient-floor VAD with short-burst rejection,
// and garbled/empty transcript detection.

export const MIC_AUDIO_CONSTRAINTS: MediaTrackConstraints = {
  channelCount: 1,
  echoCancellation: true,
  noiseSuppression: true,
  autoGainControl: true,
};

export const NOISE_CALIBRATION_MS = 300;
export const MIN_BURST_MS = 250;
export const BURST_GAP_MS = 125;
export const MIN_SPEECH_THRESHOLD = 0.005;
export const NOISE_THRESHOLD_MULTIPLIER = 1.85;
export const NOISE_THRESHOLD_MARGIN = 0.002;

export interface VadFrame {
  rms: number;
  at: number;
  duration: number;
}

export interface VadTickResult {
  calibratedNow?: { floor: number; threshold: number };
  speechStarted?: boolean;
  burstIgnoredMs?: number;
  isSpeechFrame: boolean;
}

/**
 * Adaptive Voice Activity Detector:
 * 1. Measures ambient background noise for ~300 ms when the mic opens.
 * 2. Sets the speech threshold relative to the measured ambient floor (instead of a fixed level).
 * 3. Ignores short impulsive bursts under ~250 ms (coughs, utensil clatter, door knocks)
 *    so they never trigger speech-start or end-of-speech prematurely.
 */
export class AdaptiveVad {
  private readonly startedAt: number;
  private readonly baseline: VadFrame[] = [];
  private calibrated = false;
  private floor = 0;
  private threshold = 0;
  private candidateBurstMs = 0;
  private candidateGapMs = 0;
  private inConfirmedBurst = false;
  private speechStarted = false;
  private speechMs = 0;
  private lastConfirmedAt: number | undefined;
  private peakRms = 0;
  private rmsSum = 0;
  private rmsFrames = 0;
  private ignoredBursts = 0;

  constructor(startedAt: number) {
    this.startedAt = startedAt;
  }

  get isCalibrated(): boolean { return this.calibrated; }
  get ambientFloor(): number { return this.floor; }
  get speechThreshold(): number { return this.threshold; }
  get hasSpeech(): boolean { return this.speechStarted; }
  get totalSpeechMs(): number { return this.speechMs; }
  get lastSpeechAt(): number | undefined { return this.lastConfirmedAt; }
  get peak(): number { return this.peakRms; }
  get averageRms(): number { return this.rmsFrames ? this.rmsSum / this.rmsFrames : 0; }
  get burstsIgnored(): number { return this.ignoredBursts; }

  private processFrame(rms: number, at: number, duration: number, result: VadTickResult): void {
    if (rms > this.threshold) {
      result.isSpeechFrame = true;
      this.candidateGapMs = 0;
      if (this.inConfirmedBurst) {
        this.speechMs += duration;
        this.lastConfirmedAt = at;
      } else {
        this.candidateBurstMs += duration;
        if (this.candidateBurstMs >= MIN_BURST_MS) {
          this.inConfirmedBurst = true;
          this.speechMs += this.candidateBurstMs;
          this.lastConfirmedAt = at;
          if (!this.speechStarted) {
            this.speechStarted = true;
            result.speechStarted = true;
          }
        }
      }
      return;
    }

    // Frame below threshold.
    if (this.inConfirmedBurst) {
      this.candidateGapMs += duration;
      if (this.candidateGapMs > BURST_GAP_MS) {
        this.inConfirmedBurst = false;
        this.candidateBurstMs = 0;
        this.candidateGapMs = 0;
      }
    } else if (this.candidateBurstMs > 0) {
      this.candidateGapMs += duration;
      if (this.candidateGapMs > BURST_GAP_MS) {
        // Short burst under MIN_BURST_MS (cough / utensil clatter): discard!
        result.burstIgnoredMs = Math.round(this.candidateBurstMs);
        this.ignoredBursts += 1;
        this.candidateBurstMs = 0;
        this.candidateGapMs = 0;
      }
    } else if (!this.speechStarted) {
      // Gently track slowly changing ambient noise before speech begins.
      this.floor = this.floor * 0.96 + rms * 0.04;
      this.threshold = Math.max(
        MIN_SPEECH_THRESHOLD,
        this.floor * NOISE_THRESHOLD_MULTIPLIER + NOISE_THRESHOLD_MARGIN,
      );
    }
  }

  push(rms: number, at: number, duration: number): VadTickResult {
    if (rms > this.peakRms) this.peakRms = rms;
    this.rmsSum += rms;
    this.rmsFrames += 1;
    const result: VadTickResult = { isSpeechFrame: false };

    if (!this.calibrated) {
      this.baseline.push({ rms, at, duration });
      if (at - this.startedAt < NOISE_CALIBRATION_MS) {
        return result;
      }
      const levels = this.baseline.map((f) => f.rms).sort((a, b) => a - b);
      // 25th percentile resists immediate-start speech while accurately capturing steady TV/street/children noise.
      const p25 = levels[Math.floor(levels.length / 4)] ?? 0;
      this.floor = p25;
      this.threshold = Math.max(
        MIN_SPEECH_THRESHOLD,
        this.floor * NOISE_THRESHOLD_MULTIPLIER + NOISE_THRESHOLD_MARGIN,
      );
      this.calibrated = true;
      result.calibratedNow = { floor: this.floor, threshold: this.threshold };
      for (const frame of this.baseline) {
        this.processFrame(frame.rms, frame.at, frame.duration, result);
      }
      this.baseline.length = 0;
      return result;
    }

    this.processFrame(rms, at, duration, result);
    return result;
  }
}

// Pure noise / breath fillers with no meaningful answer (distinct from valid yes/no/numbers like "हाँ", "नहीं", "जी", "7").
const NOISE_ONLY_RE = /^(?:\s|[.,!?।\-:;~…"'()[\]{}]|hm+|hmm+|um+|uh+|ah+|er+|oh+|o|arre|are|arey|अरे|ओह|ओ|हम्म+|ह्म्म+|अं|आह)+$/iu;
const HAS_SPEECH_CHAR_RE = /[\u0900-\u097FA-Za-z0-9]/;
const VALID_CHAR_RE = /[\u0900-\u097FA-Za-z0-9\s.,!?।\-/:₹%+'"]/g;
const DIGIT_RE = /[0-9\u0966-\u096F]/;
const LETTER_RE = /[\u0900-\u097FA-Za-z]/g;

/**
 * Return true when an STT transcript is empty, pure noise, foreign-script glitch, or garbled repetition
 * so Didi honestly asks the user to repeat instead of guessing.
 */
export function isGarbledTranscript(raw: string): boolean {
  const text = (raw ?? "").normalize("NFC").trim();
  if (!text) return true;
  if (text.includes("\uFFFD")) return true;
  if (!HAS_SPEECH_CHAR_RE.test(text)) return true;
  if (NOISE_ONLY_RE.test(text)) return true;

  // Check ratio of expected Hindi/Latin/digit/punctuation characters to total non-space characters.
  const nonSpace = text.replace(/\s+/g, "");
  const validMatches = text.match(VALID_CHAR_RE) ?? [];
  const validNonSpace = validMatches.filter((ch) => !/\s/.test(ch)).length;
  if (nonSpace.length > 0 && validNonSpace / nonSpace.length < 0.5) {
    return true;
  }

  const hasDigits = DIGIT_RE.test(text);
  const letters = text.match(LETTER_RE) ?? [];

  // A lone non-digit character ("a", "क", "ं") is an STT glitch; valid Hindi words ("जी", "ना", "हाँ", "BP") have >= 2 chars.
  if (!hasDigits && letters.length < 2) return true;

  // Pure single-character stutter ("aaaaa", "हहहहह") with no digits.
  const stripped = nonSpace.replace(/[.,!?।\-:;~…"'()[\]{}]/g, "").toLowerCase();
  if (!hasDigits && stripped.length >= 3 && new Set(stripped).size === 1) {
    return true;
  }

  // Hallucinated token loop from noisy STT ("ला ला ला ला", "तो तो तो तो").
  const words = text.toLowerCase().replace(/[.,!?।]/g, " ").split(/\s+/).filter(Boolean);
  if (words.length >= 4) {
    let run = 1;
    for (let i = 1; i < words.length; i++) {
      if (words[i] === words[i - 1]) {
        run += 1;
        if (run >= 4) return true;
      } else {
        run = 1;
      }
    }
  }

  return false;
}
