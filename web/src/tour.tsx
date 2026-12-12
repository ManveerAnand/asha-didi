import { useEffect, useLayoutEffect, useRef, useState, type MutableRefObject, type ReactNode } from "react";
import { t, type StringKey } from "./i18n";
import "./tour.css";
import type { VoicePhase } from "./mic";
import { followSpeech } from "./speech-meter";
import { cancelSpeech, speak } from "./voice";
import tourSpeech from "./voice/tour-audio.json";

const stepTargets = ["today", "household", "orb", "orb", "readback", "earnings"] as const;
const stepTitleKeys: ReadonlyArray<StringKey> = [
  "tourStep1", "tourStep2", "tourOrbIntro", "tourStep3", "tourStep4", "tourStep5",
];
const greetingKeys: Record<"greet-morning" | "greet-day" | "greet-evening", StringKey> = {
  "greet-morning": "greetMorning",
  "greet-day": "greetAfternoon",
  "greet-evening": "greetEvening",
};
type TourAudioId = keyof typeof tourSpeech;
const practiceClips: Partial<Record<string, TourAudioId>> = {
  lalita: "orb", neelam: "orb-neelam", kavita: "orb-kavita", rekha: "orb-rekha",
};
export const audioFor = (id: string) => {
  const audio = new Audio();
  audio.preload = "auto";
  audio.src = `/audio/tour/${id}.mp3`;
  return audio;
};
const tourKey = "asha-didi:tour-seen";

export function hasSeenTour() {
  try { return localStorage.getItem(tourKey) === "1"; } catch { return false; }
}

function greetingId(): keyof typeof greetingKeys {
  const hour = new Date().getHours();
  return hour < 12 ? "greet-morning" : hour < 17 ? "greet-day" : "greet-evening";
}

const initialGreeting = greetingId();
let preloadedGreeting = hasSeenTour() ? undefined : audioFor(initialGreeting);
preloadedGreeting?.load();

export function rememberTour() {
  try { localStorage.setItem(tourKey, "1"); } catch { /* Storage may be unavailable. */ }
}

export const targetFor = (name: string) => document.querySelector<HTMLElement>(`[data-tour="${name}"]`);
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(value, max));

function allowOnly(root: HTMLElement, allowed: HTMLElement[]) {
  const blocked: HTMLElement[] = [];
  function walk(node: HTMLElement) {
    if (node.inert || allowed.includes(node)) return;
    if (!allowed.some((element) => node.contains(element))) {
      node.inert = true;
      blocked.push(node);
      return;
    }
    for (const child of node.children) if (child instanceof HTMLElement) walk(child);
  }
  walk(root);
  return () => blocked.forEach((node) => { node.inert = false; });
}

/* The tour engine, shared with the Supervisor's tour (supervisor-tour.tsx). */
export function useTourShell(ids: string[], seed?: () => Record<string, HTMLAudioElement>) {
  const dialog = useRef<HTMLDialogElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const spotlight = useRef<HTMLDivElement>(null);
  const audio = useRef<Partial<Record<string, HTMLAudioElement>>>({});
  const controls = useRef<HTMLElement[]>([]);

  useLayoutEffect(() => {
    const modal = dialog.current!;
    const focused = document.activeElement;
    modal.show();
    const clips = audio.current;
    Object.assign(clips, seed?.());
    for (const id of ids) {
      if (clips[id]) continue;
      const clip = clips[id] = audioFor(id);
      clip.load();
    }
    return () => {
      cancelSpeech();
      for (const clip of Object.values(clips)) {
        clip!.removeAttribute("src");
        clip!.load();
      }
      audio.current = {};
      modal.close();
      if (focused instanceof HTMLElement && !modal.contains(focused)) requestAnimationFrame(() => {
        if (document.activeElement === document.body) focused.focus({ preventScroll: true });
      });
    };
  }, []);

  return { dialog, card, heading, spotlight, audio, controls };
}

type TourShell = ReturnType<typeof useTourShell>;

