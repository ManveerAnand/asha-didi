// The first open: she sleeps until her name, greets once and listens. No self-presentation here; the camera is the next step.
// Voiced by the baked clips greet-N in public/audio/intro (backend/scripts/bake_speech.py --about).
import { useEffect, useRef, useState } from "react";
import { displaySpoken, getActiveLang, saveLang, t, type Lang } from "./i18n";
import "./face.css"; // first, so the intro overrides below win however the modules are ordered
import "./intro.css";
import type { OrbLevel, OrbState } from "./orb";
import { aboutTopic, greeting, isStart, noAnswer, wantsStart, type Spoken } from "./nlu/about";
import { hearMic, orbLevel } from "./speech-meter";
import { cancelSpeech, listenOnce, speak, stopListening } from "./voice";
import { afterName, watchForName } from "./wake";
import { diag } from "./voice/debug";

const SILENCES_BEFORE_REST = 2;

/** idle: asleep. awake: she greets, listens and answers. */
export type Beat = "idle" | "awake";

let clip: HTMLAudioElement | undefined;
export const stopClip = () => clip?.pause();
/** Plays a baked line and resolves when it is over; false when the browser refuses to autoplay it. */
export function playClip(name: string): Promise<boolean> {
  stopClip();
  const audio = clip = new Audio(`/audio/intro/${name}.mp3`);
  return new Promise((done) => {
    audio.onended = audio.onpause = audio.onerror = () => done(true);
    audio.play().catch((error: Error) => done(error.name !== "NotAllowedError"));
  });
}

type Phase = "quiet" | "listening" | "thinking" | "speaking";
export type Saying = { text: string };

const ORB: Record<Beat, OrbState> = { idle: "idle", awake: "welcome" };
const PHASE_ORB: Record<Phase, OrbState> = { quiet: "welcome", listening: "listening", thinking: "thinking", speaking: "speaking" };
/** Calls `wake` with what she heard when she hears her name, for as long as `on`. True while she is really listening. A tap always works. */
export function useWakeWord(on: boolean, wake: (heard: string) => void) {
  const [listening, setListening] = useState(false);
  const call = useRef(wake);
  call.current = wake;
  useEffect(() => {
    if (!on) return;
    const stop = watchForName((heard) => call.current(heard), setListening);
    return () => { stop(); setListening(false); };
  }, [on]);
  return listening;
}

/**
 * Before sign-in she sleeps until her name or a tap, greets once, and then listens. What she hears goes to: rest, the camera,
 * or a plain "I cannot say yet, let me know you first". Everything about the work is in the app, after the face.
 */
export function useIntro(on: boolean, onCamera: () => void) {
  const [beat, setBeat] = useState<Beat>("idle");
  const [said, setSaid] = useState<Saying | null>(null);
  const [hearing, setHearing] = useState("");
  const [phase, setPhase] = useState<Phase>("quiet");
  const [muted, setMuted] = useState(false);
  const turn = useRef(0); // a newer turn drops the one still running
  const level = useRef(0) as OrbLevel;
  const goCamera = useRef(onCamera);
  goCamera.current = onCamera;

  const halt = () => { turn.current++; stopClip(); stopListening(); cancelSpeech(); };
  useEffect(() => { if (on) return halt; }, [on]);

  async function say(mine: number, { line, clip: name }: Spoken) {
    setSaid({ text: displaySpoken(line) });
    setPhase("speaking");
    if (!await playClip(name)) setMuted(true);
    if (mine === turn.current) setPhase("quiet");
  }

  async function listen(mine: number) {
    setPhase("listening");
    setHearing("");
    try {
      // the speech engine's own notice is not her words
      return await listenOnce({ onPartial: (text) => setHearing(text.startsWith("आवाज़ पहचान") ? "" : text), onLevel: hearMic });
    } catch {
      return ""; // no mic or nothing heard
    } finally {
      setHearing("");
      orbLevel.current = 0;
      if (mine === turn.current) setPhase("quiet");
    }
  }

  const rest = () => { halt(); setBeat("idle"); setSaid(null); setPhase("quiet"); setHearing(""); };

  /** One thing she heard: what she does about it, and whether the visit goes on. `first` is the rest of the sentence that woke her. */
  async function handle(text: string, mine: number, first: boolean): Promise<"on" | "rest" | "camera"> {
    const topic = aboutTopic(text);
    diag("intro:heard", { text: text.slice(0, 80), topic: topic ?? "-", first });
    if (topic === "sleep") return "rest";
    if (first || isStart(text)) return "camera";
    await say(mine, noAnswer());
    return "on";
  }

  /** She is awake: the greeting (unless the wake sentence already asked for something), then listen, answer, listen. */
  async function session(first?: string) {
    halt();
    const mine = turn.current;
    setBeat("awake");
    setSaid(null);
    if (!first) await say(mine, greeting());
    let heard = first;
    let silences = 0;
    while (mine === turn.current) {
      heard ??= await listen(mine);
      if (mine !== turn.current) return;
      if (!heard.trim()) {
        heard = undefined;
        if (++silences >= SILENCES_BEFORE_REST) return rest();
        continue;
      }
      silences = 0;
      const outcome = await handle(heard.trim(), mine, heard === first);
      heard = undefined;
      first = undefined;
      if (mine !== turn.current) return;
      if (outcome === "rest") return rest();
      if (outcome === "camera") { halt(); return goCamera.current(); }
    }
  }

  // Ripples while a line is spoken, standing in for the voice level.
  const talking = on && phase === "speaking";
  useEffect(() => {
    if (!talking) return;
    const timer = window.setInterval(() => { level.current = 0.1 + Math.random() * 0.3; }, 160);
    return () => { clearInterval(timer); level.current = 0; };
  }, [talking]);

  // "Hello Asha Didi, shall we begin?" goes straight on; a bare name, or anything else after it, is only a greeting.
  const wake = (heard = "") => {
    const after = afterName(heard);
    if (beat === "idle") void session(wantsStart(after) || aboutTopic(after) === "sleep" ? after : undefined);
  };
  const listening = useWakeWord(on && beat === "idle", wake);
  // The browser held the sound back: the tap that allows it greets her again.
  const replay = () => { setMuted(false); void session(); };
  const tap = () => { if (beat === "idle") wake(); };
  const orb = beat === "awake" ? PHASE_ORB[phase] : ORB[beat];
  return { beat, said, hearing, phase, level, orb, muted, listening, replay, wake, tap };
}

