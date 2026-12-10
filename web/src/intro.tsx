// The first open (research/intro-storyboard.md, beats 0-3): a point of light, hello, what she does, the camera ask.
// Voiced by the baked clips in public/audio/intro (backend/scripts/bake_speech.py --intro).
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { bornFromOrb } from "./born";
import { getActiveLang, saveLang, t, type Lang } from "./i18n";
import "./intro.css";
import type { OrbLevel, OrbState } from "./orb";
import { Icon, money, useCountUp } from "./ui";

// ms from first light: the hello clip starts at `hello`, the rest are its phrase starts (4.5, 6.7 and 8.3 s in).
const AT = { hello: 2_000, visit: 6_500, danger: 8_700, money: 10_300, pull: 14_000, ask: 15_300 };
export type Beat = "light" | keyof typeof AT;
// how long each caption is spoken
const SPOKEN = { hello: 4_100, visit: 1_900, danger: 1_500, money: 1_700 };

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

const ORB: Record<Beat, { state: OrbState; size: number }> = {
  light: { state: "idle", size: 56 },
  hello: { state: "welcome", size: 300 },
  visit: { state: "speaking", size: 200 },
  danger: { state: "speaking", size: 200 },
  money: { state: "speaking", size: 200 },
  pull: { state: "welcome", size: 260 },
  ask: { state: "idle", size: 220 },
};

/** Runs the timeline. `skip` jumps to the camera ask. */
export function useIntro(on: boolean) {
  const [timed, setBeat] = useState<Beat>("light");
  const [skipped, setSkipped] = useState(false);
  const [muted, setMuted] = useState(false);
  const [run, setRun] = useState(0);
  const level = useRef(0) as OrbLevel;
  const beat: Beat = skipped ? "ask" : timed;
  const talking = on && beat !== "light" && beat !== "pull" && beat !== "ask";

  useEffect(() => {
    if (!on) return;
    const timers = (Object.keys(AT) as (keyof typeof AT)[]).map((name) => window.setTimeout(() => {
      setBeat(name);
      if (name === "hello") void playClip("hello").then((played) => setMuted(!played));
    }, AT[name]));
    return () => { timers.forEach(clearTimeout); stopClip(); };
  }, [on, run]);

  useEffect(() => {
    if (on && beat === "ask") void playClip("camera");
  }, [on, beat]);

  // Ripples while the caption is being written, standing in for the voice level.
  useEffect(() => {
    if (!talking) return;
    const timer = window.setInterval(() => { level.current = 0.15 + Math.random() * 0.45; }, 120);
    return () => { clearInterval(timer); level.current = 0; };
  }, [talking]);

  // The browser held the sound back: the tap that allows it starts her hello again.
  const replay = () => { setMuted(false); setSkipped(false); setBeat("light"); setRun(run + 1); };
  return { beat, level, orb: ORB[beat], muted, replay, skip: () => setSkipped(true) };
}

/** A line that writes itself word by word; the current word glows. Every word is in the DOM from the start. */
function Writing({ text, ms }: { text: string; ms: number }) {
  const words = text.split(" ");
  const [at, setAt] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => setAt((i) => i + 1), ms / words.length);
    return () => clearInterval(timer);
  }, []);
  return <h1 className="intro-line">
    {words.map((word, i) => <span key={i} className={i === at ? "intro-word--now" : i > at ? "intro-word--next" : undefined}>{word} </span>)}
  </h1>;
}

function MoneyChip() {
  const amount = useCountUp(1_675, 1_400);
  return <div ref={bornFromOrb} className="born fact-chip is-money">
    <span><small>{t("homeEarnedLabel")}</small><strong className="intro-money num">{money(amount)}</strong></span>
  </div>;
}

export function IntroWords({ beat, onCamera }: { beat: Beat; onCamera: () => void }) {
  const lang = getActiveLang();
  if (beat === "light") return null;
  if (beat === "ask") return <>
    <h1 className="intro-line">{t("introCameraAsk")}</h1>
    <button type="button" className="button button--gold" onClick={onCamera}>{t("introCameraButton")}</button>
  </>;
  const line = beat === "hello" ? t("introHello") : beat === "visit" ? t("introVisit") : beat === "danger" ? t("introDanger") : t("introMoney");
  const order = ["hello", "visit", "danger", "money", "pull"].indexOf(beat);
  const spoken = beat === "pull" ? "money" : beat;
  return <>
    <Writing key={`${lang}-${spoken}`} text={line} ms={SPOKEN[spoken]} />
    {order >= 1 && <div className={`intro-chips${beat === "pull" ? " intro-chips--pull" : ""}`}>
      <div ref={bornFromOrb} className="born fact-chip"><Icon name="home" size={21} /><span className="write">{t("introVisitName")}</span></div>
      <div ref={bornFromOrb} className="born fact-chip is-reading is-ok" style={{ "--wait": "220ms" } as CSSProperties}>
        <small>{t("readingBp")}</small><b className="roll">130/85</b><em>{t("readingNormal")}</em>
      </div>
      {order >= 2 && <div ref={bornFromOrb} className="born fact-chip is-danger intro-wide">
        <Icon name="warning" size={28} /><span>{t("urgencyDangerWord")}<small>{t("introDangerAction")}</small></span>
      </div>}
      {order >= 3 && <MoneyChip />}
    </div>}
  </>;
}

const SHORT: Record<Lang, string> = { en: "EN", hinglish: "Hinglish", hi: "हिं" };

export function LangSwitch({ onChange }: { onChange: () => void }) {
  return <div className="lang-switch" role="group" aria-label={t("langSectionTitle")}>
    {(Object.keys(SHORT) as Lang[]).map((code) => <button key={code} type="button" aria-pressed={getActiveLang() === code}
      onClick={() => { saveLang(code); onChange(); }}>{SHORT[code]}</button>)}
  </div>;
}

// "मेरा नाम रवि है" -> "रवि". Whole words only, so a name that contains one of these is left alone.
const FILLERS = new Set(["मेरा", "नाम", "है", "मैं", "हूँ", "हूं", "जी", "my", "name", "is", "i", "am", "i'm", "mera", "naam", "hai", "main", "hoon", "ji"]);
export const spokenName = (heard: string) =>
  heard.replace(/[।.,!?]/g, " ").split(/\s+/).filter((word) => word && !FILLERS.has(word.toLowerCase())).slice(0, 3).join(" ");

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