/** Lights the target, places the card beside it and leaves only `allow`'s elements usable. */
export function useTourPlacement(shell: TourShell, targetName: string, desktop: boolean,
  allow: (app: HTMLElement, target: HTMLElement | null) => Array<HTMLElement | null>, deps: unknown[]) {
  const [mounted, setMounted] = useState(0);
  useLayoutEffect(() => {
    const panel = shell.card.current!;
    const hole = shell.spotlight.current!;
    const modal = shell.dialog.current!;
    const app = modal.closest<HTMLElement>(".app")!;
    // the card must never sit on the yes button it asks her to press, so that button is what is lit
    const target = targetName === "readback" ? targetFor("confirm") ?? app.querySelector<HTMLElement>(".conversation-cards") : targetFor(targetName);
    const allowed = allow(app, target);
    // a screen that loads its own code mounts after the step has changed: place the card again then
    const late = target ? null : new MutationObserver(() => {
      if (!targetFor(targetName === "readback" ? "confirm" : targetName)) return;
      late?.disconnect();
      setMounted((count) => count + 1);
    });
    late?.observe(app, { childList: true, subtree: true });
    shell.controls.current = allowed.filter((element): element is HTMLElement => element !== null);
    // orb mode opens over the tour while she holds the mic: it, and the line to say, stay usable
    const over = Array.from(app.querySelectorAll<HTMLElement>(":scope > .stage, :scope > .tour-say"));
    const unlock = allowOnly(app, [modal, ...over, ...shell.controls.current]);
    const scrollPane = desktop ? target?.closest<HTMLElement>(".desktop-sidebar, .desktop-center") : null;
    const dock = document.querySelector(".voice-dock");
    const inDock = dock?.contains(target);
    const firstHome = targetName === "today" ? targetFor("household") : null;
    const featured = desktop && targetName === "today" ? targetFor("featured-visit") : null;
    const margin = 12;
    const gap = 15;

    function targetBounds() {
      if (!target) return null;
      const bounds = target.getBoundingClientRect();
      const first = firstHome?.getBoundingClientRect();
      const featuredBounds = featured?.getBoundingClientRect();
      return { left: bounds.left, top: bounds.top, right: Math.max(bounds.right, featuredBounds?.right ?? -Infinity),
        bottom: Math.max(first ? Math.min(first.bottom, bounds.top + 235) : bounds.bottom, featuredBounds?.bottom ?? -Infinity) };
    }

    function fixedDock() {
      return dock && getComputedStyle(dock).position === "fixed" ? dock : null;
    }

    function visibleBottom() {
      const fixed = fixedDock();
      if (scrollPane) return Math.min(window.innerHeight, scrollPane.getBoundingClientRect().bottom);
      return fixed && !inDock ? Math.min(window.innerHeight, fixed.getBoundingClientRect().top) : window.innerHeight;
    }

    const initial = targetBounds();
    const viewBottom = visibleBottom();
    const viewTop = scrollPane?.getBoundingClientRect().top ?? 0;
    if (initial && targetName !== "today-list" && !(inDock && fixedDock()) && (initial.top < viewTop + margin || initial.bottom > viewBottom - margin)) {
      (scrollPane ?? window).scrollBy({ top: (initial.top + initial.bottom - viewBottom - viewTop) / 2, behavior: "instant" });
    }

    function position() {
      const width = document.documentElement.clientWidth;
      const height = window.innerHeight;
      const panelWidth = panel.offsetWidth;
      const panelHeight = panel.offsetHeight;
      const bounds = targetBounds();
      const bottomEdge = visibleBottom();
      const topEdge = scrollPane?.getBoundingClientRect().top ?? 0;
      let x = (width - panelWidth) / 2;
      let y = (height - panelHeight) / 2;
      let side = "";
      let arrow = 0;
      hole.hidden = !bounds || bounds.bottom <= topEdge || bounds.top >= bottomEdge;
      modal.style.setProperty("--hole-top", "0px");
      modal.style.setProperty("--hole-right", "0px");
      modal.style.setProperty("--hole-bottom", "0px");
      modal.style.setProperty("--hole-left", "0px");
      if (bounds && !hole.hidden) {
        const left = Math.max(2, bounds.left - 6);
        const right = Math.min(width - 2, bounds.right + 6);
        const top = Math.max(topEdge + 2, bounds.top - 6);
        const bottom = Math.min(bottomEdge - 2, bounds.bottom + 6);
        const centerX = (left + right) / 2;
        const centerY = (top + bottom) / 2;
        Object.assign(hole.style, { left: `${left}px`, top: `${top}px`, width: `${right - left}px`, height: `${bottom - top}px` });
        modal.style.setProperty("--hole-top", `${top}px`);
        modal.style.setProperty("--hole-right", `${right}px`);
        modal.style.setProperty("--hole-bottom", `${bottom}px`);
        modal.style.setProperty("--hole-left", `${left}px`);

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
    // the page scroll and the card's own entrance move the target for a moment after a step changes
    let frames = 0;
    let settle = requestAnimationFrame(function follow() {
      position();
      if (++frames < 45) settle = requestAnimationFrame(follow);
    });
    const observer = new ResizeObserver(position);
    observer.observe(panel);
    observer.observe(app);
    if (target) observer.observe(target);
    if (featured) observer.observe(featured);
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, { passive: true });
    scrollPane?.addEventListener("scroll", position, { passive: true });
    return () => {
      cancelAnimationFrame(settle);
      late?.disconnect();
      unlock();
      observer.disconnect();
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position);
      scrollPane?.removeEventListener("scroll", position);
    };
  }, [targetName, desktop, mounted, ...deps]);
}

