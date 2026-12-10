// Camera scan that picks the app: ASHA or Supervisor.
// Matching runs on the device (face-match.ts). Only descriptors are kept; no frame is stored or uploaded.
import { lazy, Suspense, useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { bornFromOrb, Threads } from "./born";
import { enrolFace, loadFaceModels, scanFace, setSignedIn, signedInName } from "./face-match";
import "./face.css";
import { getActiveLang, readSavedLang, setActiveLang, t, type Lang } from "./i18n";
import { flyOrb, IntroWords, LangSwitch, playClip, spokenName, stopClip, useIntro } from "./intro";
import { LivingOrb, type OrbState } from "./orb";
import { hearMic, orbLevel } from "./speech-meter";
import { applyTextScale, Icon, readTextScale } from "./ui";
import { listenOnce, speak, stopListening } from "./voice";

const Supervisor = lazy(() => import("./supervisor").then((m) => ({ default: m.Supervisor })));

export type Role = "asha" | "supervisor";
const ROLES: readonly Role[] = ["asha", "supervisor"];
const ROLE_KEY = "asha-didi:role";
const NEXT_KEY = "asha-didi:face-next";
const SWITCH_EVENT = "asha-didi:switch-user";
const GREETED_KEY = "asha-didi:greeted"; // per session: later launches greet with a quick scan
const MIN_SCAN_MS = 2_000;
const FOUND_MS = 2_600;
const LONG_PRESS_MS = 800;

const read = (key: string) => { try { return localStorage.getItem(key); } catch { return null; } };
const write = (key: string, value: string) => { try { localStorage.setItem(key, value); } catch { /* storage unavailable */ } };
const forget = (key: string) => { try { localStorage.removeItem(key); } catch { /* storage unavailable */ } };

function readRole(): Role | null {
  const stored = read(ROLE_KEY);
  if (stored === "asha" || stored === "supervisor") return stored;
  // Installs from before roles existed have already done the tour: they stay in the ASHA app.
  return stored === null && read("asha-didi:tour-seen") === "1" ? "asha" : null;
}

export function switchUser() {
  write(ROLE_KEY, "scan");
  setSignedIn(null);
  window.history.replaceState(null, "", "#/");
  window.dispatchEvent(new Event(SWITCH_EVENT));
}

// The presenter's override for the next scan result; null means the face decides.
const forcedProfile = (): Role | null => {
  const next = read(NEXT_KEY);
  return next === "asha" || next === "supervisor" ? next : null;
};

let pressTimer = 0;
let pressedAt = 0;
const endPress = () => { window.clearTimeout(pressTimer); pressedAt = 0; };
const toggleForced = () => {
  pressedAt = 0;
  const next: Role = forcedProfile() === "supervisor" ? "asha" : "supervisor";
  write(NEXT_KEY, next);
  navigator.vibrate?.(next === "asha" ? 80 : [80, 80, 80, 80, 80]);
};
/** Presenter's hidden control: spread on the orb. Overrides the next scan: one buzz = ASHA, three = the Supervisor. */
export const profileLongPress = {
  onPointerDown: (event: { timeStamp: number }) => {
    endPress();
    pressedAt = event.timeStamp;
    pressTimer = window.setTimeout(toggleForced, LONG_PRESS_MS);
  },
  // While the face models load, the release can be handled before the late timer: count the hold itself.
  onPointerUp: (event: { timeStamp: number }) => {
    if (pressedAt && event.timeStamp - pressedAt >= LONG_PRESS_MS) toggleForced();
    endPress();
  },
  onPointerLeave: endPress,
  onPointerCancel: endPress,
  onContextMenu: (event: { preventDefault: () => void }) => event.preventDefault(),
};

const roleName = (role: Role) => t(role === "asha" ? "profileAsha" : "profileSupervisor");
const roleLabel = (role: Role) => t(role === "asha" ? "navAsha" : "navAnm");
const greeting = (role: Role, name: string, lang?: Lang) => t(role === "asha" ? "greetAsha" : "greetSupervisor", { name }, lang);
// The two seeded people have a baked greeting.
const greetingClip = (name: string) => (/sunita|सुनीता/i.test(name) ? "sunita" : /sushila|सुशीला/i.test(name) ? "sushila" : null);
const heardRole = (heard: string): Role | null =>
  /supervisor|\banm\b|सुपरवाइ|एएनएम/i.test(heard.normalize("NFC")) ? "supervisor" : /\basha\b|आशा/i.test(heard) ? "asha" : null;

const greeted = () => { try { return sessionStorage.getItem(GREETED_KEY) === "1"; } catch { return true; } };

function FaceScan({ onRole, fallback }: { onRole: (role: Role) => void; fallback?: Role }) {
  const video = useRef<HTMLVideoElement>(null);
  const orbBox = useRef<HTMLDivElement>(null);
  // She says hello and shows what she does before asking for the camera; a tap skips. Only the quick scan of a
  // device that already knows its person goes straight to the camera.
  const [started, setStarted] = useState(!!fallback);
  const opening = useIntro(!started);
  const [, setLangTick] = useState(0);
  const [name, setName] = useState("");
  const [hearing, setHearing] = useState(false);
  const [heard, setHeard] = useState("");
  const [typing, setTyping] = useState(false);
  const turn = useRef(0); // a newer turn drops the one still listening
  // On a PC the new face is a judge trying the Supervisor side.
  const [judge] = useState(() => window.matchMedia("(min-width: 1024px)").matches);
  // Load the face models while she talks, so the first scan does not spend its 6 s loading them.
  useEffect(() => { void loadFaceModels().catch(() => {}); }, []);
  const [step, setStep] = useState<"camera" | "scanning" | "denied" | "pick" | "new" | "found">("camera");
  const [found, setFound] = useState<{ role: Role; name: string } | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!started) return;
    let live = true;
    let stream: MediaStream | undefined;
    const stopCamera = () => stream?.getTracks().forEach((track) => track.stop());
    void loadFaceModels().catch(() => {}); // warm up while the permission prompt is open; the scan reports failures
    void (async () => {
      try {
        try {
          stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" }, audio: false });
        } catch {
          // Blocked, busy or missing: say so and offer one retry, then the role picker.
          if (live) setStep(attempt ? "pick" : "denied");
          return;
        }
        const element = video.current;
        if (!live || !element) return stopCamera();
        element.srcObject = stream;
        await element.play();
        setStep("scanning");
        const started = performance.now();
        const result = await scanFace(element, () => live && !forcedProfile());
        await new Promise((resolve) => window.setTimeout(resolve, MIN_SCAN_MS - (performance.now() - started)));
        stopCamera();
        if (!live) return;
        const forced = forcedProfile();
        const match = forced ? { role: forced, name: roleName(forced) } : result;
        if (match && match !== "new") {
          if (!forced) setSignedIn(match);
          setFound(match);
          setStep("found");
        } else setStep(match === "new" ? "new" : "pick");
      } catch {
        stopCamera();
        if (live) setStep("pick");
      }
    })();
    return () => { live = false; stopCamera(); };
  }, [attempt, started]);

  useEffect(() => {
    if (!found) return;
    const timer = window.setTimeout(() => finish(found.role), FOUND_MS);
    return () => window.clearTimeout(timer);
  }, [found]);

  function finish(role: Role) {
    const orb = orbBox.current?.firstElementChild;
    if (orb) flyOrb(orb.getBoundingClientRect(), role === "asha" ? ".mic-button .mic-face" : ".supervisor-header .brand img");
    onRole(role);
  }

  // A later launch never stops at a question: an unknown face or a blocked camera keeps the last role.
  useEffect(() => {
    if (fallback && (step === "pick" || step === "new" || step === "denied")) finish(fallback);
  }, [step]);

  async function listen() {
    setHearing(true);
    setHeard("");
    try {
      // the speech engine's own notice is not her words
      return await listenOnce({ onPartial: (text) => setHeard(text.startsWith("आवाज़ पहचान") ? "" : text), onLevel: hearMic });
    } catch {
      return ""; // no mic or nothing heard: the name can be typed and the lobes tapped
    } finally {
      setHearing(false);
      orbLevel.current = 0;
    }
  }
  // Voice first: after the question she hears the name, then which lobe.
  async function converse(after?: Promise<unknown>) {
    const mine = ++turn.current;
    await after;
    if (mine !== turn.current) return;
    if (step === "new" && !name.trim()) {
      const said = spokenName(await listen());
      if (mine !== turn.current || !said) return;
      setName(said);
    }
    const role = heardRole(await listen());
    if (mine === turn.current && role && (!judge || step !== "new" || role === "supervisor")) void chooseRef.current(role);
  }
  useEffect(() => {
    if (step === "denied" && !fallback) void playClip("denied");
    if (fallback || (step !== "new" && step !== "pick")) return;
    void converse(step === "new" ? playClip(judge ? "new-judge" : "new-phone") : undefined);
    return () => { turn.current++; stopListening(); stopClip(); };
  }, [step]);
  useEffect(() => {
    const clip = found && greetingClip(found.name);
    if (clip) void playClip(clip);
  }, [found]);

  const title = found ? greeting(found.role, found.name)
    : step === "denied" ? t("faceDenied") : step === "pick" ? t("faceWho") : step === "new" ? t(judge ? "introJudgeAsk" : "faceNew")
      : step === "scanning" ? t("faceLook") : t("faceNeedCamera");
  const choosing = step === "pick" || step === "new";
  const scanning = started && (step === "camera" || step === "scanning");
  const orb: { state: OrbState; size: number } = !started ? opening.orb
    : found ? { state: "roleSelect", size: 300 }
      : step === "denied" ? { state: "thinking", size: 220 }
        // hearing the name is one orb; choosing is its two lobes (a judge on the PC has only one choice)
        : step === "new" ? { state: hearing && !name.trim() ? "listening" : judge ? "welcome" : "roleSelect", size: 300 }
          : step === "pick" ? { state: "roleSelect", size: 340 } : { state: "morphToMic", size: 200 };
  // In the "new" state, picking a role also enrols the face just scanned.
  const choose = async (role: Role) => {
    if (step !== "new") return finish(role);
    stopListening();
    const said = name.trim();
    turn.current++;
    await enrolFace(said || roleName(role), role).catch(() => false);
    if (!said) return finish(role);
    setFound({ role, name: said });
    setStep("found");
    if (!greetingClip(said)) void speak(greeting(role, said, "hi")).catch(() => {}); // live voice when online, caption only offline
  };
  const chooseRef = useRef(choose);
  chooseRef.current = choose;

  return <main className="face" onPointerUp={(event) => {
    if (!started && !(event.target as Element).closest("button, [data-slot]")) opening.skip();
  }}>
    {!fallback && <LangSwitch onChange={() => setLangTick((n) => n + 1)} />}
    {!started && opening.muted && <button type="button" className="intro-sound" aria-label={t("introSound")} onClick={opening.replay}><Icon name="mute" /></button>}
    {(!started || found || step === "new") && <Threads orb=".face-orb" chips=".face .born" />}
    <div ref={orbBox} className={`face-orb${scanning ? " face-orb--ring" : ""}${found || choosing ? " face-orb--lobes" : ""}`} data-slot="orb-intro" {...profileLongPress}
      {...(choosing && !fallback ? {
        role: "button", tabIndex: 0, "aria-label": t(step === "new" ? "faceSayName" : "faceWho"),
        onClick: () => { if (!hearing) void converse(); },
        onKeyDown: (event: { key: string }) => { if (event.key === "Enter" && !hearing) void converse(); },
      } : { "aria-hidden": true })}>
      <LivingOrb state={orb.state} size={judge && !started ? Math.round(orb.size * 1.25) : orb.size} level={hearing ? orbLevel : opening.level}
        paused={step === "scanning"} /* hidden then: the GPU and CPU belong to face matching */ />
    </div>
    {!started ? <IntroWords beat={opening.beat} onCamera={() => setStarted(true)} /> : <>
      <h1 aria-live="polite">{title}</h1>
      <div className={`face-oval face-oval--${step}`} hidden={!!found || step === "denied" || choosing}>
        <video ref={video} muted playsInline aria-hidden="true" />
        <svg className="face-ring" viewBox="0 0 100 133" preserveAspectRatio="none" aria-hidden="true">
          <ellipse cx="50" cy="66.5" rx="48" ry="64.5" />
          <ellipse className="face-ring-trace" cx="50" cy="66.5" rx="48" ry="64.5" pathLength="100" />
        </svg>
        {step === "scanning" && <span className="face-dots" />}
      </div>
      {found && <>
        <div className="face-lobes">{ROLES.map((role) => <span key={role}
          className={`face-lobe face-lobe--${role}${role === found.role ? " face-lobe--match" : ""}`}>{roleLabel(role)}</span>)}</div>
        <div ref={bornFromOrb} className="born fact-chip face-chip" style={{ "--wait": "250ms" } as CSSProperties}>
          <span className="tick"><Icon name="check" size={15} /></span>
          <span><strong>{found.name}, {roleLabel(found.role)}</strong><small>{t("faceRecognised")}</small></span>
        </div>
      </>}
      {step === "denied" && <>
        <p>{t("faceDeniedBody")}</p>
        <button type="button" className="button button--gold" onClick={() => { setStep("camera"); setAttempt(attempt + 1); }}>{t("faceRetry")}</button>
        {/* A permanently blocked camera must not lock anyone out of the app. */}
        <button type="button" className="text-button" onClick={() => setStep("pick")}>{t("faceSkip")}</button>
      </>}
      {choosing && <div className={`face-choices${judge && step === "new" ? " face-choices--one" : ""}`}>
        {ROLES.filter((role) => !(judge && step === "new") || role === "supervisor").map((role) => <button key={role} type="button"
          className={`face-choice face-choice--${role}`} data-role={role} onClick={() => void choose(role)}>
          {step === "new" ? <strong>{roleLabel(role)}</strong> : <><strong>{roleName(role)}</strong><span>{roleLabel(role)}</span></>}
        </button>)}
      </div>}
      {choosing && hearing && <p className="face-heard" aria-live="polite">{heard || t("voiceListening")}</p>}
      {step === "new" && <>
        {name.trim() && <div ref={bornFromOrb} className="born fact-chip face-chip">
          <span className="tick"><Icon name="check" size={15} /></span><strong>{name}</strong>
        </div>}
        {typing
          ? <input className="face-field" value={name} onChange={(event) => setName(event.target.value)} maxLength={60} autoComplete="off" autoFocus
            placeholder={t("faceNameHint")} aria-label={t("faceNameHint")} />
          : <button type="button" className="text-button face-quiet" onClick={() => { turn.current++; stopListening(); stopClip(); setTyping(true); }}>{t("faceTypeName")}</button>}
        <button type="button" className="text-button face-quiet" onClick={() => setStep("pick")}>{t("faceNoSave")}</button>
      </>}
    </>}
  </main>;
}

