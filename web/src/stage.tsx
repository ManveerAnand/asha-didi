// The conversation orb: her words, then Didi's reply, as big captions (voice) or a stack of slips (visual).
import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { t } from "./i18n";
import { LivingOrb, type OrbState } from "./orb";
import { followSpeech, orbLevel } from "./speech-meter";
import { Icon } from "./ui";

export type ReplyMode = "voice" | "visual";
export type StageView = "listening" | "thinking" | "speaking" | "cards";

const MODE_KEY = "asha-didi:reply-mode";
export const readReplyMode = (): ReplyMode => { try { return localStorage.getItem(MODE_KEY) === "visual" ? "visual" : "voice"; } catch { return "voice"; } };
export const saveReplyMode = (mode: ReplyMode) => { try { localStorage.setItem(MODE_KEY, mode); } catch { /* storage unavailable */ } };

const HOLD_MS = 250;

/** One button, two gestures: a tap toggles listening, a press and hold is push-to-talk. */
export function useHold({ canHold, onTap, onHoldStart, onHoldEnd, onHoldCancel }: {
  canHold: boolean; onTap: () => void; onHoldStart: () => void; onHoldEnd: () => void; onHoldCancel: () => void;
}) {
  const timer = useRef<number>();
  const held = useRef(false);
  const swallowClick = useRef(false);
  const release = (end: () => void) => () => {
    window.clearTimeout(timer.current);
    if (!held.current) return;
    held.current = false;
    // The click that follows this pointerup must not toggle listening again.
    swallowClick.current = true;
    window.setTimeout(() => { swallowClick.current = false; }, 50);
    end();
  };
  return {
    onPointerDown: (event: ReactPointerEvent<HTMLButtonElement>) => {
      if (!canHold || event.button !== 0) return;
      // The stage rises over the button; capture keeps the release coming here.
      try { event.currentTarget.setPointerCapture(event.pointerId); } catch { /* synthetic events */ }
      timer.current = window.setTimeout(() => { held.current = true; onHoldStart(); }, HOLD_MS);
    },
    onPointerUp: release(onHoldEnd),
    onPointerCancel: release(onHoldCancel),
    onClick: () => { if (!swallowClick.current) onTap(); },
    onContextMenu: (event: { preventDefault: () => void }) => event.preventDefault(),
  };
}

/** Waveform flowing out of both sides of the orb, drawn from the live level. */
function Wave() {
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
  return <canvas ref={canvas} className="stage-wave" aria-hidden="true" />;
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

export function Stage({ view, heard, caption, speech, cards, footer, mode, onMode, onClose, hold }: {
  view: StageView; heard: string; caption: string; speech: string; cards: ReactNode[]; footer?: ReactNode;
  mode: ReplyMode; onMode: (mode: ReplyMode) => void; onClose: () => void; hold: ReturnType<typeof useHold>;
}) {
  const visual = mode === "visual";
  const small = view === "cards";
  return <section className={`stage stage--${view}`} aria-label={t("voiceListening")}>
    <button type="button" className="stage-close icon-button" onClick={onClose} aria-label={t("sheetCloseAria")}><Icon name="close" /></button>
    <div className="stage-words" role="status" aria-live="polite">
      {view === "speaking" ? <Caption text={caption} speech={speech} />
        : view === "cards" ? caption && <p className="stage-note">{caption}</p>
          : <p className="stage-caption">{heard}</p>}
    </div>
    <div className="stage-cards">{(view === "speaking" || view === "cards") && cards}</div>
    {view === "cards" && footer && <div className="stage-footer">{footer}</div>}
    <div className="stage-dock">
      {view === "listening" && <Wave />}
      <button type="button" className="stage-orb" {...hold} aria-label={t(view === "listening" ? "voiceListeningAria" : "voiceIdleAria")}>
        <LivingOrb state={orbStates[view]} size={small ? 150 : 270} level={orbLevel} />
      </button>
      <button type="button" className="stage-mode" onClick={() => onMode(visual ? "voice" : "visual")} aria-pressed={visual}
        aria-label={t("replySilentToggle")}><Icon name={visual ? "mute" : "speaker"} /></button>
    </div>
    {view === "listening" && <p className="stage-hint">{t("stageHoldHint")}</p>}
  </section>;
}
