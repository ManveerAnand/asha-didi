// Camera scan that picks the app: ASHA or Supervisor.
// The face match is a MOCK: any face is "recognised" as the profile the presenter picked. No frame is stored or uploaded.
import { lazy, Suspense, useEffect, useRef, useState, type ReactNode } from "react";
import "./face.css";
import { getActiveLang, readSavedLang, setActiveLang, t } from "./i18n";
import { applyTextScale, Icon, readTextScale } from "./ui";

const Supervisor = lazy(() => import("./supervisor").then((m) => ({ default: m.Supervisor })));

export type Role = "asha" | "supervisor";
const ROLES: readonly Role[] = ["asha", "supervisor"];
const ROLE_KEY = "asha-didi:role";
const NEXT_KEY = "asha-didi:face-next";
const SWITCH_EVENT = "asha-didi:switch-user";
const MIN_SCAN_MS = 2_000;
const MAX_SCAN_MS = 8_000;
const FOUND_MS = 1_200;
const LONG_PRESS_MS = 800;

const read = (key: string) => { try { return localStorage.getItem(key); } catch { return null; } };
const write = (key: string, value: string) => { try { localStorage.setItem(key, value); } catch { /* storage unavailable */ } };

function readRole(): Role | null {
  const stored = read(ROLE_KEY);
  if (stored === "asha" || stored === "supervisor") return stored;
  // Installs from before roles existed have already done the tour: they stay in the ASHA app.
  return stored === null && read("asha-didi:tour-seen") === "1" ? "asha" : null;
}

export function switchUser() {
  write(ROLE_KEY, "scan");
  window.history.replaceState(null, "", "#/");
  window.dispatchEvent(new Event(SWITCH_EVENT));
}

const nextProfile = (): Role => read(NEXT_KEY) === "supervisor" ? "supervisor" : "asha";

let pressTimer = 0;
const endPress = () => window.clearTimeout(pressTimer);
/** Presenter's hidden control: spread on the orb. One buzz = next scan finds the ASHA, three = the Supervisor. */
export const profileLongPress = {
  onPointerDown: () => {
    endPress();
    pressTimer = window.setTimeout(() => {
      const next: Role = nextProfile() === "asha" ? "supervisor" : "asha";
      write(NEXT_KEY, next);
      navigator.vibrate?.(next === "asha" ? 80 : [80, 80, 80, 80, 80]);
    }, LONG_PRESS_MS);
  },
  onPointerUp: endPress,
  onPointerLeave: endPress,
  onPointerCancel: endPress,
  onContextMenu: (event: { preventDefault: () => void }) => event.preventDefault(),
};

type Detector = { detect: (source: HTMLVideoElement) => Promise<unknown[]> };

/** True once a face (or, without FaceDetector, 2 s of live video) is seen; false if none appears in time. */
async function lookForFace(video: HTMLVideoElement, alive: () => boolean) {
  const FaceDetector = (window as { FaceDetector?: new () => Detector }).FaceDetector;
  let detector: Detector | null = null;
  try { if (FaceDetector) detector = new FaceDetector(); } catch { /* no detection service */ }
  const started = performance.now();
  let seen = false;
  while (alive() && performance.now() - started < MAX_SCAN_MS) {
    await new Promise((resolve) => window.setTimeout(resolve, 200));
    if (video.readyState < 2) continue;
    if (!detector) seen = true;
    // Some browsers expose FaceDetector but reject every call; fall back to the timed scan.
    else try { seen ||= (await detector.detect(video)).length > 0; } catch { detector = null; }
    if (seen && performance.now() - started >= MIN_SCAN_MS) return true;
  }
  return false;
}

const roleName = (role: Role) => t(role === "asha" ? "profileAsha" : "profileSupervisor");
const roleLabel = (role: Role) => t(role === "asha" ? "navAsha" : "navAnm");

function FaceScan({ onRole }: { onRole: (role: Role) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [step, setStep] = useState<"camera" | "scanning" | "denied" | "pick" | Role>("camera");
  const [attempt, setAttempt] = useState(0);
  const found = step === "asha" || step === "supervisor" ? step : null;

  useEffect(() => {
    let live = true;
    let stream: MediaStream | undefined;
    const stopCamera = () => stream?.getTracks().forEach((track) => track.stop());
    void (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" }, audio: false });
        const element = video.current;
        if (!live || !element) return stopCamera();
        element.srcObject = stream;
        await element.play();
        setStep("scanning");
        const seen = await lookForFace(element, () => live);
        stopCamera();
        if (live) setStep(seen ? nextProfile() : "pick");
      } catch (error) {
        stopCamera();
        const name = error instanceof Error ? error.name : "";
        if (live) setStep(name === "NotAllowedError" || name === "SecurityError" ? "denied" : "pick");
      }
    })();
    return () => { live = false; stopCamera(); };
  }, [attempt]);

  useEffect(() => {
    if (!found) return;
    const timer = window.setTimeout(() => onRole(found), FOUND_MS);
    return () => window.clearTimeout(timer);
  }, [found]);

  const title = found ? t("faceFound", { name: roleName(found) })
    : step === "denied" ? t("faceDenied") : step === "pick" ? t("faceWho")
      : step === "scanning" ? t("faceLook") : t("faceNeedCamera");

  return <main className="face">
    {/* Placeholder for the intro orb (orb.tsx / intro.tsx). Keep profileLongPress on whatever replaces it. */}
    <div className="face-orb" data-slot="orb-intro" aria-hidden="true" {...profileLongPress} />
    <h1 aria-live="polite">{title}</h1>
    <div className={`face-oval face-oval--${found ? "found" : step}`} hidden={step === "denied" || step === "pick"}>
      <video ref={video} muted playsInline aria-hidden="true" />
      {step === "scanning" && <span className="face-line" />}
      {found && <Icon name="check" size={96} />}
    </div>
    {found && <p className="face-role">{roleLabel(found)}</p>}
    {step === "denied" && <>
      <p>{t("faceDeniedBody")}</p>
      <button type="button" className="button button--gold" onClick={() => { setStep("camera"); setAttempt(attempt + 1); }}>{t("faceRetry")}</button>
      {/* A permanently blocked camera must not lock anyone out of the app. */}
      <button type="button" className="button button--outline" onClick={() => setStep("pick")}>{t("faceSkip")}</button>
    </>}
    {step === "pick" && ROLES.map((role) => <button key={role} type="button" className="button button--outline" data-role={role}
      onClick={() => onRole(role)}>{roleName(role)} · {roleLabel(role)}</button>)}
  </main>;
}

/** The one hook-in: face scan until a role is known, then that role's app. `#/anm` always opens the Supervisor app. */
export function RoleGate({ asha }: { asha: ReactNode }) {
  const [role, setRole] = useState(readRole);
  const [anmLink, setAnmLink] = useState(() => window.location.hash === "#/anm");

  useEffect(() => {
    const navigate = () => setAnmLink(window.location.hash === "#/anm");
    const rescan = () => { setAnmLink(false); setRole(null); };
    window.addEventListener("hashchange", navigate);
    window.addEventListener(SWITCH_EVENT, rescan);
    return () => {
      window.removeEventListener("hashchange", navigate);
      window.removeEventListener(SWITCH_EVENT, rescan);
    };
  }, []);

  if (role === "asha" && !anmLink) return asha;
  setActiveLang(readSavedLang() ?? getActiveLang());
  applyTextScale(readTextScale());
  if (anmLink || role === "supervisor") return <Suspense fallback={null}><Supervisor /></Suspense>;
  return <FaceScan onRole={(next) => { write(ROLE_KEY, next); setRole(next); }} />;
}
