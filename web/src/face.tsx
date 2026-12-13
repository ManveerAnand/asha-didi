// Camera scan that picks the app: ASHA or Supervisor.
// Matching runs on the device (face-match.ts). Only descriptors are kept; no frame is stored or uploaded.
import { lazy, Suspense, useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { apiUrl, isNativeApp } from "./api-base";
import { bornFromOrb, Threads } from "./born";
import { isGeminiMode, isLocalOnlyMode } from "./engine";
import { enrolFace, isNewDevice, loadFaceModels, scanFace, setSignedIn, signedInName, type ScanStage } from "./face-match";
import "./face.css";
import { getActiveLang, readSavedLang, setActiveLang, t, type Lang } from "./i18n";
import { flyOrb, IntroStory, LangSwitch, playClip, StoryScene, stopClip, useIntro, useStory } from "./intro";
import { LivingOrb, type OrbState } from "./orb";
import { hearMic, orbLevel } from "./speech-meter";
import { heardRole, heardYes, renamed, spelledName, spokenName } from "./spoken";
import { applyTextScale, Icon, readTextScale } from "./ui";
import { cancelSpeech, listenOnce, speak, stopListening } from "./voice";

const Supervisor = lazy(() => import("./supervisor").then((m) => ({ default: m.Supervisor })));

const BLANK_POSTER = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";

export type Role = "asha" | "supervisor";
const ROLES: readonly Role[] = ["asha", "supervisor"];
const ROLE_KEY = "asha-didi:role";
const NEXT_KEY = "asha-didi:face-next";
const SWITCH_EVENT = "asha-didi:switch-user";
const GREETED_KEY = "asha-didi:greeted"; // per session: later launches greet with a quick scan
const MIN_SCAN_MS = 2_000;
const FOUND_MS = 2_600;
const GREET_MAX_MS = 7_000; // a slow voice never holds her on the greeting longer than this
const LONG_PRESS_MS = 800;

const read = (key: string) => { try { return localStorage.getItem(key); } catch { return null; } };
const write = (key: string, value: string) => { try { localStorage.setItem(key, value); } catch { /* storage unavailable */ } };
const forget = (key: string) => { try { localStorage.removeItem(key); } catch { /* storage unavailable */ } };

export function readRole(): Role | null {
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
// With no name it is a plain "नमस्ते दीदी!".
const greeting = (role: Role, name: string, lang?: Lang) => t(role === "asha" ? "greetAsha" : "greetSupervisor", { name }, lang).replace(/\s{2,}/g, " ");
// The two seeded people have a baked greeting.
const greetingClip = ({ role, name }: { role: Role; name: string }) => (role === "asha" && /^(sunita|सुनीता)$/i.test(name) ? "sunita"
  : role === "supervisor" && /^(sushila|सुशीला)$/i.test(name) ? "sushila" : null);

// Fetched through /api/tts as soon as the name is known, so the greeting starts without a gap.
const greetings = new Map<string, Promise<HTMLAudioElement | undefined>>();
function greetingAudio(text: string) {
  if (isLocalOnlyMode() || !navigator.onLine) return Promise.resolve(undefined);
  let audio = greetings.get(text);
  if (!audio) {
    audio = fetch(apiUrl("/api/tts"), {
      method: "POST", headers: { "Content-Type": "application/json" }, signal: AbortSignal.timeout(6_000),
      body: JSON.stringify({ text, lang: "hi-IN", ...(isGeminiMode() && { engine: "gemini" }) }),
    }).then(async (response) => (response.ok ? new Audio(URL.createObjectURL(await response.blob())) : undefined))
      .catch(() => undefined);
    greetings.set(text, audio);
    void audio.then((got) => { if (!got) greetings.delete(text); });
  }
  return audio;
}

const greeted = () => { try { return sessionStorage.getItem(GREETED_KEY) === "1"; } catch { return true; } };

// On the website a page reload replays the demo: "already signed in this session" is forgotten and the story is forced for this load.
// Nothing is deleted (role, user, faces, village), so the same face goes straight back in. The app has no reload button.
// shortcut: a hard refresh and a normal one look the same to the browser, and back/forward (bfcache) is not a reload.
const reloaded = !isNativeApp() && (performance.getEntriesByType?.("navigation")[0] as PerformanceNavigationTiming | undefined)?.type === "reload";
if (reloaded) { try { sessionStorage.removeItem(GREETED_KEY); } catch { /* storage unavailable */ } }

function FaceScan({ onRole, fallback, onStranger, switched, replay }: { onRole: (role: Role) => void; fallback?: Role; onStranger?: () => void; switched?: boolean; replay?: boolean }) {
  const video = useRef<HTMLVideoElement>(null);
  const orbBox = useRef<HTMLDivElement>(null);
  // A new launch always starts asleep. A device that has never signed anyone in gets the story on her wake; a device that
  // knows someone gets one greeting (the camera button is always there). "Switch user" (who has heard it all) and the
  // claims link opened mid-session go straight to the camera.
  const [started, setStarted] = useState(() => !!switched || (!!fallback && greeted()));
  // Only a new launch with no role or user saved needs the face store to tell: null until it has.
  const [fresh, setFresh] = useState<boolean | null>(() => (replay ? true : readRole() || read(ROLE_KEY) ? false : null));
  useEffect(() => { if (fresh === null) void isNewDevice().then(setFresh); }, []);
  const [asked, setAsked] = useState(false); // "dikhao aap kya karti ho": a known device is told the story too
  const opening = useIntro(!started && fresh === false && !asked, () => { stopClip(); setStarted(true); }, () => setAsked(true));
  const story = useStory(!started && (fresh === true || asked), asked);
  const intro = fresh || asked ? story : opening;
  const [, setLangTick] = useState(0);
  const [name, setName] = useState("");
  const [hearing, setHearing] = useState(false);
  const [heard, setHeard] = useState("");
  const [typing, setTyping] = useState(false);
  const [named, setNamed] = useState(false); // the name is in: only now is the role asked
  const turn = useRef(0); // a newer turn drops the one still listening
  // On a PC the new face is a judge trying the Supervisor side.
  const [judge] = useState(() => window.matchMedia("(min-width: 1024px)").matches);
  // Load the face models while she talks, so the first scan does not spend its 6 s loading them.
  useEffect(() => { void loadFaceModels().catch(() => {}); }, []);
  const [step, setStep] = useState<"camera" | "scanning" | "denied" | "pick" | "new" | "found">("camera");
  const [scanStage, setScanStage] = useState<ScanStage>("warming");
  const [found, setFound] = useState<{ role: Role; name: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const faceMissed = useRef(false);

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
          if (live) { faceMissed.current = !!attempt; setStep(attempt ? "pick" : "denied"); }
          return;
        }
        const element = video.current;
        if (!live || !element) return stopCamera();
        element.srcObject = stream;
        await element.play();
        setStep("scanning");
        const started = performance.now();
        const result = await scanFace(element, () => live && !forcedProfile(), (stage) => { if (live) setScanStage(stage); });
        await new Promise((resolve) => window.setTimeout(resolve, MIN_SCAN_MS - (performance.now() - started)));
        stopCamera();
        if (!live) return;
        const forced = forcedProfile();
        const match = forced ? { role: forced, name: roleName(forced) } : result;
        if (match && match !== "new") {
          if (!forced) setSignedIn(match);
          setFound(match);
          setStep("found");
        } else { faceMissed.current = match !== "new"; setStep(match === "new" ? "new" : "pick"); }
      } catch {
        stopCamera();
        if (live) { faceMissed.current = true; setStep("pick"); }
      }
    })();
    return () => { live = false; stopCamera(); };
  }, [attempt, started]);

  function finish(role: Role) {
    const orb = orbBox.current?.firstElementChild;
    if (orb) flyOrb(orb.getBoundingClientRect(), role === "asha" ? ".mic-button .mic-face" : ".supervisor-header .brand img");
    onRole(role);
  }

  // A later launch lets in only a recognised face. A stranger, or no face at all, goes on to the new-face questions;
  // only a blocked camera keeps the last role, greeted by name, so a broken camera never locks her out.
  useEffect(() => {
    if (!fallback) return;
    if (step === "pick" || step === "new") onStranger?.();
    else if (step === "denied") setFound({ role: fallback, name: signedInName(fallback) ?? "" });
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
  const takeName = (next: string) => {
    setName(next);
    setNamed(true);
    // fetch the likely greeting now; the other role's is fetched if she is picked
    void greetingAudio(greeting(judge ? "supervisor" : "asha", next, "hi"));
  };
  // Voice first: the name (spelled out if she likes), then, as its own question, the role.
  async function converse(question?: () => Promise<unknown>) {
    const mine = ++turn.current;
    await question?.();
    while (mine === turn.current) {
      const said = await listen();
      if (mine !== turn.current || !said) return; // silence: a tap on the orb asks her to listen again
      if (step === "new" && !named) {
        const next = spelledName(said) || spokenName(said);
        if (next) return takeName(next);
        continue;
      }
      // "naam galat hai" / "mera naam Manveer hai" on the role question: back to the name, not a role
      const fix = step === "new" ? renamed(said) : null;
      if (fix === "") return setNamed(false);
      if (fix) {
        takeName(fix);
        return void converse(() => speak(`${fix} जी, ${t(judge ? "faceRoleOffer" : "faceRoleAsk", undefined, "hi")}`).catch(() => {}));
      }
      const role = heardRole(said) ?? (judge && step === "new" && heardYes(said) ? "supervisor" : null);
      if (role) return void chooseRef.current(role);
      const spelled = step === "new" ? spelledName(said) : "";
      if (spelled) takeName(spelled);
    }
  }
  // Her name comes first, so a misheard name is caught here and spelled out again.
  const askRole = () => speak(`${name.trim()} जी, ${t(judge ? "faceRoleOffer" : "faceRoleAsk", undefined, "hi")}`).catch(() => {});
  useEffect(() => {
    if (step === "denied" && !fallback) void playClip("denied");
    if (fallback || typing || (step !== "new" && step !== "pick")) return;
    // the picker reached because no face was seen says so and asks; one she chose herself just listens
    void converse(step === "pick" ? (faceMissed.current ? () => playClip("who") : undefined) : named ? askRole : () => playClip("new-phone"));
    return () => { turn.current++; stopListening(); stopClip(); cancelSpeech(); };
  }, [step, named, typing]);
  // The greeting is spoken, and she moves on once it has been heard. Offline it is the caption alone.
  useEffect(() => {
    if (!found) return;
    let live = true;
    const wait = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));
    const text = greeting(found.role, found.name, "hi");
    const clip = greetingClip(found);
    const said = clip ? playClip(clip)
      : navigator.onLine ? greetingAudio(text).then((audio) => { if (live) return speak(text, audio); }) : undefined;
    void Promise.race([Promise.all([said, wait(FOUND_MS)]), wait(GREET_MAX_MS)]).then(() => { if (live) finish(found.role); });
    return () => { live = false; };
  }, [found]);

  const title = found ? greeting(found.role, found.name)
    : step === "denied" ? t("faceDenied") : step === "pick" ? t("faceWho") : step === "new" ? t(!named ? "faceNew" : judge ? "faceRoleOffer" : "faceRoleAsk")
      : step === "scanning" ? t("faceLook") : t("faceNeedCamera");
  const asking = step === "pick" || step === "new";
  const choosing = step === "pick" || (step === "new" && named); // the two lobes
  const scanning = started && (step === "camera" || step === "scanning");
  const orb: { state: OrbState; size: number } = !started ? { state: intro.orb, size: judge ? 440 : 320 }
    : found ? { state: "roleSelect", size: 300 }
      : step === "denied" ? { state: "thinking", size: 220 }
        // hearing the name is one orb; choosing the role is its two lobes
        : step === "new" ? { state: named ? "roleSelect" : hearing ? "listening" : "welcome", size: 300 }
          : step === "pick" ? { state: "roleSelect", size: 340 } : { state: "morphToMic", size: 200 };
  // In the "new" state, picking a role also enrols the face just scanned.
  const choose = async (role: Role) => {
    if (step !== "new") return finish(role);
    turn.current++;
    stopListening();
    cancelSpeech();
    const said = named ? name.trim() : "";
    await enrolFace(said || roleName(role), role).catch(() => false);
    if (!said) return finish(role);
    setFound({ role, name: said });
    setStep("found");
  };
  const chooseRef = useRef(choose);
  chooseRef.current = choose;

  const scene = started ? "" : ` face--intro${intro.scene && ` face--${intro.scene}`}`;
  // the judge on the PC is offered the Supervisor first; both roles stay possible
  const roles = judge && step === "new" ? [...ROLES].reverse() : ROLES;

  return <main className={`face${scene}`} onPointerUp={(event) => {
    if (started || fresh === null || (event.target as Element).closest("button")) return;
    if (!(event.target as Element).closest("[data-slot]")) intro.tap();
  }}>
    {!fallback && <LangSwitch onChange={() => setLangTick((n) => n + 1)} />}
    {!started && intro.muted && <button type="button" className="intro-sound" aria-label={t("introSound")} onClick={intro.replay}><Icon name="mute" /></button>}
    {!started && <Threads orb=".face-orb" chips=".face .live .fact.is-born:not(.is-snapped) > .fact-chip" />}
    <div ref={orbBox} className={`face-orb${scanning ? " face-orb--ring" : ""}${found || choosing ? " face-orb--lobes" : ""}`} data-slot="orb-intro" {...profileLongPress}
      {...(asking && !fallback ? {
        role: "button", tabIndex: 0, "aria-label": t(choosing ? "faceWho" : "faceSayName"),
        onClick: () => { if (!hearing) void converse(); },
        onKeyDown: (event: { key: string }) => { if (event.key === "Enter" && !hearing) void converse(); },
      } : { "aria-hidden": true })}>
      <LivingOrb state={orb.state} size={orb.size} level={hearing || (!started && intro.phase === "listening") ? orbLevel : intro.level}
        paused={step === "scanning"} /* hidden then: the GPU and CPU belong to face matching */ />
    </div>
    {!started ? fresh === null ? null : fresh || asked ? <StoryScene opening={story} onCamera={() => { stopClip(); setStarted(true); }} />
      : <IntroStory opening={opening} onCamera={() => { stopClip(); setStarted(true); }} /> : <>
      <h1 aria-live="polite">{title}</h1>
      <div className={`face-oval face-oval--${step}${step === "scanning" ? ` face-oval--${scanStage}` : ""}`} hidden={!!found || step === "denied" || asking}>
        {/* A blank poster hides the WebView's grey play-button placeholder; the video fades in once frames arrive. */}
        <video ref={video} muted playsInline aria-hidden="true" poster={BLANK_POSTER}
          onPlaying={(event) => event.currentTarget.classList.add("is-live")} />
        <svg className="face-ring" viewBox="0 0 100 133" preserveAspectRatio="none" aria-hidden="true">
          <ellipse cx="50" cy="66.5" rx="48" ry="64.5" />
          <ellipse className="face-ring-trace" cx="50" cy="66.5" rx="48" ry="64.5" pathLength="100" />
          {scanning && <ellipse className="face-ring-orbit" cx="50" cy="66.5" rx="48" ry="64.5" pathLength="100" />}
        </svg>
        {step === "scanning" && <span className="face-dots" />}
      </div>
      {/* The wait is the models loading on a slow phone: always say what is happening. */}
      {scanning && <p className="face-status" key={step === "scanning" ? scanStage : "camera"} aria-live="polite">
        {t(step === "camera" ? "faceStageCamera" : scanStage === "warming" ? "faceStageWarming" : scanStage === "looking" ? "faceStageLooking" : "faceStageSeen")}
      </p>}
      {/* Said in words only, never spoken: the face is kept as 128 numbers, not as a picture. */}
      {scanning && <p className="face-privacy"><Icon name="lock" size={18} /><span><strong>{t("facePrivacyTitle")}</strong> {t("facePrivacyBody")}</span></p>}
      {found && <div ref={bornFromOrb} className={`born fact-chip face-chip face-result face-result--${found.role}`} style={{ "--wait": "250ms" } as CSSProperties}>
        <span className="tick"><Icon name="check" size={15} /></span>
        <span><strong>{found.name}</strong><small>{roleLabel(found.role)}</small></span>
      </div>}
      {step === "denied" && <>
        <p>{t("faceDeniedBody")}</p>
        <button type="button" className="button button--gold" onClick={() => { setStep("camera"); setAttempt(attempt + 1); }}>{t("faceRetry")}</button>
        {/* A permanently blocked camera must not lock anyone out of the app. */}
        <button type="button" className="text-button" onClick={() => setStep("pick")}>{t("faceSkip")}</button>
      </>}
      {/* a tap on the name fixes it by typing */}
      {step === "new" && named && !typing && <button type="button" ref={bornFromOrb} key={name} className="born fact-chip face-chip"
        aria-label={t("faceTypeName")} onClick={() => setTyping(true)}>
        <span className="tick"><Icon name="check" size={15} /></span><strong>{name}</strong>
      </button>}
      {choosing && <div className="face-choices">
        {roles.map((role) => <button key={role} type="button"
          className={`face-choice face-choice--${role}`} data-role={role} onClick={() => void choose(role)}>
          {step === "new" ? <strong>{roleLabel(role)}</strong> : <><strong>{roleName(role)}</strong><span>{roleLabel(role)}</span></>}
        </button>)}
      </div>}
      {asking && hearing && <p className="face-heard" aria-live="polite">{heard || t("voiceListening")}</p>}
      {step === "new" && <>
        <p className="face-quiet">{t(named ? "faceSpellHint" : "faceSaveNote")}</p>
        {typing
          ? <form className="face-type" onSubmit={(event) => { event.preventDefault(); if (name.trim()) { takeName(name.trim()); setTyping(false); } }}>
            <input className="face-field" value={name} onChange={(event) => setName(event.target.value)} maxLength={60} autoComplete="off" autoFocus
              placeholder={t("faceNameHint")} aria-label={t("faceNameHint")} />
            <button type="submit" className="button button--gold" disabled={!name.trim()}>{t("faceNameNext")}</button>
          </form>
          : <button type="button" className="text-button face-quiet" onClick={() => setTyping(true)}>{t("faceTypeName")}</button>}
        <button type="button" className="text-button face-quiet" onClick={() => setStep("pick")}>{t("faceNoSave")}</button>
      </>}
    </>}
  </main>;
}

