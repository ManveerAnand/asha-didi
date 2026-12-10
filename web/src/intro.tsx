// The first open (research/intro-storyboard.md, beats 0-3): a point of light, hello, what she does, the camera ask.
// Captions only: no audio until the owner approves the wording in research/intro-lines.md.
import { useEffect, useRef, useState } from "react";
import { ReadingChips } from "./cards";
import { getActiveLang, saveLang, t, type Lang } from "./i18n";
import "./intro.css";
import type { OrbLevel, OrbState } from "./orb";
import { money, useCountUp } from "./ui";

// ms from first light. Set these to the clips' phrase starts once they are recorded.
const AT = { hello: 2_000, visit: 8_000, danger: 12_000, money: 15_500, pull: 18_500, ask: 20_000 };
export type Beat = "light" | keyof typeof AT;
const WORD_MS = 380;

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
  const level = useRef(0) as OrbLevel;
  const beat: Beat = skipped ? "ask" : timed;
  const talking = on && beat !== "light" && beat !== "pull" && beat !== "ask";

  useEffect(() => {
    if (!on) return;
    const timers = (Object.keys(AT) as (keyof typeof AT)[]).map((name) => window.setTimeout(() => setBeat(name), AT[name]));
    return () => timers.forEach(clearTimeout);
  }, [on]);

  // Ripples while the caption is being written, standing in for the voice level.
  useEffect(() => {
    if (!talking) return;
    const timer = window.setInterval(() => { level.current = 0.15 + Math.random() * 0.45; }, 120);
    return () => { clearInterval(timer); level.current = 0; };
  }, [talking]);

  return { beat, level, orb: ORB[beat], skip: () => setSkipped(true) };
}

/** A line that writes itself word by word; the current word glows. Every word is in the DOM from the start. */
function Writing({ text }: { text: string }) {
  const words = text.split(" ");
  const [at, setAt] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => setAt((i) => i + 1), WORD_MS);
    return () => clearInterval(timer);
  }, []);
  return <h1 className="intro-line">
    {words.map((word, i) => <span key={i} className={i === at ? "intro-word--now" : i > at ? "intro-word--next" : undefined}>{word} </span>)}
  </h1>;
}

function MoneySlip() {
  const amount = useCountUp(1_675, 1_400);
  return <div className="slip slip--money intro-slip">
    <h3>{t("homeEarnedLabel")}</h3>
    <strong className="slip-money num">{money(amount)}</strong>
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
  return <>
    <Writing key={`${lang}-${beat === "pull" ? "money" : beat}`} text={line} />
    {order >= 1 && <div className={`intro-slips${beat === "pull" ? " intro-slips--pull" : ""}`}>
      <div className="slip intro-slip">
        <strong className="slip-name">{t("introVisitName")}</strong>
        <ReadingChips readings={{ bp_sys: 130, bp_dia: 85 }} visitType="ANC" />
      </div>
      {order >= 2 && <div className="slip slip--danger intro-slip">
        <h3>{t("urgencyDangerWord")}</h3>
        <p>{t("introDangerAction")}</p>
      </div>}
      {order >= 3 && <MoneySlip />}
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