export function useTourKeys(shell: TourShell, onEscape: () => void, onArrow: (forward: boolean) => void) {
  useEffect(() => {
    function keys(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onEscape();
        return;
      }
      if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
        event.preventDefault();
        onArrow(event.key === "ArrowRight");
      }
      if (event.key !== "Tab") return;
      const focusable = [...shell.controls.current, ...Array.from(shell.card.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])]
        .filter((element) => element.getClientRects().length && !element.matches(":disabled"));
      const active = focusable.indexOf(document.activeElement as HTMLElement);
      const next = active < 0 ? (event.shiftKey ? focusable.length - 1 : 0)
        : (active + (event.shiftKey ? -1 : 1) + focusable.length) % focusable.length;
      event.preventDefault();
      focusable[next]?.focus();
    }
    document.addEventListener("keydown", keys);
    return () => document.removeEventListener("keydown", keys);
  });
}

/** The step's line with the word Didi is saying lit in gold, like the orb caption. */
function SpokenTitle({ text, live }: { text: string; live: boolean }) {
  const [progress, setProgress] = useState(-1);
  useEffect(() => {
    setProgress(-1);
    if (!live) return; // a lit word is not motion: reduced-motion phones keep it (only its fade goes, in tour.css)
    let last = -1;
    const stop = followSpeech(text, (value) => {
      const next = Math.round(value * 100) / 100;
      if (next !== last) setProgress(last = next);
    });
    return stop;
  }, [text, live]);
  const words = text.split(/\s+/).filter(Boolean);
  const total = words.join("").length;
  let seen = 0;
  let marked = progress < 0 || progress >= 1;
  return <>{words.map((word, index) => {
    seen += word.length;
    const now = !marked && seen >= progress * total;
    if (now) marked = true;
    return <span key={index} className={now ? "tour-word--now" : undefined}>{word}{index < words.length - 1 ? " " : ""}</span>;
  })}</>;
}

