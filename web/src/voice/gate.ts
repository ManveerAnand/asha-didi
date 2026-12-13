// Near-voice gate for the duplex mic. Sarvam's VAD never ends an utterance while faint chatter is audible behind the
// speaker, so frames that are not a near voice go up as zeros (same timing, silence for the VAD, nothing for it to hear).
// Constants measured against live Sarvam with web/qa/gate_probe.py (results in DUPLEX_NOTES.md): chatter alone opens nothing, a speaker louder than
// roughly 1.5x the chatter gets a correct final, steady hiss and fan hum are below MIN or below the learned floor.
export const GATE = {
  MIN: 0.004, // about -48 dBFS: below this it is room hiss whatever the floor says
  FLOOR_K: 2.2, // a frame must beat the idle-learned floor by this much (3x also zeroed a speaker 2.2x above chatter)
  PEAK_K: 0.5, // ...and half the recent peak of what already passed, so chatter under half the voice stays out
  PEAK_DECAY: 0.99, // per 20 ms frame: the peak halves in about 1.4 s, so a quieter next sentence still opens
  HANGOVER: 15, // frames (300 ms) that pass after a loud one, for word tails and soft consonants
  RUN: 3, // loud frames in a row before a closed gate opens: a lone chatter peak never reaches Sarvam
  LOOKAHEAD: 6, // frames (120 ms) held back so the first syllable, including the RUN, is sent with the opening
} as const;

export class NearVoiceGate {
  private peak = 0;
  private hang = 0;
  private run = 0;
  private queue: { pcm: Int16Array; pass: boolean }[] = [];

  reset(): void {
    this.peak = this.hang = this.run = 0;
    this.queue = [];
  }

  /** Takes one 20 ms frame (and its RMS, 0..1) and returns the frame to send now: LOOKAHEAD frames late, real or zeros. */
  push(pcm: Int16Array, rms: number, floor: number): Int16Array | undefined {
    const item = { pcm, pass: false };
    this.queue.push(item);
    const loud = rms > Math.max(GATE.MIN, GATE.FLOOR_K * floor, GATE.PEAK_K * this.peak);
    this.run = loud ? this.run + 1 : 0;
    if (loud && (this.run >= GATE.RUN || this.hang > 0)) {
      this.peak = Math.max(rms, this.peak * GATE.PEAK_DECAY);
      this.hang = GATE.HANGOVER;
      for (const queued of this.queue) queued.pass = true; // the queue is exactly the last LOOKAHEAD frames plus this one
    } else {
      this.peak *= GATE.PEAK_DECAY;
      if (this.hang > 0) { this.hang -= 1; item.pass = true; }
    }
    if (this.queue.length <= GATE.LOOKAHEAD) return undefined;
    const out = this.queue.shift()!;
    return out.pass ? out.pcm : new Int16Array(out.pcm.length);
  }
}
