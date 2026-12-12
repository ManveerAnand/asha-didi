// The first open: she sleeps, wakes, and tells one story while the same live cards the app uses build in step with it.
// Voiced by the baked clips w1..w7 in public/audio/intro (backend/scripts/bake_speech.py --intro).
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { AboutBody } from "./cards";
import { displaySpoken, getActiveLang, saveLang, t, type Lang } from "./i18n";
import "./face.css"; // first, so the intro overrides below win however the modules are ordered
import "./intro.css";
import { LiveCard, type Fact, type LivePhase } from "./live";
import type { OrbLevel, OrbState } from "./orb";
import { aboutAnswer, aboutTopic, greeting, isShow, isStart, noAnswer, type Spoken } from "./nlu/about";
import { hearMic, orbLevel } from "./speech-meter";
import { shortDate, visitTypeMeta } from "./ui";
import { cancelSpeech, listenOnce, speak, stopListening } from "./voice";
import { afterName, watchForName } from "./wake";
import { diag } from "./voice/debug";

// ms the measured length of each story clip; re-measure after a re-bake. The story plays only when someone asks to see how she works.
const STORY = {
  w1: { ms: 5_700 },
  w2: { ms: 4_000 },
  w3: { ms: 6_900 },
  w4: { ms: 2_100 },
  w5: { ms: 4_500 },
  w6: { ms: 3_600 },
  w7: { ms: 2_400 },
};
// ms into a line when the card changes. w3 is read off the clip's pauses: the name, the month, the BP.
const CUES: Partial<Record<Beat, number[]>> = { w3: [2_900, 3_500, 4_300], w5: [1_200], w6: [900, 3_000] };
const SKIP_WINDOW_MS = 3_000;
const SILENCES_BEFORE_REST = 2;

type Line = keyof typeof STORY;
/** idle: asleep. awake: she greets, listens and answers. w1..w7: the story. */
export type Beat = "idle" | "awake" | Line;
const LINES = Object.keys(STORY) as Line[];
export const isLine = (beat: Beat): beat is Line => beat in STORY;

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
export type Saying = { text: string; card?: { topic: string; points: string[] } };

const ORB: Record<Beat, OrbState> = { idle: "idle", awake: "welcome", w1: "welcome", w2: "speaking", w3: "speaking", w4: "speaking", w5: "speaking", w6: "speaking", w7: "welcome" };
const PHASE_ORB: Record<Phase, OrbState> = { quiet: "welcome", listening: "listening", thinking: "thinking", speaking: "speaking" };
const wait = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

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
 * the story (only when asked), her own about lines, the server's conversation, and offline a plain "I cannot say yet".
 */