export function TourFrame({ shell, title, step, total, muted, onMute, children }: {
  shell: TourShell; title: string; step: number; total: number; muted: boolean; onMute: () => void; children: ReactNode;
}) {
  return <dialog className="tour" ref={shell.dialog} aria-labelledby="tour-title">
    <div className="tour-spotlight" ref={shell.spotlight} aria-hidden="true" hidden />
    <div className="tour-blockers" aria-hidden="true"><span /><span /><span /><span /></div>
    <div className="tour-card" ref={shell.card}>
      <div className="tour-top">
        {step >= 0 && step < total && <div className="tour-progress" role="img"
          aria-label={t("tourProgressAria", { current: step + 1, total })}>
          {Array.from({ length: total }, (_, i) => <span key={i} className={i === step ? "tour-dot--current" : undefined} />)}
          <span className="tour-step-number num">{step + 1}/{total}</span>
        </div>}
        <button className="tour-mute" type="button" aria-label={t("tourMuteAria")} aria-pressed={muted} onClick={onMute}>
          {muted ? t("tourMuted") : t("tourUnmuted")}
        </button>
      </div>
      <h2 id="tour-title" aria-live="polite" aria-label={title} ref={shell.heading} tabIndex={-1}><SpokenTitle text={title} live={!muted} /></h2>
      {children}
    </div>
  </dialog>;
}

