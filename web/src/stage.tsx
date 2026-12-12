// Orb mode: the one place the orb lives. Hold the mic and it grows into the orb on ink; the reply is built as cards.
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { Threads } from "./born";
import type { StoryBeat } from "./cards";
import { t } from "./i18n";
import { flyOrb } from "./intro";
import { LivingOrb, type OrbState } from "./orb";
import { followSpeech, orbLevel } from "./speech-meter";
import "./stage.css";
import { cueAt, cuesOf, sentencesOf } from "./subtitles";
import { Icon } from "./ui";

export type ReplyMode = "voice" | "visual";
export type StageView = "listening" | "thinking" | "speaking" | "cards";

const MODE_KEY = "asha-didi:reply-mode";
export const readReplyMode = (): ReplyMode => { try { return localStorage.getItem(MODE_KEY) === "visual" ? "visual" : "voice"; } catch { return "voice"; } };
export const saveReplyMode = (mode: ReplyMode) => { try { localStorage.setItem(MODE_KEY, mode); } catch { /* storage unavailable */ } };

const HOLD_MS = 400;

/** One button, two gestures: a tap listens in place, a press and hold switches to orb mode (then she just talks). */
export function useHold({ canHold, onTap, onHoldStart, onHoldEnd }: {
  canHold: boolean; onTap: () => void; onHoldStart: () => void; onHoldEnd: () => void;
}) {
  const timer = useRef<number>();
  const held = useRef(false);
  const swallowClick = useRef(false);
  const release = () => {
    window.clearTimeout(timer.current);
    if (!held.current) return;
    held.current = false;
    // The click that follows this pointerup must not toggle listening again.
    swallowClick.current = true;
    window.setTimeout(() => { swallowClick.current = false; }, 50);
    onHoldEnd();
  };
  return {
    onPointerDown: (event: ReactPointerEvent<HTMLButtonElement>) => {
      if (!canHold || event.button !== 0) return;
      // The stage rises over the button; capture keeps the release coming here.
      try { event.currentTarget.setPointerCapture(event.pointerId); } catch { /* synthetic events */ }
      timer.current = window.setTimeout(() => { held.current = true; onHoldStart(); }, HOLD_MS);
    },
    onPointerUp: release,
    onPointerCancel: release,
    onClick: () => { if (!swallowClick.current) onTap(); },
    onContextMenu: (event: { preventDefault: () => void }) => event.preventDefault(),
  };
}

