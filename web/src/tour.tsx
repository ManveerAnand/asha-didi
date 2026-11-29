import { useEffect, useLayoutEffect, useRef, useState, type MutableRefObject } from "react";
import type { VoicePhase } from "./voice-orb";
import { cancelSpeech, speak } from "./voice";
import tourSpeech from "./voice/tour-audio.json";

const steps = [
  { target: "today", title: "Sabse zaroori ghar upar", translation: "The most urgent homes are at the top." },
  { target: "household", title: "Ek ghar par tap karein", translation: "Tap any home to see its visit history." },
  { target: "orb", title: "Ab orb dabaiye aur boliye: ‘Lalita ke yahan gayi, BP check kiya’", translation: "Tap the microphone and say the example." },
  { target: "readback", title: "Haan boliye ya ‘Haan, darj karein’ dabaiye", translation: "Say yes or tap the gold button to save the visit." },
  { target: "earnings", title: "₹ badh gaya — har visit ka hisaab", translation: "Your earnings have increased. See every visit's incentive here." },
  { target: "anm", title: "Supervisor yahan manzoori deti hai", translation: "Open the ANM view to see where your supervisor approves claims." },
] as const;
const greetingTitles = { "greet-morning": "Suprabhat!", "greet-day": "Namaste!", "greet-evening": "Shubh sandhya!" } as const;
const welcome = { target: "", title: "Main ASHA Didi hoon — aapki awaaz wali register. Aaiye, do minute mein dikhati hoon.", translation: "I'm ASHA Didi, your voice register. Let me show you around in two minutes." } as const;
const finish = { target: "orb", title: "Ab boliye!", translation: "Now try it" } as const;
type TourAudioId = keyof typeof tourSpeech;
const practiceClips: Partial<Record<string, TourAudioId>> = {
  lalita: "orb", neelam: "orb-neelam", kavita: "orb-kavita", rekha: "orb-rekha",
};
const audioFor = (id: TourAudioId) => {
  const audio = new Audio();
  audio.preload = "auto";
  audio.src = `/audio/tour/${id}.mp3`;
  return audio;
};
const tourKey = "asha-didi:tour-seen";

export function hasSeenTour() {
  try { return localStorage.getItem(tourKey) === "1"; } catch { return false; }
}

function greetingId(): keyof typeof greetingTitles {
  const hour = new Date().getHours();
  return hour < 12 ? "greet-morning" : hour < 17 ? "greet-day" : "greet-evening";
}

const initialGreeting = greetingId();
let preloadedGreeting = hasSeenTour() ? undefined : audioFor(initialGreeting);
preloadedGreeting?.load();

export function rememberTour() {
  try { localStorage.setItem(tourKey, "1"); } catch { /* Storage may be unavailable. */ }
}

const targetFor = (name: string) => document.querySelector<HTMLElement>(`[data-tour="${name}"]`);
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

