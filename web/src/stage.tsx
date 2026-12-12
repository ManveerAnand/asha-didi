// Orb mode: the one place the orb lives. Hold the mic and it grows into the orb on ink; the reply is built as cards.
import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { Threads } from "./born";
import { t } from "./i18n";
import { flyOrb } from "./intro";
import { LivingOrb, type OrbState } from "./orb";
import { followSpeech, orbLevel } from "./speech-meter";
import { Icon } from "./ui";

export type ReplyMode = "voice" | "visual";
export type StageView = "listening" | "thinking" | "speaking" | "cards";

const MODE_KEY = "asha-didi:reply-mode";
export const readReplyMode = (): ReplyMode => { try { return localStorage.getItem(MODE_KEY) === "visual" ? "visual" : "voice"; } catch { return "voice"; } };
export const saveReplyMode = (mode: ReplyMode) => { try { localStorage.setItem(MODE_KEY, mode); } catch { /* storage unavailable */ } };

const HOLD_MS = 250;
// A press let go this soon after the hold began is a tap: too short to have said anything.
const SHORT_HOLD_MS = 700;

/** One button, two gestures: a tap toggles listening, a press and hold is push-to-talk. */
export function useHold({ canHold, onTap, onHoldStart, onHoldEnd, onShortHold }: {
  canHold: boolean; onTap: () => void; onHoldStart: () => void; onHoldEnd: () => void; onShortHold: () => void;
}) {
  const timer = useRef<number>();
  const held = useRef(false);
  const heldAt = useRef(0);
  const swallowClick = useRef(false);
  // The event's own timestamp is when the finger lifted, even if the first orb's shader kept the main thread busy.
  const release = (event?: { timeStamp: number }) => {
    window.clearTimeout(timer.current);
    if (!held.current) return;
    held.current = false;
    // The click that follows this pointerup must not toggle listening again.
    swallowClick.current = true;
    window.setTimeout(() => { swallowClick.current = false; }, 50);
    if ((event?.timeStamp ?? performance.now()) - heldAt.current < SHORT_HOLD_MS) onShortHold();
    else onHoldEnd();
  };
  return {
    onPointerDown: (event: ReactPointerEvent<HTMLButtonElement>) => {
      if (!canHold || event.button !== 0) return;
      // The stage rises over the button; capture keeps the release coming here.
      try { event.currentTarget.setPointerCapture(event.pointerId); } catch { /* synthetic events */ }
      timer.current = window.setTimeout(() => { held.current = true; heldAt.current = performance.now(); onHoldStart(); }, HOLD_MS);
    },
    onPointerUp: release,
    // The system can take the pointer away; what she has said so far is still a turn, so it ends like a release.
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

/** The reply in big type with the word being spoken highlighted. */
function Caption({ text, speech }: { text: string; speech: string }) {
  const [progress, setProgress] = useState(0);
  const words = text.split(/\s+/).filter(Boolean);
  useEffect(() => followSpeech(speech, (value) => setProgress(Math.round(value * 200) / 200)), [speech]);
  let seen = 0;
  const total = words.join("").length;
  let marked = false;
  return <p className="stage-caption">
    {words.map((word, index) => {
      seen += word.length;
      const now = !marked && seen >= progress * total;
      if (now) marked = true;
      return <span key={index} ref={now ? (node) => node?.scrollIntoView({ block: "nearest" }) : undefined}
        className={now ? "stage-word" : undefined}>{word} </span>;
    })}
  </p>;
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
const KEEP = "button, a, input, .slip, .card, .fact, .live-paper, .live-visit";

export function Stage({ view, heard, caption, speech, cards, keepCards, live, ask, footer, hint, handover, mode, onMode, onClose, hold }: {
  view: StageView; heard: string; caption: string; speech: string; cards: ReactNode[]; footer?: ReactNode;
  /** The live cards take the middle of the stage while a visit is being written; `ask` is the readback question. */
  live?: ReactNode; ask?: string;
  /** While an example plays: what is going on, and after it the prompt for her own turn. */
  hint?: string; handover?: ReactNode;
  /** An opened house's recap stays up while Didi listens for the visit. */
  keepCards?: boolean;
  mode: ReplyMode; onMode: (mode: ReplyMode) => void; onClose: () => void; hold: ReturnType<typeof useHold>;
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
  const slips = !live && (view === "speaking" || view === "cards" || (view === "listening" && keepCards && !heard)) ? cards : [];
  // The orb is big until there is something to read, then it makes room: up on a phone, left on a PC.
  const full = !!live || slips.length > 0;
  const showFooter = !!footer && (view === "cards" || !!ask);
  return <section ref={stage} className={`stage stage--${view}${full ? " stage--full" : ""}${live ? " stage--live" : ""}`} aria-label={t("desktopVoiceAria")}
    onPointerDown={(event) => { pressed.current = !(event.target as Element).closest(KEEP); }}
    onClick={(event) => { if (pressed.current && !(event.target as Element).closest(KEEP)) onClose(); }}
    // Android's long press lands here, under the held finger, and would cancel the hold.
    onContextMenu={(event) => event.preventDefault()}>
    <button type="button" className="stage-mode" onClick={() => onMode(visual ? "voice" : "visual")} aria-pressed={visual}
      aria-label={t("replySilentToggle")}><Icon name={visual ? "mute" : "speaker"} /></button>
    <button type="button" className="stage-close icon-button" onClick={onClose} aria-label={t("sheetCloseAria")}><Icon name="close" /></button>
    {live && <Threads orb=".stage-orb" chips=".stage .live--orbit .fact.is-born > .fact-chip" />}
    <div className="stage-orb-wrap">
      {view === "listening" && !full && <Wave />}
      {(view === "listening" || !!live) && <><i className="stage-ring" /><i className="stage-ring stage-ring--outer" /></>}
      <button type="button" className="stage-orb" {...hold} aria-label={t(view === "listening" ? "voiceListeningAria" : "voiceIdleAria")}>
        <LivingOrb state={orbStates[view]} size={orbSize()} level={orbLevel} />
      </button>
    </div>
    <div className="stage-space" />
    <div className="stage-body">
      <div className="stage-words" role="status" aria-live="polite">
        {ask ? <p className="stage-ask">{ask}</p>
          : view === "speaking" ? <Caption text={caption} speech={speech} />
            : view === "cards" ? caption && <p className="stage-note">{caption}</p>
              : <p className="stage-caption">{heard || t(view === "listening" ? "voiceListening" : "voiceThinking")}</p>}
      </div>
      {view === "listening" && !full && <p className="stage-hint">{hint ?? t("stageHoldHint")}</p>}
      {live || (slips.length > 0 && <div className="stage-cards">{slips}</div>)}
      {showFooter && <div className="stage-footer">{footer}</div>}
      {handover}
    </div>
  </section>;
}