/** Waveform flowing out of both sides of the orb, drawn from the live level. */
export function Wave({ className = "stage-wave" }: { className?: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const element = canvas.current;
    const g = element?.getContext("2d");
    if (!element || !g || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const width = element.width = element.offsetWidth;
    const height = element.height = element.offsetHeight;
    let frame = 0;
    let level = 0;
    const draw = (now: number) => {
      level += (orbLevel.current - level) * 0.2;
      g.clearRect(0, 0, width, height);
      for (const [speed, alpha, scale] of [[1, 0.9, 1], [1.6, 0.45, 0.65]]) {
        g.beginPath();
        for (let x = 0; x <= width; x += 4) {
          const from = Math.abs(x - width / 2) / (width / 2); // 0 at the orb, 1 at the edge
          const y = height / 2 + Math.sin(from * 22 - now * 0.008 * speed) * (3 + level * height * 0.4) * (1 - from) * scale;
          if (x) g.lineTo(x, y); else g.moveTo(x, y);
        }
        g.strokeStyle = `rgba(20, 184, 166, ${alpha})`;
        g.lineWidth = 2;
        g.stroke();
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, []);
  return <canvas ref={canvas} className={className} aria-hidden="true" />;
}

const orbStates: Record<StageView, OrbState> = { listening: "listening", thinking: "thinking", speaking: "speaking", cards: "idle" };

const MIC = '[data-tour="orb"] .mic-face';
const stillMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
// The canvas is about twice the visible sphere.
const orbSize = () => window.matchMedia("(min-width: 1024px)").matches ? 560 : Math.min(420, window.innerWidth);

/** The mic grows into the orb. */
function growFromMic(stage: HTMLElement) {
  const mic = document.querySelector(MIC)?.getBoundingClientRect();
  const wrap = stage.querySelector(".stage-orb-wrap");
  if (!mic?.width || !wrap || stillMotion()) return;
  const at = wrap.getBoundingClientRect(); // a 0x0 box: its position is the orb's centre
  wrap.animate([
    { translate: `${mic.x + mic.width / 2 - at.x}px ${mic.y + mic.height / 2 - at.y}px`, scale: String(mic.width / (orbSize() / 2)) },
    { translate: "0px 0px", scale: "1" },
  ], { duration: 700, easing: "cubic-bezier(0.22, 1, 0.36, 1)" });
}

/** And back: the orb drops into the mic while the ink lifts off the screen behind it. */
function shrinkToMic(stage: HTMLElement) {
  const orb = stage.querySelector(".stage-orb .orb");
  if (!orb || stillMotion()) return;
  flyOrb(orb.getBoundingClientRect(), MIC);
  const veil = document.createElement("div");
  veil.className = "stage-veil";
  document.body.append(veil);
  veil.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 600, easing: "ease-in-out", fill: "forwards" })
    .finished.then(() => veil.remove(), () => veil.remove());
}

// A tap on any of these stays in orb mode; a tap anywhere else leaves it.
const KEEP = "button, a, input, .slip, .card, .fact, .live-paper, .live-visit, .gcard, .stage-dots";

/** Bars that rise and fall with the voice level: hers while she speaks, the mic's while she listens. */
function Ripple() {
  const bars = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const nodes = Array.from(bars.current?.children ?? []) as HTMLElement[];
    if (stillMotion()) return;
    let frame = 0;
    const draw = (now: number) => {
      nodes.forEach((node, i) => { node.style.scale = `1 ${0.25 + Math.min(1, orbLevel.current * 1.6) * (0.55 + 0.45 * Math.sin(now / 110 + i * 1.3)) * 0.75 + 0.05}`; });
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, []);
  return <span ref={bars} className="stage-ripple" aria-hidden="true"><i /><i /><i /><i /><i /></span>;
}

/** The latest words she heard, at most two lines of them. */
const tail = (text: string, max = 70) => text.length <= max ? text : `…${text.slice(text.length - max).replace(/^\S*\s/, "")}`;

/** Her story as a stack of glass cards: the one she is on in front, the earlier ones smaller behind; swipe or tap a dot to go back. */
function Deck({ beats, focus, onFocus, free }: { beats: StoryBeat[]; focus: number; onFocus: (index: number) => void; free: boolean }) {
  const from = useRef<number | null>(null);
  const go = (to: number) => onFocus(Math.min(beats.length - 1, Math.max(0, to)));
  return <>
    <div className="stage-deck" role="group" aria-roledescription="carousel"
      onPointerDown={(event) => { from.current = event.clientX; }}
      onPointerUp={(event) => {
        const start = from.current;
        from.current = null;
        if (free && start !== null && Math.abs(event.clientX - start) > 40) go(focus + (event.clientX < start ? 1 : -1));
      }}>
      {beats.map((beat, index) => <article key={index} className={`gcard gcard--beat${beat.stat ? " gcard--stat" : ""}${index > focus ? " is-after" : index === focus ? " is-front" : ""}`}
        style={{ "--d": index - focus } as CSSProperties} data-icon={beat.icon} aria-hidden={index !== focus}>
        <span className="gcard-icon"><Icon name={beat.icon} size={26} /></span>
        {beat.stat && <strong className="gcard-stat num">{beat.stat}</strong>}
        <h3>{beat.title}</h3>
        {beat.line && <p>{beat.line}</p>}
      </article>)}
    </div>
    {beats.length > 1 && <div className="stage-dots">
      {beats.map((_, index) => <button key={index} type="button" className={index === focus ? "is-on" : undefined} disabled={!free}
        aria-label={t("stageCardAria", { n: index + 1, total: beats.length })} aria-current={index === focus} onClick={() => go(index)} />)}
    </div>}
  </>;
}

export function Stage({ view, heard, caption, speech, story, cards, keepCards, live, ask, footer, hint, handover, mode, onMode, onClose, hold, muted, onMute }: {
  view: StageView; heard: string; caption: string; speech: string; cards: ReactNode[]; footer?: ReactNode;
  /** Her answer about herself: one card for each sentence, dealt in as she says it. */
  story: StoryBeat[];
  /** The live cards take the middle of the stage while a visit is being written; `ask` is the readback question. */
  live?: ReactNode; ask?: string;
  /** While an example plays: what is going on, and after it the prompt for her own turn. */
  hint?: string; handover?: ReactNode;
  /** An opened house's recap stays up while Didi listens for the visit. */
  keepCards?: boolean;
  mode: ReplyMode; onMode: (mode: ReplyMode) => void; onClose: () => void; hold: ReturnType<typeof useHold>;
  /** Muted: she still speaks, but does not listen until the mic is pressed. */
  muted: boolean; onMute: () => void;
}) {
  const stage = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const element = stage.current!;
    growFromMic(element);
    return () => shrinkToMic(element);
  }, []);
  // The release of the hold that opened the stage can click through to it; only a tap that began here leaves.
  // Holding the small orb over her cards moves it away from under the finger, so where the press began decides.
  const pressed = useRef(false);
  const visual = mode === "visual";
  // One clock for the subtitles and the cards: how far through her speech she is (the whole of it once she has finished).
  const [progress, setProgress] = useState(0);
  useEffect(() => {
    if (view !== "speaking") return setProgress(0);
    return followSpeech(speech, (value) => setProgress(Math.round(value * 400) / 400));
  }, [view, speech]);
  const storyKey = story.map((beat) => beat.sentence).join("|"); // the story is rebuilt on every render, its words only when it is a new one
  const cues = useMemo(() => cuesOf(story.length ? story.map((beat) => ({ text: beat.sentence, chars: beat.chars })) : sentencesOf(caption, speech)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [storyKey, caption, speech]);
  const cue = cues[cueAt(cues, progress)];
  const [picked, setPicked] = useState<number | null>(null);
  useEffect(() => setPicked(null), [storyKey, view === "speaking"]);
  const settled = view !== "speaking";
  const showStory = !live && story.length > 0 && (view === "speaking" || view === "cards" || (view === "listening" && !!keepCards));
  const focus = showStory ? (settled ? picked ?? story.length - 1 : Math.min(story.length - 1, cue?.beat ?? 0)) : 0;
  const slips = !showStory && !live && (view === "speaking" || view === "cards" || (view === "listening" && keepCards)) ? cards : [];
  // The orb is big until there is something to read, then it makes room: up on a phone, left on a PC.
  const full = !!live || showStory || slips.length > 0;
  const showFooter = !!footer && (view === "cards" || !!ask);
  const state = muted && view !== "speaking" ? "muted" : view === "cards" ? "ready" : view;
  const words = ask ? <p className="stage-ask">{ask}</p>
    : view === "speaking" ? cue && <p key={`${cue.beat}-${cue.text}`} className="stage-sub">{cue.text}</p>
      : view === "cards" ? !showStory && caption && <p className="stage-note">{caption}</p>
        : heard && <p className="stage-sub stage-sub--heard">{tail(heard)}</p>;
  return <section ref={stage} className={`stage stage--${view}${full ? " stage--full" : ""}${live ? " stage--live" : ""}${showStory ? " stage--story" : ""}`} aria-label={t("desktopVoiceAria")}
    onPointerDown={(event) => { pressed.current = !(event.target as Element).closest(KEEP); }}
    onClick={(event) => { if (pressed.current && !(event.target as Element).closest(KEEP)) onClose(); }}
    // Android's long press lands here, under the held finger, and would cancel the hold.
    onContextMenu={(event) => event.preventDefault()}>
    <div className="stage-toggles">
      <button type="button" className={`stage-toggle${visual ? " is-off" : ""}`} onClick={() => onMode(visual ? "voice" : "visual")}
        aria-label={t(visual ? "soundUnmuteAria" : "soundMuteAria")}><Icon name="speaker" size={22} />{t(visual ? "stageSoundOff" : "stageSoundOn")}</button>
      <button type="button" className={`stage-toggle stage-mic${muted ? " is-off" : ""}`} onClick={onMute}
        aria-label={t(muted ? "micUnmuteAria" : "micMuteToggle")}><Icon name="mic" size={22} />{t(muted ? "stageMicOff" : "stageMicOn")}</button>
    </div>
    <button type="button" className="stage-close icon-button" onClick={onClose} aria-label={t("sheetCloseAria")}><Icon name="close" /></button>
    {live && <Threads orb=".stage-orb" chips=".stage .live--orbit .fact.is-born > .fact-chip" />}
    <div className="stage-orb-wrap">
      {view === "listening" && !full && <Wave />}
      {(live ? true : view === "listening" && !full) && <><i className="stage-ring" /><i className="stage-ring stage-ring--outer" /></>}
      <button type="button" className="stage-orb" {...hold} aria-label={t(view === "listening" ? "voiceListeningAria" : "voiceIdleAria")}>
        <LivingOrb state={orbStates[view]} size={orbSize()} level={orbLevel} />
      </button>
    </div>
    <div className="stage-space" />
    <div className="stage-body">
      <p className={`stage-state stage-state--${state}`} role="status" aria-live="polite">
        {state === "muted" ? <Icon name="micOff" size={18} /> : state === "thinking" ? <span className="stage-think" aria-hidden="true"><i /><i /><i /></span>
          : state === "ready" ? null : <Ripple />}
        <span className={state === "muted" ? "stage-muted" : undefined}>{t(state === "speaking" ? "stageSpeaking" : state === "listening" ? "voiceListening" : state === "thinking" ? "voiceThinking" : state === "muted" ? "micMutedNote" : "stageReady")}</span>
      </p>
      <div className="stage-words">{words}</div>
      {view === "listening" && !full && <p className="stage-hint">{hint ?? t("stageHoldHint")}</p>}
      {showStory && <Deck beats={story} focus={focus} onFocus={setPicked} free={settled} />}
      {live || (slips.length > 0 && <div className="stage-cards">{slips}</div>)}
      {showFooter && <div className="stage-footer">{footer}</div>}
      {handover}
    </div>
  </section>;
}