/** The one hook-in: face scan until a role is known, then that role's app. `#/anm` always opens the Supervisor app. */
export function RoleGate({ asha }: { asha: ReactNode }) {
  const [role, setRole] = useState(readRole);
  const [anmLink, setAnmLink] = useState(() => window.location.hash === "#/anm");
  const [quick, setQuick] = useState(() => !!role && !anmLink && !greeted() && !!signedInName(role));

  useEffect(() => {
    const navigate = () => setAnmLink(window.location.hash === "#/anm");
    const rescan = () => { setAnmLink(false); setQuick(false); setRole(null); };
    window.addEventListener("hashchange", navigate);
    window.addEventListener(SWITCH_EVENT, rescan);
    return () => {
      window.removeEventListener("hashchange", navigate);
      window.removeEventListener(SWITCH_EVENT, rescan);
    };
  }, []);

  if (role === "asha" && !anmLink && !quick) return asha;
  setActiveLang(readSavedLang() ?? getActiveLang());
  applyTextScale(readTextScale());
  if (!quick && (anmLink || role === "supervisor")) return <Suspense fallback={null}><Supervisor /></Suspense>;
  return <FaceScan fallback={quick ? role ?? undefined : undefined} onRole={(next) => {
    write(ROLE_KEY, next);
    forget(NEXT_KEY);
    try { sessionStorage.setItem(GREETED_KEY, "1"); } catch { /* storage unavailable */ }
    setQuick(false);
    setRole(next);
  }} />;
}
