// Before sign-in she sleeps until a tap or her name. A device that knows someone gets one greeting and then listens (greet-N);
// a device that has never signed anyone in, a page reload on the website, or "dikhao aap kya karti ho" gets the story: voiced cards that build as she speaks (w1..w7).
// Both are baked clips in public/audio/intro (backend/scripts/bake_speech.py --about, --intro). The camera is the next step.
import { useEffect, useRef, useState } from "react";
import { displaySpoken, getActiveLang, saveLang, t, type Lang } from "./i18n";
import "./face.css"; // first, so the intro overrides below win however the modules are ordered
import "./intro.css";
import { LiveCard, type Fact, type LivePhase } from "./live";
import type { OrbLevel, OrbState } from "./orb";
import { aboutTopic, greeting, isShow, isStart, noAnswer, wantsStart, type Spoken } from "./nlu/about";
import { hearMic, orbLevel } from "./speech-meter";
import { cancelSpeech, listenOnce, speak, stopListening } from "./voice";
import { afterName, watchForName } from "./wake";
import { diag } from "./voice/debug";
import { Icon, shortDate, visitTypeMeta } from "./ui";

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
export function useIntro(on: boolean, onCamera: () => void, onStory: () => void) {
  const [beat, setBeat] = useState<Beat>("idle");
  const [said, setSaid] = useState<Saying | null>(null);
  const [hearing, setHearing] = useState("");
  const [phase, setPhase] = useState<Phase>("quiet");
  const [muted, setMuted] = useState(false);
  const turn = useRef(0); // a newer turn drops the one still running
  const level = useRef(0) as OrbLevel;
  const goCamera = useRef(onCamera);
  goCamera.current = onCamera;
  const goStory = useRef(onStory);
  goStory.current = onStory;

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
  async function handle(text: string, mine: number, first: boolean): Promise<"on" | "rest" | "camera" | "story"> {
    const topic = aboutTopic(text);
    diag("intro:heard", { text: text.slice(0, 80), topic: topic ?? "-", first });
    if (topic === "sleep") return "rest";
    if (isShow(text)) return "story";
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
      if (outcome === "story") { halt(); return goStory.current(); }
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
    if (beat === "idle") void session(wantsStart(after) || isShow(after) || aboutTopic(after) === "sleep" ? after : undefined);
  };
  const listening = useWakeWord(on && beat === "idle", wake);
  // The browser held the sound back: the tap that allows it greets her again.
  const replay = () => { setMuted(false); void session(); };
  const tap = () => { if (beat === "idle") wake(); };
  const orb = beat === "awake" ? PHASE_ORB[phase] : ORB[beat];
  const scene = beat === "idle" ? "asleep" : "awake";
  return { beat, said, hearing, phase, level, orb, muted, listening, replay, wake, tap, scene };
}

// The story: ms from the wake. `at` = when the line starts, `ms` = the measured length of its clip; re-measure after a re-bake.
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
const CUES: Partial<Record<StoryBeat, number[]>> = { w3: [2_900, 3_500, 4_300], w5: [1_200], w6: [900, 3_000] };

type Line = keyof typeof STORY;
export type StoryBeat = "idle" | "wake" | Line | "ask";
const LINES = Object.keys(STORY) as Line[];
const isLine = (beat: StoryBeat): beat is Line => beat in STORY;
const STORY_ORB: Record<StoryBeat, OrbState> = {
  idle: "idle", wake: "welcome", w1: "welcome", w2: "speaking", w3: "speaking", w4: "speaking", w5: "speaking", w6: "speaking", w7: "welcome", ask: "idle",
};

/** The first-run story, run once she is woken (or at once, with `now`: she was asked to show it). `skip` jumps to the camera ask. */
export function useStory(on: boolean, now = false) {
  const [beat, setBeat] = useState<StoryBeat>("idle");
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
  useEffect(() => { if (on && now) wake(); }, [on, now]);
  const listening = useWakeWord(on && !run && !now, () => wake());
  // The browser held the sound back: the tap that allows it starts the story again.
  const replay = () => { setMuted(false); setRun(run + 1); };
  const skip = () => { stop(); setBeat("ask"); void playClip("w7"); };
  const scene = beat === "idle" ? "asleep" : beat === "wake" || beat === "w1" ? "" : beat === "w7" || beat === "ask" ? "end" : "stage";
  return { beat, level, orb: STORY_ORB[beat], phase: "quiet" as const, muted, listening, replay, wake, tap: wake, skip, scene };
}

/** Under the sleeping orb: wake her by a tap or by voice. It breathes with her; the words to say are in her colour. */
function WakeHint({ listening, onWake }: { listening: boolean; onWake: () => void }) {
  const [before, say = "", after = ""] = t("introWakeHint").split(/[“”"]/);
  return <button type="button" className={`intro-hint${listening ? " intro-hint--listening" : ""}`} onClick={onWake}>
    {before}{say && <em className="intro-hint-say">{say}</em>}{after}
  </button>;
}

/** The known device: one greeting, then she listens. */
export function IntroStory({ opening, onCamera }: { opening: ReturnType<typeof useIntro>; onCamera: () => void }) {
  const { beat, said, hearing, phase, listening } = opening;
  const camera = <button type="button" className="button button--gold" onClick={onCamera}>{t("introCameraButton")}</button>;
  if (beat === "idle") return <>
    <WakeHint listening={listening} onWake={() => opening.wake()} />
    <div className="intro-say">{camera}</div>
  </>;
  return <div className="intro-say intro-say--awake">
    {said && <h1 className="intro-line" aria-live="polite">{said.text}</h1>}
    <p className="intro-hearing" aria-live="polite">{phase === "listening" ? hearing || t("voiceListening") : ""}</p>
    {camera}
  </div>;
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

/** The new device: the voiced story with its live cards. Skip stays on screen until the camera ask, which ends it. */
export function StoryScene({ opening, onCamera }: { opening: ReturnType<typeof useStory>; onCamera: () => void }) {
  const { beat, listening } = opening;
  if (beat === "idle") return <WakeHint listening={listening} onWake={opening.wake} />;
  if (beat === "w7" || beat === "ask") return <>
    {beat === "w7" && <StoryCard beat={beat} />}
    <div className="intro-say">
      <h1 className="intro-line">{t("introW7")}</h1>
      <button type="button" className="button button--gold" onClick={onCamera}>{t("introCameraButton")}</button>
    </div>
  </>;
  const skip = <button type="button" className="intro-skip" aria-label={t("introSkipAria")} onClick={opening.skip}>{t("introSkip")}<Icon name="arrow" size={18} /></button>;
  if (!isLine(beat)) return skip;
  return <>
    {skip}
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
