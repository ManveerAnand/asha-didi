// Examples she can watch: the gesture, then the sentence heard word by word. The turn itself is the app's own submit().
import { useLayoutEffect, useRef } from "react";
import { sampleAt, SAMPLE_COUNT, t, type Lang } from "./i18n";
import { orbLevel } from "./speech-meter";
import { Icon } from "./ui";

export type ExampleMode = "orb" | "normal";

const MODE_KEY = "asha-didi:example-mode";
export const readExampleMode = (): ExampleMode => { try { return localStorage.getItem(MODE_KEY) === "normal" ? "normal" : "orb"; } catch { return "orb"; } };
export const saveExampleMode = (mode: ExampleMode) => { try { localStorage.setItem(MODE_KEY, mode); } catch { /* storage unavailable */ } };

export const ALL_EXAMPLES = Array.from({ length: SAMPLE_COUNT }, (_, index) => index);
// Cards building, then the red danger card, then the money.
const GUIDED = [0, 1, SAMPLE_COUNT - 1];

const CUE_MS = 1_500;
const RISE_MS = 700; // the orb grows out of the mic
const WORD_MS = 330;
const SETTLE_MS = 700;

/** Plays one sentence on timers, with a speech-like level for the wave and the orb. The mic stays closed. Returns stop(). */
export function playSentence(sentence: string, { onStart, onHeard, onEnd }: {
  onStart: () => void; onHeard: (text: string) => void; onEnd: () => void;
}) {
  const words = sentence.split(" ");
  let timer = 0;
  let frame = 0;
  const level = (now: number) => {
    orbLevel.current = 0.25 + 0.55 * Math.abs(Math.sin(now / 130) * Math.sin(now / 470));
    frame = requestAnimationFrame(level);
  };
  const stop = () => {
    window.clearTimeout(timer);
    cancelAnimationFrame(frame);
    orbLevel.current = 0;
  };
  // Each word sets the next timer, so a phone busy starting the orb still shows them one by one.
  const hear = (count: number) => {
    if (count === 1) frame = requestAnimationFrame(level);
    if (count > words.length) { stop(); timer = window.setTimeout(onEnd, SETTLE_MS); return; }
    onHeard(words.slice(0, count).join(" "));
    timer = window.setTimeout(() => hear(count + 1), WORD_MS);
  };
  timer = window.setTimeout(() => {
    onStart();
    timer = window.setTimeout(() => hear(1), RISE_MS);
  }, CUE_MS);
  return stop;
}

/** How to watch, and the guided run. */
export function ExampleStart({ mode, onMode, onPlay, disabled }: {
  mode: ExampleMode; onMode: (mode: ExampleMode) => void; onPlay: (queue: number[], at: number, guided: boolean) => void; disabled: boolean;
}) {
  return <div className="example-start">
    <div className="example-modes" role="group" aria-label={t("exampleModeAria")}>
      {(["orb", "normal"] as const).map((item) => <button key={item} type="button" data-example-mode={item} aria-pressed={item === mode}
        onClick={() => onMode(item)}>
        <strong>{t(item === "orb" ? "exampleModeOrb" : "exampleModeNormal")}</strong>
        <span>{t(item === "orb" ? "exampleHold" : "exampleTap")}</span>
      </button>)}
    </div>
    <button type="button" className="button button--gold example-guided" disabled={disabled} onClick={() => onPlay(GUIDED, 0, true)}>
      <Icon name="sample" /> {t("exampleGuided")}
    </button>
  </div>;
}

/** The sheet's list. A tap plays that example; "next" then goes down the list. */
export function ExampleList({ lang, onPlay, disabled }: { lang: Lang; onPlay: (queue: number[], at: number, guided: boolean) => void; disabled: boolean }) {
  return <>{ALL_EXAMPLES.map((index) => {
    const sample = sampleAt(index, lang);
    return <button key={index} type="button" className="sample-choice" disabled={disabled} onClick={() => onPlay(ALL_EXAMPLES, index, false)}>
      <Icon name="sample" size={26} />
      <span><strong>{sample.title}</strong><span>{sample.display}</span></span>
      <Icon name="arrow" size={20} />
    </button>;
  })}</>;
}

/** A finger on the mic: pressed and held for orb mode, one tap for normal mode. */
export function GestureCue({ mode }: { mode: ExampleMode }) {
  const cue = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const place = () => {
      const mic = document.querySelector('[data-tour="orb"] .mic-face')?.getBoundingClientRect();
      if (!mic || !cue.current) return;
      cue.current.style.left = `${mic.x + mic.width / 2}px`;
      cue.current.style.top = `${mic.y + mic.height / 2}px`;
      cue.current.style.setProperty("--mic", `${mic.width}px`);
    };
    place();
    // the dock settles to its idle height a frame after the sheet closes
    const observer = new ResizeObserver(place);
    observer.observe(document.querySelector(".voice-dock, .desktop-mic") ?? document.body);
    return () => observer.disconnect();
  }, []);
  return <div ref={cue} className={`gesture-cue gesture-cue--${mode}`} role="status">
    <i className="gesture-ring" />
    <svg className="gesture-hand" aria-hidden="true" viewBox="0 0 24 24" width="46" height="46">
      <path d="M9 11V4.5a1.5 1.5 0 0 1 3 0V10l5.6 1.2a2.4 2.4 0 0 1 1.9 2.7l-.7 4.3A4.5 4.5 0 0 1 14.4 22h-1.9a4.5 4.5 0 0 1-3.6-1.8L4.8 14.8a1.5 1.5 0 0 1 2.2-2L9 14.6Z" />
    </svg>
    <p>{t(mode === "orb" ? "exampleHold" : "exampleTap")}</p>
  </div>;
}

/** The example is over: her turn, with that mode's gesture. */
export function ExampleHandover({ mode, inStage, count, disabled, onNext, onDone }: {
  mode: ExampleMode; inStage: boolean; count?: string; disabled: boolean; onNext?: () => void; onDone: () => void;
}) {
  return <section className="example-handover" aria-labelledby="example-turn">
    <p id="example-turn" role="status"><Icon name="mic" size={22} />
      <span><strong>{t("exampleYourTurn")}</strong> {t(mode === "normal" ? "exampleTap" : inStage ? "exampleHoldOrb" : "exampleHold")}</span>
      {count && <small className="num">{count}</small>}
    </p>
    <div>
      {onNext && <button type="button" className="button button--ink" data-example="next" disabled={disabled} onClick={onNext}>{t("exampleNext")}</button>}
      <button type="button" className="button button--outline" data-example="done" onClick={onDone}>{t("exampleDone")}</button>
    </div>
  </section>;
}
