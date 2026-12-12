// The first open: she sleeps, wakes, and tells one story while the same live cards the app uses build in step with it.
// Voiced by the baked clips w1..w7 in public/audio/intro (backend/scripts/bake_speech.py --intro).
import { useEffect, useRef, useState } from "react";
import { getActiveLang, saveLang, t, type Lang } from "./i18n";
import "./face.css"; // first, so the intro overrides below win however the modules are ordered
import "./intro.css";
import { LiveCard, type Fact, type LivePhase } from "./live";
import type { OrbLevel, OrbState } from "./orb";
import { shortDate, visitTypeMeta } from "./ui";
import { watchForName } from "./wake";

// ms from the wake. `at` = when the line starts, `ms` = the measured length of its clip; re-measure after a re-bake.
const STORY = {
  w1: { at: 900, ms: 5_700 },
  w2: { at: 7_100, ms: 4_000 },
  w3: { at: 11_600, ms: 6_900 },
  w4: { at: 19_000, ms: 2_100 },
  w5: { at: 21_700, ms: 4_500 },
  w6: { at: 26_800, ms: 3_600 },
  w7: { at: 31_900, ms: 2_400 },
};
const ASK_AT = 34_600;
// ms into a line when the card changes. w3 is read off the clip's pauses: the name, the month, the BP.
const CUES: Partial<Record<Beat, number[]>> = { w3: [2_900, 3_500, 4_300], w5: [1_200], w6: [900, 3_000] };

type Line = keyof typeof STORY;
export type Beat = "idle" | "wake" | Line | "ask";
const LINES = Object.keys(STORY) as Line[];
const isLine = (beat: Beat): beat is Line => beat in STORY;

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

const ORB: Record<Beat, OrbState> = {
  idle: "idle", wake: "welcome", w1: "welcome", w2: "speaking", w3: "speaking", w4: "speaking", w5: "speaking", w6: "speaking", w7: "welcome", ask: "idle",
};

/** Calls `wake` when she hears her name, for as long as the idle screen is up. True while she is really listening. A tap always works. */
function useWakeWord(on: boolean, wake: () => void) {
  const [listening, setListening] = useState(false);
  const call = useRef(wake);
  call.current = wake;
  useEffect(() => {
    if (!on) return;
    const stop = watchForName(() => call.current(), setListening);
    return () => { stop(); setListening(false); };
  }, [on]);
  return listening;
}

/** Runs the timeline once she is woken. `skip` jumps to the camera ask. */
export function useIntro(on: boolean) {
  const [beat, setBeat] = useState<Beat>("idle");
  const [muted, setMuted] = useState(false);
  const [run, setRun] = useState(0);
  const timers = useRef<number[]>([]);
  const level = useRef(0) as OrbLevel;
  const stop = () => { timers.current.forEach(clearTimeout); timers.current = []; };

  useEffect(() => {
    if (!on || !run) return;
    setBeat("wake");
    for (const name of LINES) new Audio(`/audio/intro/${name}.mp3`).preload = "auto";
    timers.current = LINES.map((name) => window.setTimeout(() => {
      setBeat(name);
      void playClip(name).then((played) => { if (!played) setMuted(true); });
    }, STORY[name].at));
    timers.current.push(window.setTimeout(() => setBeat("ask"), ASK_AT));
    return () => { stop(); stopClip(); };
  }, [on, run]);

  // Ripples while a line is spoken, standing in for the voice level.
  const talking = on && isLine(beat);
  useEffect(() => {
    if (!talking) return;
    const timer = window.setInterval(() => { level.current = 0.1 + Math.random() * 0.3; }, 160);
    return () => { clearInterval(timer); level.current = 0; };
  }, [talking]);

  const wake = () => { if (!run) setRun(1); };
  const listening = useWakeWord(on && !run, wake);
  // The browser held the sound back: the tap that allows it starts the story again.
  const replay = () => { setMuted(false); setRun(run + 1); };
  const skip = () => { stop(); setBeat("ask"); void playClip("w7"); };
  return { beat, level, orb: ORB[beat], muted, listening, replay, wake, skip };
}

/** A line that writes itself word by word, at the pace of its clip. Every word is in the DOM from the start. */
function Writing({ text, ms }: { text: string; ms: number }) {
  const words = text.split(" ");
  const [at, setAt] = useState(0);
  useEffect(() => {
    // longer words take longer to say
    let before = 0;
    const timers = words.map((word, i) => {
      const timer = window.setTimeout(() => setAt(i), (before / text.length) * ms * 0.92);
      before += word.length + 1;
      return timer;
    });
    return () => timers.forEach(clearTimeout);
  }, []);
  return <h1 className="intro-line">
    {words.map((word, i) => <span key={i} className={i === at ? "intro-word--now" : i > at ? "intro-word--next" : undefined}>{word} </span>)}
  </h1>;
}

