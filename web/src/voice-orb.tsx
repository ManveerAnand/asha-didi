import { useEffect, useRef } from "react";
import { Icon } from "./ui";

export type VoicePhase = "idle" | "listening" | "speaking" | "transcribing";

export function VoiceOrb({ phase, offline }: { phase: VoicePhase; offline: boolean }) {
  const orb = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const element = orb.current;
    if (phase !== "listening" || !element || !navigator.mediaDevices?.getUserMedia || !window.AudioContext
      || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    let stream: MediaStream | undefined;
    let context: AudioContext | undefined;
    let permission: PermissionStatus | undefined;
    let frame = 0;
    let closed = false;
    let opening = false;

    async function connect() {
      if (closed || opening || permission?.state !== "granted") return;
      opening = true;
      try {
        const input = await navigator.mediaDevices.getUserMedia({ audio: true });
        if (closed) {
          input.getTracks().forEach((track) => track.stop());
          return;
        }
        stream = input;
        const audio = new AudioContext();
        context = audio;
        const analyser = audio.createAnalyser();
        analyser.fftSize = 512;
        audio.createMediaStreamSource(input).connect(analyser);
        await audio.resume();
        if (closed || audio.state !== "running") return;
        const samples = new Float32Array(analyser.fftSize);
        let level = 0;
        element!.dataset.meter = "live";
        const draw = () => {
          analyser.getFloatTimeDomainData(samples);
          let energy = 0;
          for (const sample of samples) energy += sample * sample;
          const target = Math.min(Math.sqrt(energy / samples.length) * 7, 1);
          level += (target - level) * 0.32;
          element!.style.setProperty("--mic-scale", String(1 + level * 0.26));
          if (!closed) frame = requestAnimationFrame(draw);
        };
        draw();
      } catch {
        stream?.getTracks().forEach((track) => track.stop());
        void context?.close().catch(() => {});
      }
    }

    void navigator.permissions?.query({ name: "microphone" as PermissionName }).then((status) => {
      if (closed) return;
      permission = status;
      permission.addEventListener("change", connect);
      void connect();
    }).catch(() => {});

    return () => {
      closed = true;
      cancelAnimationFrame(frame);
      permission?.removeEventListener("change", connect);
      stream?.getTracks().forEach((track) => track.stop());
      if (context?.state !== "closed") void context?.close().catch(() => {});
      delete element.dataset.meter;
      element.style.removeProperty("--mic-scale");
    };
  }, [phase]);
  return <span ref={orb} className="voice-orb" aria-hidden="true">
    <span className="voice-orb-ring" />
    <span className="voice-orb-ring voice-orb-ring--outer" />
    <span className="voice-orb-core">
      <Icon name={phase === "listening" ? "stop" : phase === "speaking" ? "speaker" : offline ? "offline" : "mic"} size={30} />
    </span>
  </span>;
}