export function GuidedTour({ index, onMove, onClose, todayReady, desktop, page, practiceName, practiceAudioKey,
  sampleMissing, onSample, saved, phase, message, busy, tryBox, practiceCue }: {
  index: number; onMove: (index: number) => boolean; onClose: (finished: boolean) => void;
  todayReady: boolean; desktop: boolean; page: string; practiceName?: string; practiceAudioKey?: string; sampleMissing: boolean;
  onSample: () => void; saved: boolean; phase: VoicePhase | "opening"; message: string; busy: boolean; tryBox?: boolean;
  practiceCue: MutableRefObject<(() => Promise<void>) | null>;
}) {
  const [muted, setMuted] = useState(false);
  const [starting, setStarting] = useState(false);
  const baseTarget = index < 0 ? "" : stepTargets[index] ?? "orb";
  const viewedHome = index === 1 && page === "household";
  const showedClaim = index === 5 && page === "result";
  const atHisaab = index === 5 && page === "hisaab";
  const targetName = viewedHome ? "household-back" : showedClaim ? "claim" : atHisaab ? "hisaab"
    : index === 1 ? "today-list" : index === 3 && tryBox ? "try-saying"
      : desktop && baseTarget === "orb" ? "orb-panel" : desktop && baseTarget === "earnings" ? "header-totals" : baseTarget;
  const title = index < 0
    ? t(greetingKeys[greetingId()])
    : viewedHome ? t("tourViewedHome")
      : showedClaim ? t("tourSavedClaim")
        : atHisaab ? t("tourAtHisaab")
          : index >= stepTargets.length ? t("tourFinish")
            : index === 3 ? t("tourStep3", { name: practiceName || "" })
              : index === 5 && !saved ? t("tourStep5NoSave")
                : t(stepTitleKeys[index]);

  const greeting = useRef(greetingId()).current;
  const clipSeed = () => {
    const seed = preloadedGreeting && greeting === initialGreeting ? { [greeting]: preloadedGreeting } : {};
    preloadedGreeting = undefined;
    return seed;
  };

  function readStep(id: TourAudioId) {
    return speak(tourSpeech[id], shell.audio.current[id] ?? audioFor(id));
  }

  useLayoutEffect(() => {
    practiceCue.current = muted ? null : () => readStep("readback");
    return () => { practiceCue.current = null; };
  }, [muted, practiceCue]);


  // the Supervisor's lines live in the same file, and its own tour loads them
  const shell = useTourShell(Object.keys(tourSpeech).filter((id) => !id.startsWith("sup-")), clipSeed);

  useEffect(() => {
    if (index !== 3 || muted || phase !== "idle") return;
    const id = sampleMissing ? "orb-unavailable" : practiceClips[(practiceAudioKey ?? "").toLowerCase()];
    if (id) void readStep(id);
  }, [index, muted, practiceAudioKey, sampleMissing]);

  useEffect(() => {
    if (viewedHome && !muted) void readStep("household-view");
  }, [viewedHome]);

  useLayoutEffect(() => {
    shell.heading.current?.focus({ preventScroll: true });
  }, [index, viewedHome, showedClaim, atHisaab]);

  useTourPlacement(shell, targetName, desktop, (app, target) => viewedHome ? [target]
    : index === 1 ? Array.from(app.querySelectorAll<HTMLElement>(".today-list .triage-link, .triage-done > summary"))
      : index === 3 && practiceName ? [targetFor(tryBox ? "tour-sample" : "orb")]
        : index === 4 ? [targetFor("confirm")]
          : index === 5 && !showedClaim && !atHisaab ? [targetFor("earnings")] : [],
    [todayReady, viewedHome, index, practiceName, tryBox]);

  function readAt(next: number) {
    const id = next === 0 ? "today" : next === 1 ? "household" : next === 2 ? "orb-intro"
      : next === 5 ? (saved ? "earnings" : "earnings-intro") : next === 6 ? "finish" : null;
    if (id) void readStep(id);
  }

  async function start() {
    setStarting(true);
    if (!muted) await readStep(greeting);
    if (!shell.dialog.current?.open) return;
    setStarting(false);
    if (onMove(0) && !muted) readAt(0);
  }

  function move(next: number) {
    if (next < 0 || next > stepTargets.length || (next === index && !showedClaim)
      || ((showedClaim || atHisaab) && phase === "speaking")) return;
    if (onMove(next) && !muted) readAt(next);
  }

  const nextStep = showedClaim ? 5 : index === 3 ? 5 : index + 1;
  const previousStep = index === 5 ? 3 : index - 1;

  useTourKeys(shell, () => { if (!busy) onClose(index === stepTargets.length); },
    (forward) => { if (!busy && index >= 0) move(forward ? nextStep : previousStep); });

  return <>
  {index === 3 && practiceName && <p className="tour-say">{t("tourSayHolding", { name: practiceName })}</p>}
  <TourFrame shell={shell} title={title} step={index} total={stepTargets.length} muted={muted} onMute={() => {
    setMuted(!muted);
    if (!muted) cancelSpeech();
    else if (!starting && !viewedHome && !showedClaim && !atHisaab) readAt(index);
  }}>
      {index < 0 && <p>{t("tourWelcomeBody")}</p>}
      {index === 3 && practiceName && <p>{t("tourPracticeNote")}</p>}
      {index === 3 && sampleMissing && <p role="status">{t("tourPracticeMissing")}</p>}
      {(index === 3 || index === 4) && message && <p role="status">{message}</p>}
      {index === 3 && practiceName && !tryBox && phase !== "listening" && phase !== "opening" &&
        <button className="button button--outline tour-example" type="button" disabled={busy} onClick={onSample}>
          {t("desktopPracticeTitle")}
        </button>}
      <div className="tour-controls">
        {index < 0 ? <>
          <button className="button button--outline" type="button" onClick={() => onClose(false)}>{t("tourLater")}</button>
          <button className="button button--gold" type="button" disabled={starting} onClick={() => void start()}>{t("tourStart")}</button>
        </> : viewedHome || showedClaim || atHisaab ? <>
          <button className="button button--outline" type="button" disabled={busy} onClick={() => onClose(false)}>{t("tourClose")}</button>
          <button className="button button--gold" type="button" disabled={busy || (!viewedHome && phase === "speaking")}
            onClick={() => move(viewedHome ? 2 : nextStep)}>{viewedHome ? t("tourReturn") : t("tourNext")}</button>
        </> : index === stepTargets.length ? <>
          <button className="button button--outline" type="button" onClick={() => move(index - 1)}>{t("tourBack")}</button>
          <button className="button button--gold" type="button" onClick={() => onClose(true)}>{t("tourDone")}</button>
        </> : <>
          <button className="button button--outline" type="button" disabled={busy} onClick={() => onClose(false)}>{t("tourClose")}</button>
          <button className="button button--outline" type="button" disabled={busy || index === 0} onClick={() => move(previousStep)}>{t("tourBack")}</button>
          <button className="button button--gold" type="button" disabled={busy} onClick={() => move(nextStep)}>
            {index === 0 || index === 2 || index === 5 ? t("tourNext") : t("tourSkipNext")}
          </button>
        </>}
      </div>
  </TourFrame>
  </>;
}