/** The one hook-in: face scan until a role is known, then that role's app. `#/anm` needs a supervisor face (or a supervisor already scanned this session). */
export function RoleGate({ asha }: { asha: ReactNode }) {
  const [role, setRole] = useState(readRole);
  const [anmLink, setAnmLink] = useState(() => window.location.hash === "#/anm");
  const [quick, setQuick] = useState(() => !!role && !greeted() && !!signedInName(role));
  const [switched, setSwitched] = useState(false); // Settings > switch user: scan now, no welcome speech
  const [replay, setReplay] = useState(reloaded); // only the first scan after a website reload tells the story
  // An ASHA device opening the claims link is scanned again, whatever the session says: the claims are not hers.
  const scanQuick = quick || (anmLink && role !== "supervisor" && !!role && !!signedInName(role));

  useEffect(() => {
    const navigate = () => setAnmLink(window.location.hash === "#/anm");
    const rescan = () => { setAnmLink(false); setQuick(false); setReplay(false); setSwitched(true); setRole(null); };
    window.addEventListener("hashchange", navigate);
    window.addEventListener(SWITCH_EVENT, rescan);
    return () => {
      window.removeEventListener("hashchange", navigate);
      window.removeEventListener(SWITCH_EVENT, rescan);
    };
  }, []);

  if (role === "asha" && !anmLink && !scanQuick) return asha;
  setActiveLang(readSavedLang() ?? getActiveLang());
  applyTextScale(readTextScale());
  if (!scanQuick && role === "supervisor") return <Suspense fallback={null}><Supervisor /></Suspense>;
  // keyed so a stranger on the quick path remounts as a fresh scan (she is already awake) instead of keeping the scan's state
  return <FaceScan key={scanQuick ? "quick" : "full"} fallback={scanQuick ? role ?? undefined : undefined} switched={switched} replay={replay}
    onStranger={() => { setQuick(false); setReplay(false); setSwitched(true); setRole(null); }} onRole={(next) => {
    setReplay(false);
    write(ROLE_KEY, next);
    forget(NEXT_KEY);
    try { sessionStorage.setItem(GREETED_KEY, "1"); } catch { /* storage unavailable */ }
    // Her own app has no claims page: drop the link instead of looping on it.
    if (next !== "supervisor" && anmLink) { window.history.replaceState(null, "", "#/"); setAnmLink(false); }
    setQuick(false);
    setRole(next);
  }} />;
}