export function GuidedTour({ index, onMove, onClose, todayReady, desktop, page, practiceName,
  sampleMissing, onSample, saved, phase, message, busy, tryBox, practiceCue }: {
  index: number; onMove: (index: number) => boolean; onClose: (finished: boolean) => void;
  todayReady: boolean; desktop: boolean; page: string; practiceName?: string; sampleMissing: boolean;
  onSample: () => void; saved: boolean; phase: VoicePhase | "opening"; message: string; busy: boolean; tryBox?: boolean;
  practiceCue: MutableRefObject<(() => Promise<void>) | null>;
}) {
  const [muted, setMuted] = useState(false);
  const [starting, setStarting] = useState(false);
  const step = index < 0 ? welcome : steps[index] ?? finish;
  const viewedHome = index === 1 && page === "household";
  const showedClaim = index === 4 && page === "result";
  const atHisaab = index === 4 && page === "hisaab";
  const atAnm = index === 5 && page === "anm";
  const targetName = viewedHome ? "household-back" : showedClaim ? "claim" : atHisaab ? "hisaab" : atAnm ? "asha"
    : index === 1 ? "today-list" : index === 2 && tryBox ? "try-saying"
      : desktop && step.target === "orb" ? "orb-panel" : desktop && step.target === "earnings" ? "header-totals" : step.target;
  const title = viewedHome ? "Ghar ki jankari khul gayi" : showedClaim ? "Visit darj ho gayi" : atHisaab ? "Yahan visit ka hisaab hai" : atAnm ? "Wapas ASHA view"
    : index === 2 && practiceName ? step.title.replace("Lalita", practiceName)
      : index === 4 && !saved ? "Har visit ka hisaab" : step.title;
  const translation = viewedHome ? "Go back to Today to try recording a visit."
    : showedClaim ? "Your visit is saved. Continue to see the updated earnings."
      : atHisaab ? "See your visit incentives and claim status." : atAnm ? "Return to the ASHA view whenever you are ready."
        : index === 4 && !saved ? "See every visit's incentive here." : step.translation;
  const dialog = useRef<HTMLDialogElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const spotlight = useRef<HTMLDivElement>(null);
  const audio = useRef<Partial<Record<TourAudioId, HTMLAudioElement>>>({});
  const greeting = useRef(greetingId()).current;
  const controls = useRef<HTMLElement[]>([]);

  function readStep(id: TourAudioId) {
    return speak(tourSpeech[id], audio.current[id] ?? audioFor(id));
  }

  useLayoutEffect(() => {
    practiceCue.current = muted ? null : () => readStep("readback");
    return () => { practiceCue.current = null; };
  }, [muted, practiceCue]);

  useLayoutEffect(() => {
    const modal = dialog.current!;
    const focused = document.activeElement;
    modal.show();
    const clips = audio.current;
    if (preloadedGreeting && greeting === initialGreeting) clips[greeting] = preloadedGreeting;
    preloadedGreeting = undefined;
    for (const id of Object.keys(tourSpeech) as TourAudioId[]) {
      if (clips[id]) continue;
      const clip = clips[id] = audioFor(id);
      clip.load();
    }
    return () => {
      cancelSpeech();
      for (const clip of Object.values(clips)) {
        clip.removeAttribute("src");
        clip.load();
      }
      audio.current = {};
      modal.close();
      if (focused instanceof HTMLElement && !modal.contains(focused)) requestAnimationFrame(() => {
        if (document.activeElement === document.body) focused.focus({ preventScroll: true });
      });
    };
  }, []);

  useEffect(() => {
    if (index !== 2 || muted || phase !== "idle") return;
    const id = sampleMissing ? "orb-unavailable" : practiceClips[practiceName?.toLowerCase() ?? ""];
    if (id) void readStep(id);
  }, [index, muted, practiceName, sampleMissing]);

  useLayoutEffect(() => {
    heading.current?.focus({ preventScroll: true });
  }, [index, viewedHome, showedClaim, atHisaab, atAnm]);

  useLayoutEffect(() => {
    const panel = card.current!;
    const hole = spotlight.current!;
    const modal = dialog.current!;
    const app = modal.closest<HTMLElement>(".app")!;
    const target = targetName === "readback" ? app.querySelector<HTMLElement>(".conversation-cards") : targetFor(targetName);
    const allowed = viewedHome || atAnm ? [target]
      : index === 1 ? Array.from(app.querySelectorAll<HTMLElement>(".today-list .triage-link, .triage-done > summary"))
        : index === 2 && practiceName ? [targetFor(tryBox ? "tour-sample" : "orb")]
          : index === 3 ? [targetFor("confirm")] : index === 5 ? [target]
            : index === 4 && !showedClaim && !atHisaab ? [targetFor("earnings")] : [];
    controls.current = allowed.filter((element): element is HTMLElement => element !== null);
    const unlock = allowOnly(app, [modal, ...controls.current]);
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
      return { left: bounds.left, top: bounds.top, right: Math.max(bounds.right, featuredBounds?.right ?? 0),
        bottom: Math.max(first ? Math.min(first.bottom, bounds.top + 235) : bounds.bottom, featuredBounds?.bottom ?? 0) };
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
    const observer = new ResizeObserver(position);
    observer.observe(panel);
    observer.observe(app);
    if (target) observer.observe(target);
    if (featured) observer.observe(featured);
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, { passive: true });
    scrollPane?.addEventListener("scroll", position, { passive: true });
    return () => {
      unlock();
      observer.disconnect();
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position);
      scrollPane?.removeEventListener("scroll", position);
    };
  }, [targetName, todayReady, desktop, viewedHome, atAnm, index, practiceName, tryBox]);

  function readAt(next: number) {
    const id = next === 0 ? "today" : next === 1 ? "household" : next === 4 ? (saved ? "earnings" : "earnings-intro")
      : next === 5 ? "anm" : next === 6 ? "finish" : null;
    if (id) void readStep(id);
  }

  async function start() {
    setStarting(true);
    if (!muted) await readStep(greeting);
    if (!dialog.current?.open) return;
    setStarting(false);
    if (onMove(0) && !muted) readAt(0);
  }

  function move(next: number) {
    if (next < 0 || next > steps.length || (next === index && !showedClaim)
      || ((showedClaim || atHisaab) && phase === "speaking")) return;
    if (onMove(next) && !muted) readAt(next);
  }

  const nextStep = showedClaim ? 4 : index === 2 ? 4 : index + 1;
  const previousStep = index === 4 ? 2 : index - 1;

  useEffect(() => {
    function keys(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        if (!busy) onClose(index === steps.length);
        return;
      }
      if (!busy && index >= 0 && !atAnm && (event.key === "ArrowRight" || event.key === "ArrowLeft")) {
        event.preventDefault();
        move(event.key === "ArrowRight" ? nextStep : previousStep);
      }
      if (event.key !== "Tab") return;
      const focusable = [...controls.current, ...Array.from(card.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])]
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

  return <dialog className="tour" ref={dialog} aria-labelledby="tour-title" aria-describedby="tour-translation">
    <div className="tour-spotlight" ref={spotlight} aria-hidden="true" hidden />
    <div className="tour-blockers" aria-hidden="true"><span /><span /><span /><span /></div>
    <div className="tour-card" ref={card}>
      <div className="tour-top">
        {index >= 0 && index < steps.length && <div className="tour-progress" role="img" aria-label={`Step ${index + 1} of ${steps.length}`}>
          {steps.map(({ target }, i) => <span key={target} className={i === index ? "tour-dot--current" : undefined} />)}
          <span className="tour-step-number">{index + 1}/{steps.length}</span>
        </div>}
        <button className="tour-mute" type="button" aria-label="Awaaz band karein" aria-pressed={muted} onClick={() => {
          setMuted(!muted);
          if (!muted) cancelSpeech();
          else if (!starting && !viewedHome && !showedClaim && !atHisaab && !atAnm) readAt(index);
        }}>{muted ? "Awaaz band" : "Awaaz chalu"}</button>
      </div>
      <h2 id="tour-title" aria-live="polite" ref={heading} tabIndex={-1}>{index < 0 ? greetingTitles[greeting] : title}</h2>
      {index < 0 && <p>{welcome.title}</p>}
      <p id="tour-translation" lang="en">{translation}</p>
      {index === 2 && practiceName && <p>Is abhyas mein routine BP jaanch darj hogi.</p>}
      {index === 2 && sampleMissing && <p role="status">Abhi koi routine sample baaki nahi hai.</p>}
      {index === 2 && phase === "listening" && <p role="status">Sun rahi hoon…</p>}
      {(index === 2 || index === 3) && message && <p role="status">{message}</p>}
      {index === 2 && practiceName && !tryBox && phase !== "listening" && phase !== "opening" &&
        <button className="button button--outline tour-example" type="button" disabled={busy} onClick={onSample}>Mic nahi? Yeh sample chalaiye</button>}
      <div className="tour-controls">
        {index < 0 ? <>
          <button className="button button--outline" type="button" onClick={() => onClose(false)}>Baad mein</button>
          <button className="button button--gold" type="button" disabled={starting} onClick={() => void start()}>Namaste Didi! Shuru karein</button>
        </> : atAnm ? <>
          <button className="button button--outline" type="button" onClick={() => onClose(false)}>Band karein</button>
          <button className="button button--gold" type="button" onClick={() => targetFor("asha")?.click()}>Wapas</button>
        </> : viewedHome || showedClaim || atHisaab ? <>
          <button className="button button--outline" type="button" disabled={busy} onClick={() => onClose(false)}>Band karein</button>
          <button className="button button--gold" type="button" disabled={busy || (!viewedHome && phase === "speaking")}
            onClick={() => move(viewedHome ? 2 : nextStep)}>{viewedHome ? "Wapas" : "Aage"}</button>
        </> : index === steps.length ? <>
          <button className="button button--outline" type="button" onClick={() => move(index - 1)}>Peeche</button>
          <button className="button button--gold" type="button" onClick={() => onClose(true)}>Theek hai</button>
        </> : <>
          <button className="button button--outline" type="button" disabled={busy} onClick={() => onClose(false)}>Band karein</button>
          <button className="button button--outline" type="button" disabled={busy || index === 0} onClick={() => move(previousStep)}>Peeche</button>
          <button className="button button--gold" type="button" disabled={busy} onClick={() => move(nextStep)}>{index === 0 || index === 4 ? "Aage" : "Chhod kar aage"}</button>
        </>}
      </div>
    </div>
  </dialog>;
}