export function IntroStory({ opening, onCamera }: { opening: ReturnType<typeof useIntro>; onCamera: () => void }) {
  const { beat, said, hearing, phase, listening } = opening;
  const camera = <button type="button" className="button button--gold" onClick={onCamera}>{t("introCameraButton")}</button>;
  if (beat === "idle") return <>
    <button type="button" className={`text-button intro-hint${listening ? " intro-hint--listening" : ""}`} onClick={() => opening.wake()}>{t(listening ? "introWakeSay" : "introWake")}</button>
    <div className="intro-say">{camera}</div>
  </>;
  return <div className="intro-say intro-say--awake">
    {said && <h1 className="intro-line" aria-live="polite">{said.text}</h1>}
    <p className="intro-hearing" aria-live="polite">{phase === "listening" ? hearing || t("voiceListening") : ""}</p>
    {camera}
  </div>;
}

const SHORT: Record<Lang, string> = { en: "EN", hinglish: "Hinglish", hi: "हिं" };

export function LangSwitch({ onChange }: { onChange: () => void }) {
  return <div className="lang-switch" role="group" aria-label={t("langSectionTitle")}>
    {(Object.keys(SHORT) as Lang[]).map((code) => <button key={code} type="button" aria-pressed={getActiveLang() === code}
      onClick={() => { saveLang(code); onChange(); }}>{SHORT[code]}</button>)}
  </div>;
}

/** The orb leaves the intro and drops into the app's mic (or the Supervisor header) with a squash and settle. */
export function flyOrb(from: DOMRect, target: string) {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const orb = document.createElement("div");
  const size = from.width / 2; // the sphere is about half the canvas
  orb.className = "orb-flight";
  Object.assign(orb.style, { left: `${from.x + size / 2}px`, top: `${from.y + size / 2}px`, width: `${size}px`, height: `${size}px` });
  document.body.append(orb);
  const started = performance.now();
  const seek = () => {
    const to = document.querySelector(target)?.getBoundingClientRect();
    if (!to?.width) {
      if (performance.now() - started < 3_000) requestAnimationFrame(seek);
      else orb.remove();
      return;
    }
    const move = `translate(${to.x + to.width / 2 - from.x - from.width / 2}px, ${to.y + to.height / 2 - from.y - from.height / 2}px)`;
    const scale = Math.min(to.width, to.height) / size;
    const landing = orb.animate([
      { transform: "none" },
      { transform: `${move} scale(${scale * 1.2}, ${scale * 0.8})`, offset: 0.78 },
      { transform: `${move} scale(${scale * 0.93}, ${scale * 1.07})`, boxShadow: "0 0 48px 18px rgba(245, 158, 11, 0.55)", offset: 0.9 },
      { transform: `${move} scale(${scale})`, opacity: 0 },
    ], { duration: 850, easing: "cubic-bezier(0.22, 1, 0.36, 1)", fill: "forwards" });
    landing.finished.then(() => orb.remove(), () => orb.remove());
  };
  requestAnimationFrame(seek);
}
