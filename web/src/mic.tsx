import { Icon } from "./ui";

export type VoicePhase = "idle" | "listening" | "speaking" | "transcribing";

/** The UI-mode mic: a plain bold button. Holding it opens orb mode (stage.tsx), the only place the orb lives. */
export function MicFace({ phase, offline, size = 38 }: { phase: VoicePhase; offline: boolean; size?: number }) {
  return <span className="mic-face" aria-hidden="true">
    <Icon name={phase === "listening" ? "stop" : phase === "speaking" ? "speaker" : offline ? "offline" : "mic"} size={size} />
  </span>;
}