/** The practice visit as it stands at this point of the story. */
function storyCard(beat: Line, cue: number): { facts: Fact[]; phase: LivePhase } {
  const line = LINES.indexOf(beat) + 1;
  const reached = (at: number, cues = 1) => line > at || (line === at && cue >= cues);
  const facts: Fact[] = [];
  if (reached(5)) facts.push({ key: "danger", kind: "warn", risk: "danger", label: t("introDangerSign"), detail: t("introDangerAction"), icon: "warning" });
  if (reached(3)) facts.push({ key: "name", kind: "name", label: t("introName"), detail: visitTypeMeta("ANC").label, icon: "home" });
  if (reached(3, 2)) facts.push({ key: "age", kind: "age", label: t("introAge"), icon: "check" });
  if (reached(3, 3)) facts.push({ key: "bp", kind: "reading", label: t("readingBp"), value: "130/85", risk: "ok", icon: "anc" });
  // the ANC visit's national rate, backend/app/data/incentives.json
  if (reached(6)) facts.push({ key: "money", kind: "money", label: t("introMoneyLabel"), value: "300", icon: "check" });
  return { facts, phase: line < 4 ? "orbit" : reached(6, 2) ? "sealed" : "card" };
}

function StoryCard({ beat }: { beat: Line }) {
  const [at, setAt] = useState({ beat, cue: 0 });
  useEffect(() => {
    const timers = (CUES[beat] ?? []).map((ms, i) => window.setTimeout(() => setAt({ beat, cue: i + 1 }), ms));
    return () => timers.forEach(clearTimeout);
  }, [beat]);
  const { facts, phase } = storyCard(beat, at.beat === beat ? at.cue : 0);
  const away = beat === "w7" ? " intro-card--away" : "";
  return <>
    <div className={`intro-card${away}`}>
      <LiveCard facts={facts} phase={phase} date={shortDate(new Date().toLocaleDateString("en-CA"))} visits={[]} onLanded={() => {}}
        orb=".face-orb" linger={1_600} />
    </div>
    <Heard picked={facts.map((fact) => fact.key)} away={away} />
  </>;
}

// The phrases of introHeard, in [brackets], in order, and the card fact each one becomes.
const PICKS = ["name", "age", "bp", "danger"];

/** PC only: the sentence the card was built from, each phrase lighting up with its label as it lands on the card. */
function Heard({ picked, away }: { picked: string[]; away: string }) {
  const tags = t("introHeardTags").split("|");
  let n = -1;
  const parts = t("introHeard").split(/(\[[^\]]+\])/).filter(Boolean).map((part, i) => {
    if (!part.startsWith("[")) return <span key={i}>{part}</span>;
    const key = PICKS[++n];
    const on = picked.includes(key);
    return <span key={i} className={`intro-pick intro-pick--${key}${on ? " intro-pick--on" : ""}`} data-tag={tags[n]}>{part.slice(1, -1)}</span>;
  });
  return <figure className={`intro-heard${away}`} aria-hidden="true">
    <figcaption>{t("introHeardTitle")}</figcaption>
    <blockquote>{parts}</blockquote>
  </figure>;
}

const CAPTION = { w1: "introW1", w2: "introW2", w3: "introW3", w4: "introW4", w5: "introW5", w6: "introW6", w7: "introW7" } as const;

export function IntroStory({ beat, listening, onWake, onCamera }: { beat: Beat; listening: boolean; onWake: () => void; onCamera: () => void }) {
  if (beat === "idle") return <button type="button" className={`text-button intro-hint${listening ? " intro-hint--listening" : ""}`} onClick={onWake}>{t(listening ? "introWakeSay" : "introWake")}</button>;
  if (beat === "w7" || beat === "ask") return <>
    {beat === "w7" && <StoryCard beat={beat} />}
    <div className="intro-say">
      <h1 className="intro-line">{t("introW7")}</h1>
      <button type="button" className="button button--gold" onClick={onCamera}>{t("introCameraButton")}</button>
    </div>
  </>;
  if (!isLine(beat)) return null;
  return <>
    {LINES.indexOf(beat) >= 2 && <StoryCard beat={beat} />}
    <div className="intro-say"><Writing key={`${getActiveLang()}-${beat}`} text={t(CAPTION[beat])} ms={STORY[beat].ms} /></div>
  </>;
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
