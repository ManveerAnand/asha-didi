import { useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { cancelSpeech, speak } from "./voice";

const steps = [
  { target: "today", title: "Sabse zaroori ghar sabse upar", translation: "Most urgent homes first, with the reason" },
  { target: "household", title: "Ghar par tap karein", translation: "Tap a home to see her history" },
  { target: "orb", title: "Ek baar dabaiye, phir bas boliye", translation: "Tap once, then just talk — Didi listens again by herself" },
  { target: "samples", title: "Hindi nahi aati? Sample sunein", translation: "Don't speak Hindi? Try a sample visit" },
  { target: "earnings", title: "Har visit ka paisa yahan", translation: "Every visit's incentive, counted" },
  { target: "anm", title: "Supervisor ka view", translation: "The ANM approves claims here" },
];
const welcome = { target: "", title: "ASHA Didi se miliye", translation: "Meet ASHA Didi" };
const finish = { target: "orb", title: "Ab boliye!", translation: "Now try it" };
const tourKey = "asha-didi:tour-seen";

export function hasSeenTour() {
  try { return localStorage.getItem(tourKey) === "1"; } catch { return false; }
}

export function rememberTour() {
  try { localStorage.setItem(tourKey, "1"); } catch { /* Storage may be unavailable. */ }
}

const targetFor = (name: string) => document.querySelector<HTMLElement>(`[data-tour="${name}"]`);
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(value, max));