export function useIntro(on: boolean, onCamera: () => void) {
  const [beat, setBeat] = useState<Beat>("idle");
  const [said, setSaid] = useState<Saying | null>(null);
  const [hearing, setHearing] = useState("");
  const [phase, setPhase] = useState<Phase>("quiet");
  const [muted, setMuted] = useState(false);
  const [chip, setChip] = useState(false);
  const turn = useRef(0); // a newer turn drops the one still running
  const chipTimer = useRef<number>();
  const server = useRef<string | null>(null);
  const level = useRef(0) as OrbLevel;
  const goCamera = useRef(onCamera);
  goCamera.current = onCamera;

  const halt = () => { turn.current++; stopClip(); stopListening(); cancelSpeech(); };
  useEffect(() => { if (on) return halt; }, [on]);

  async function say(mine: number, line: { text: string; speech: string }, clipName?: string, card?: Saying["card"]) {
    setSaid({ text: displaySpoken(line), card });
    setPhase("speaking");
    if (clipName) { if (!await playClip(clipName)) setMuted(true); }
    else await speak(line.speech).catch(() => {});
    if (mine === turn.current) setPhase("quiet");
  }
  const sayBaked = (mine: number, { line, clip: name }: Spoken, card?: Saying["card"]) => say(mine, line, name, card);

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

  async function story(mine: number) {
    setSaid(null);
    for (const name of LINES) {
      if (mine !== turn.current) return;
      setBeat(name);
      if (!await playClip(name)) setMuted(true);
      await wait(350);
    }
  }

  const rest = () => { halt(); setBeat("idle"); setSaid(null); setPhase("quiet"); setHearing(""); setChip(false); };

  /** One thing she heard: what she does about it, and whether the visit goes on. */
  async function handle(text: string, mine: number, first: boolean): Promise<"on" | "rest" | "camera"> {
    const topic = aboutTopic(text);
    diag("intro:heard", { text: text.slice(0, 80), topic: topic ?? "-", first });
    if (topic === "sleep") return "rest";
    if (isShow(text)) {
      await story(mine);
      if (mine === turn.current) { setBeat("awake"); setSaid({ text: t("introW7") }); } // w7 has just been told
      return "on";
    }
    if (!first && isStart(text)) return "camera";
    if (topic) {
      const answer = aboutAnswer(topic);
      await sayBaked(mine, answer, answer.card && { topic, points: answer.card.points });
      return "on";
    }
    setPhase("thinking");
    try {
      if (!navigator.onLine) throw new Error("offline");
      const reply = await api.converse(server.current, text, "home");
      if (mine !== turn.current) return "on";
      server.current = reply.session_id;
      if (reply.actions.some((action) => action.type === "sleep")) return "rest";
      const card = reply.actions.find((action) => action.type === "show_about");
      if (!reply.silent && reply.reply.speech.trim()) {
        await say(mine, reply.reply, undefined, card?.type === "show_about" ? { topic: card.topic, points: card.points } : undefined);
      }
    } catch {
      if (mine === turn.current) await sayBaked(mine, noAnswer());
    }
    return "on";
  }

  /** She is awake: the greeting (or `first`, the rest of the sentence that woke her), then listen, answer, listen. */
  async function session(first?: string, opening?: { text: string; clip: string }) {
    halt();
    const mine = turn.current;
    setBeat("awake");
    setSaid(null);
    if (!first) {
      if (opening) await say(mine, { text: opening.text, speech: opening.text }, opening.clip);
      else await sayBaked(mine, greeting());
    }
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
  const talking = on && (phase === "speaking" || isLine(beat));
  useEffect(() => {
    if (!talking) return;
    const timer = window.setInterval(() => { level.current = 0.1 + Math.random() * 0.3; }, 160);
    return () => { clearInterval(timer); level.current = 0; };
  }, [talking]);

  // The rest of the sentence that woke her ("Hello Asha Didi, shall we begin?") is her first turn; a bare name is only a greeting.
  const wake = (heard = "") => {
    const after = afterName(heard);
    if (beat === "idle") void session(after.split(/\s+/).length >= 2 ? after : undefined);
  };
  const listening = useWakeWord(on && beat === "idle", wake);
  // The browser held the sound back: the tap that allows it greets her again.
  const replay = () => { setMuted(false); void session(); };
  // Taps by accident are common: the first only offers to skip the story, the second within the window skips it.
  const tap = () => {
    if (beat === "idle") return wake();
    if (!isLine(beat)) return;
    if (!chip) {
      setChip(true);
      window.clearTimeout(chipTimer.current);
      chipTimer.current = window.setTimeout(() => setChip(false), SKIP_WINDOW_MS);
      return;
    }
    window.clearTimeout(chipTimer.current);
    setChip(false);
    void session(undefined, { text: t("introW7"), clip: "w7" });
  };
  const orb = beat === "awake" ? PHASE_ORB[phase] : ORB[beat];
  return { beat, said, hearing, phase, level, orb, muted, listening, chip, replay, wake, tap };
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

export function IntroStory({ opening, onCamera }: { opening: ReturnType<typeof useIntro>; onCamera: () => void }) {
  const { beat, said, hearing, phase, listening, chip } = opening;
  const camera = <button type="button" className="button button--gold" onClick={onCamera}>{t("introCameraButton")}</button>;
  if (beat === "idle") return <>
    <button type="button" className={`text-button intro-hint${listening ? " intro-hint--listening" : ""}`} onClick={() => opening.wake()}>{t(listening ? "introWakeSay" : "introWake")}</button>
    <div className="intro-say">{camera}</div>
  </>;
  if (beat === "awake") return <div className="intro-say intro-say--awake">
    {said?.card && <div className="slip about-slip"><AboutBody topic={said.card.topic} points={said.card.points} /></div>}
    {said && <h1 className="intro-line" aria-live="polite">{said.text}</h1>}
    <p className="intro-hearing" aria-live="polite">{phase === "listening" ? hearing || t("voiceListening") : ""}</p>
    {camera}
  </div>;
  return <>
    {chip && <p className="intro-chip" role="status">{t("introSkipChip")}</p>}
    {beat === "w7" ? <>
      <StoryCard beat={beat} />
      <div className="intro-say"><h1 className="intro-line">{t("introW7")}</h1></div>
    </> : <>
      {LINES.indexOf(beat) >= 2 && <StoryCard beat={beat} />}
      <div className="intro-say"><Writing key={`${getActiveLang()}-${beat}`} text={t(CAPTION[beat])} ms={STORY[beat].ms} /></div>
    </>}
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
