import { LivingOrb, type OrbState } from "./orb";
import { orbLevel } from "./speech-meter";
import { Icon } from "./ui";

export type VoicePhase = "idle" | "listening" | "speaking" | "transcribing";

const states: Record<VoicePhase, OrbState> = { idle: "morphToMic", listening: "listening", transcribing: "thinking", speaking: "speaking" };

/** The docked mic: the living orb in its cheap mode. */
export function VoiceOrb({ phase, offline }: { phase: VoicePhase; offline: boolean }) {
  return <span className="voice-orb" aria-hidden="true">
    <LivingOrb state={states[phase]} size={144} cheap level={orbLevel}>
      <Icon name={phase === "listening" ? "stop" : phase === "speaking" ? "speaker" : offline ? "offline" : "mic"} size={28} />
    </LivingOrb>
  </span>;
}