export function GuidedTour({ onStart, onClose, todayReady }: {
  onStart: () => void; onClose: (finished: boolean) => void; todayReady: boolean;
}) {
  const [index, setIndex] = useState(-1);
  const [muted, setMuted] = useState(false);
  const step = index < 0 ? welcome : steps[index] ?? finish;
  const dialog = useRef<HTMLDialogElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const spotlight = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const modal = dialog.current!;
    const focused = document.activeElement;
    modal.showModal();
    return () => {
      modal.close();
      if (focused instanceof HTMLElement && !modal.contains(focused)) focused.focus({ preventScroll: true });
    };
  }, []);

  useLayoutEffect(() => {
    heading.current?.focus({ preventScroll: true });
  }, [index]);

  useLayoutEffect(() => {
    const panel = card.current!;
    const hole = spotlight.current!;
    const target = targetFor(step.target)
      ?? (step.target === "household" ? targetFor("today") : null);
    const dock = document.querySelector(".home-side .voice-dock");
    const inDock = dock?.contains(target);
    const firstHome = step.target === "today" ? targetFor("household") : null;
    const margin = 12;
    const gap = 15;

    function targetBounds() {
      if (!target) return null;
      const bounds = target.getBoundingClientRect();
      const first = firstHome?.getBoundingClientRect();
      return { left: bounds.left, top: bounds.top, right: bounds.right,
        bottom: first ? Math.min(first.bottom, bounds.top + 235) : bounds.bottom };
    }

    function fixedDock() {
      return dock && getComputedStyle(dock).position === "fixed" ? dock : null;
    }

    function visibleBottom() {
      const fixed = fixedDock();
      return fixed && !inDock ? Math.min(window.innerHeight, fixed.getBoundingClientRect().top) : window.innerHeight;
    }

    const initial = targetBounds();
    const viewBottom = visibleBottom();
    if (initial && !(inDock && fixedDock()) && (initial.top < margin || initial.bottom > viewBottom - margin)) {
      window.scrollBy({ top: (initial.top + initial.bottom - viewBottom) / 2, behavior: "instant" });
    }

    function position() {
      const width = document.documentElement.clientWidth;
      const height = window.innerHeight;
      const panelWidth = panel.offsetWidth;
      const panelHeight = panel.offsetHeight;
      const bounds = targetBounds();
      const bottomEdge = visibleBottom();
      let x = (width - panelWidth) / 2;
      let y = (height - panelHeight) / 2;
      let side = "";
      let arrow = 0;
      hole.hidden = !bounds || bounds.bottom <= 0 || bounds.top >= bottomEdge;
      if (bounds && !hole.hidden) {
        const left = Math.max(2, bounds.left - 6);
        const right = Math.min(width - 2, bounds.right + 6);
        const top = Math.max(2, bounds.top - 6);
        const bottom = Math.min(bottomEdge - 2, bounds.bottom + 6);
        const centerX = (left + right) / 2;
        const centerY = (top + bottom) / 2;
        Object.assign(hole.style, { left: `${left}px`, top: `${top}px`, width: `${right - left}px`, height: `${bottom - top}px` });

        if (width - right >= panelWidth + gap + margin || left >= panelWidth + gap + margin) {
          const onRight = width - right >= panelWidth + gap + margin;
          side = onRight ? "right" : "left";
          x = onRight ? right + gap : left - gap - panelWidth;
          y = clamp(centerY - panelHeight / 2, margin, height - panelHeight - margin);
          arrow = clamp(centerY - y, 18, panelHeight - 18);
        } else {
          const below = height - bottom >= panelHeight + gap + margin || height - bottom > top;
          side = below ? "below" : "above";
          x = clamp(centerX - panelWidth / 2, margin, width - panelWidth - margin);
          y = clamp(below ? bottom + gap : top - gap - panelHeight, margin, height - panelHeight - margin);
          arrow = clamp(centerX - x, 18, panelWidth - 18);
        }
      }
      panel.dataset.side = side;
      panel.style.setProperty("--tour-arrow", `${arrow}px`);
      panel.style.left = `${x}px`;
      panel.style.top = `${y}px`;
    }

    position();
    const observer = new ResizeObserver(position);
    observer.observe(panel);
    const app = document.querySelector(".app");
    if (app) observer.observe(app);
    if (target) observer.observe(target);
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, { passive: true });
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position);
    };
  }, [step, todayReady]);

  function move(next: number) {
    if (next < 0 || next > steps.length || next === index) return;
    if (index < 0) onStart();
    setIndex(next);
    if (!muted) void speak((steps[next] ?? finish).title);
  }

  function keys(event: KeyboardEvent<HTMLDialogElement>) {
    if (index >= 0 && (event.key === "ArrowRight" || event.key === "ArrowLeft")) {
      event.preventDefault();
      move(index + (event.key === "ArrowRight" ? 1 : -1));
    }
    if (event.key === "Tab") {
      const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("button:not(:disabled)"));
      const active = buttons.indexOf(document.activeElement as HTMLButtonElement);
      const next = active < 0 ? (event.shiftKey ? buttons.length - 1 : 0)
        : (active + (event.shiftKey ? -1 : 1) + buttons.length) % buttons.length;
      event.preventDefault();
      buttons[next]?.focus();
    }
  }

  return <dialog className="tour" ref={dialog} aria-labelledby="tour-title" aria-describedby="tour-translation"
    onKeyDown={keys} onCancel={(event) => { event.preventDefault(); onClose(index === steps.length); }}>
    <div className="tour-spotlight" ref={spotlight} aria-hidden="true" hidden />
    <div className="tour-card" ref={card}>
      <div className="tour-top">
        {index >= 0 && index < steps.length && <div className="tour-progress" role="img" aria-label={`Step ${index + 1} of ${steps.length}`}>
          {steps.map(({ target }, i) => <span key={target} className={i === index ? "tour-dot--current" : undefined} />)}
          <span className="tour-step-number">{index + 1}/{steps.length}</span>
        </div>}
        <button className="tour-mute" type="button" aria-label="Awaaz band karein" aria-pressed={muted} onClick={() => {
          setMuted(!muted);
          if (!muted) cancelSpeech();
          else if (index >= 0) void speak(step.title);
        }}>{muted ? "Awaaz band" : "Awaaz chalu"}</button>
      </div>
      <h2 id="tour-title" ref={heading} tabIndex={-1}>{step.title}</h2>
      <p id="tour-translation" lang="en">{step.translation}</p>
      <div className="tour-controls">
        {index < 0 ? <>
          <button className="button button--outline" type="button" onClick={() => onClose(false)}>Baad mein</button>
          <button className="button button--gold" type="button" onClick={() => move(0)}>Tour shuru karein</button>
        </> : index === steps.length ? <>
          <button className="button button--outline" type="button" onClick={() => move(index - 1)}>Peeche</button>
          <button className="button button--gold" type="button" onClick={() => onClose(true)}>Theek hai</button>
        </> : <>
          <button className="button button--outline" type="button" onClick={() => onClose(false)}>Band karein</button>
          <button className="button button--outline" type="button" disabled={index === 0} onClick={() => move(index - 1)}>Peeche</button>
          <button className="button button--gold" type="button" onClick={() => move(index + 1)}>Aage</button>
        </>}
      </div>
    </div>
  </dialog>;
}
