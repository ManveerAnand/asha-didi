// Camera scan that picks the app: ASHA or Supervisor.
// Matching runs on the device (face-match.ts). Only descriptors are kept; no frame is stored or uploaded.
import { lazy, Suspense, useEffect, useRef, useState, type ReactNode } from "react";
import { enrolFace, loadFaceModels, scanFace, setSignedIn } from "./face-match";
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
const FOUND_MS = 1_200;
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

function FaceScan({ onRole }: { onRole: (role: Role) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [step, setStep] = useState<"camera" | "scanning" | "denied" | "pick" | "new" | "found">("camera");
  const [found, setFound] = useState<{ role: Role; name: string } | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let live = true;
    let stream: MediaStream | undefined;
    const stopCamera = () => stream?.getTracks().forEach((track) => track.stop());
    void loadFaceModels().catch(() => {}); // warm up while the permission prompt is open; the scan reports failures
    void (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" }, audio: false });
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
    const timer = window.setTimeout(() => onRole(found.role), FOUND_MS);
    return () => window.clearTimeout(timer);
  }, [found]);

  const title = found ? t("faceFound", { name: found.name })
    : step === "denied" ? t("faceDenied") : step === "pick" ? t("faceWho") : step === "new" ? t("faceNew")
      : step === "scanning" ? t("faceLook") : t("faceNeedCamera");
  const choosing = step === "pick" || step === "new";
  // In the "new" state, picking a role also enrols the face just scanned. The voice intro can call enrolFace instead.
  const choose = async (role: Role) => {
    if (step === "new") await enrolFace(roleName(role), role).catch(() => false);
    onRole(role);
  };

  return <main className="face">
    {/* Placeholder for the intro orb (orb.tsx / intro.tsx). Keep profileLongPress on whatever replaces it. */}
    <div className="face-orb" data-slot="orb-intro" aria-hidden="true" {...profileLongPress} />
    <h1 aria-live="polite">{title}</h1>
    <div className={`face-oval face-oval--${found ? "found" : step}`} hidden={step === "denied" || choosing}>
      <video ref={video} muted playsInline aria-hidden="true" />
      {step === "scanning" && <span className="face-line" />}
      {found && <Icon name="check" size={96} />}
    </div>
    {found && <p className="face-role">{roleLabel(found.role)}</p>}
    {step === "denied" && <>
      <p>{t("faceDeniedBody")}</p>
      <button type="button" className="button button--gold" onClick={() => { setStep("camera"); setAttempt(attempt + 1); }}>{t("faceRetry")}</button>
      {/* A permanently blocked camera must not lock anyone out of the app. */}
      <button type="button" className="button button--outline" onClick={() => setStep("pick")}>{t("faceSkip")}</button>
    </>}
    {step === "new" && <p>{t("faceSaveNote")}</p>}
    {choosing && ROLES.map((role) => <button key={role} type="button" className="button button--outline" data-role={role}
      onClick={() => void choose(role)}>{roleName(role)} · {roleLabel(role)}</button>)}
    {step === "new" && <button type="button" className="button button--outline" onClick={() => setStep("pick")}>{t("faceNoSave")}</button>}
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
  return <FaceScan onRole={(next) => { write(ROLE_KEY, next); forget(NEXT_KEY); setRole(next); }} />;
}
