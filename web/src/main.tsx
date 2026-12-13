/// <reference types="vite/client" />
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  api, ApiError, resetServerAwake, type Brain, type ConversationAction, type ConversationReply, type ConversationScreen, type DraftFields,
  type HisaabData, type Household, type HouseholdCard, type HouseholdDetail, type QueuedVisit, type RuleData, type Service, type SpokenText, type Symptom,
  type Today, type VisitType,
} from "./api";
import { apiUrl, isNativeApp } from "./api-base";
import type { ConversationPanel } from "./conversation";
import { getEngineMode, isLocalOnlyMode, setEngineMode, type EngineMode } from "./engine";
import {
  displayName, displaySpoken, formatTime, lookupHouseholdName,
  readSavedLang, sampleAt, saveLang, setActiveLang, t, type Lang,
} from "./i18n";
import { namesNobody, navTarget, openRequest, reportRequest } from "./nlu/nav.ts";
import { pauseKind } from "./nlu/pause.ts";
import { isOpenQuestion, isYesNo } from "./quick-reply.ts";
import { ExampleHandover, ExampleList, ExampleStart, GestureCue, playSentence, readExampleMode, saveExampleMode, type ExampleMode } from "./examples";
import { draftFrom, type OfflineDraft } from "./nlu/speech.ts";
import { numberWordsHi } from "./nlu/numbers.ts";
import { localVisitTime, offlineAlerts, readCache, visitId, visitQueue, writeCache } from "./offline";
import { Header, Home, VoiceDock } from "./screens";
import { urgencyOf } from "./today";
import { applyTextScale, Icon, Notice, readTextScale, shortDate } from "./ui";
import { RoleGate } from "./face";
import { playClip, stopClip, useWakeWord } from "./intro";
import { LivingOrb } from "./orb";
import { aboutAnswer, aboutTopic, wakeLine, type Spoken } from "./nlu/about.ts";
import { afterName } from "./wake";

const ConversationCards = lazy(() => import("./conversation").then((m) => ({ default: m.ConversationCards })));
const GuidedTour = lazy(() => import("./tour").then((m) => ({ default: m.GuidedTour })));
const DesktopHome = lazy(() => import("./desktop").then((m) => ({ default: m.DesktopHome })));
const DesktopVoice = lazy(() => import("./desktop").then((m) => ({ default: m.DesktopVoice })));
const HouseholdScreen = lazy(() => import("./household").then((m) => ({ default: m.HouseholdScreen })));
const Notices = lazy(() => import("./notices").then((m) => ({ default: m.Notices })));
const Hisaab = lazy(() => import("./hisaab").then((m) => ({ default: m.Hisaab })));
const MicRationaleDialog = lazy(() => import("./settings").then((m) => ({ default: m.MicRationaleDialog })));
const SettingsPanel = lazy(() => import("./settings").then((m) => ({ default: m.SettingsPanel })));
const OfflineChecklist = lazy(() => import("./offline-ui").then((m) => ({ default: m.OfflineChecklist })));
const OfflineReview = lazy(() => import("./offline-ui").then((m) => ({ default: m.OfflineReview })));
const tourKey = "asha-didi:tour-seen";
const hasSeenTour = () => { try { return localStorage.getItem(tourKey) === "1"; } catch { return false; } };
const rememberTour = () => { try { localStorage.setItem(tourKey, "1"); } catch { /* ignore */ } };
import { AlertCard, Sheet, TranscriptForm } from "./visit";
import { speak as speakMicClosed, cacheNameClips, lastRecordedAudio, listenOffline, startHoldOffline, offlineRecognitionWorks, resetVoiceServerCache, speakOffline, voiceStatus, type VoiceMode } from "./voice";
import { checkNativeMicPermission, requestNativeMicPermission } from "./voice/native-speech";
import offlineLines from "./voice/offline-lines.json";
// Voice streams over one WebSocket by default; `?duplex=0` (or local/Gemini mode) uses the classic ./voice functions.
import { bargedIn, cancelSpeech, converse, endHold, listenOnce, setDuplexSilent, speak, startHold, stopListening } from "./voice/duplex";
import { replyCards, storyOf } from "./cards";
import { LiveCard, liveFacts, type LivePhase } from "./live";
import { hearMic, orbLevel } from "./speech-meter";
import { readReplyMode, saveReplyMode, Stage, useHold, type ReplyMode, type StageView } from "./stage";
import type { VoicePhase } from "./mic";
import "./tokens.css";
import "./styles.css";

type Page = ConversationScreen | "anm";
type InputSheet = "samples" | "typing" | "offline" | "settings";

function routeFromHash(): Page {
  if (window.location.hash === "#/anm") return "anm";
  if (window.location.hash === "#/hisaab") return "hisaab";
  if (householdIdFromHash() !== null) return "household";
  return "home";
}

function householdIdFromHash() {
  const match = window.location.hash.match(/^#\/ghar\/([1-9]\d*)\/?$/);
  const id = match ? Number(match[1]) : null;
  return Number.isSafeInteger(id) ? id : null;
}

const desktopQuery = "(min-width: 1024px)";
const tourSampleNames = ["Lalita Devi", "Neelam Devi", "Kavita Kumari", "Rekha Devi"];
const debugMode = (() => {
  try { return new URLSearchParams(window.location.search).get("debug") === "1"; } catch { return false; }
})();

const voiceModes: Record<VoiceMode, string> = { sarvam: "Sarvam", browser: "Browser", native: "Phone", none: "Off" };
const brainNames: Record<Brain, string> = { gemini: "Gemini", sarvam: "Sarvam", rules: "Rules" };

function voiceErrorText(code: string) {
  if (code === "not-allowed") return t("voiceMicNotAllowed");
  if (code === "unsupported") return t("voiceMicUnsupported");
  if (code === "network") return t("voiceNetworkErr");
  return t("voiceNoSpeech");
}

function nextPrompt({ actions, expect_reply, reply }: ConversationReply, lang: Lang) {
  if (!expect_reply) return "";
  for (const action of [...actions].reverse()) {
    if (action.type === "disambiguate") return t("quickPromptPickHome", undefined, lang);
    if (action.type === "show_draft") {
      return displaySpoken(action.draft.question, lang) || t("quickPromptConfirm", undefined, lang);
    }
  }
  const shown = displaySpoken(reply, lang);
  return shown.trim().split(/(?<=[.!?।])\s+/).reverse().find((sentence) => sentence.endsWith("?")) ?? shown;
}

type OfflineTurn = { draft: OfflineDraft; transcript: string };
type OfflineForm = { initial?: QueuedVisit; audio?: Blob; transcript?: string };
/** An example being played, and what she had open before it: put back, untouched, when it ends. */
type Example = {
  queue: number[]; at: number; guided: boolean; mode: ExampleMode; changing?: boolean;
  kept: { session: string | null; panels: ConversationPanel[]; page: Page; household: number | null; expectReply: boolean; prompt: string; offline: OfflineTurn | null };
};
const blankStage = { actions: [] as ConversationAction[], replied: false, text: "", speech: "" };
type UndoEntry = { kind: "offline"; visit: QueuedVisit } | { kind: "online"; transcript: string };

const offlineYes = /^(haan|han|haa|yes|हाँ|हां|हा|sahi hai|सही है|likh do|लिख दो|likh dijiye|लिख दीजिए|theek hai|ठीक है|darj|दर्ज|submit|sabmit|सबमिट)/i;
const offlineChange = /^(?:badlo|बदलो|badalna|बदलना|galat|गलत|(?:nahi|nahin|no|नहीं|नही)[.!।]*$)/i;

function visitFrom(turn: OfflineTurn): QueuedVisit {
  const fields = turn.draft.fields;
  return {
    client_id: visitId(), household_id: fields.beneficiary_id!, visit_type: fields.visit_type as VisitType,
    symptoms: fields.symptoms as Symptom[], services_given: fields.services_given as Service[],
    recorded_at: localVisitTime(new Date()), pregnancy_month: fields.pregnancy_month, child_age_days: fields.child_age_days,
    readings: fields.readings, other: fields.other, referral_made: fields.referral_made, transcript: turn.transcript, confirmed: true,
  };
}

function pendingDraft(panels: ConversationPanel[]) {
  return panels.find((panel) => panel.type === "show_draft" || panel.type === "duplicate")?.draft;
}

function keepDraft(panels: ConversationPanel[]) {
  return pendingDraft(panels) ? panels.filter((panel) => panel.type !== "confirmed") : [];
}

function App() {
  const initialSavedLang = readSavedLang();
  const [lang, setLangState] = useState<Lang>(() => {
    const chosen = initialSavedLang ?? "hinglish";
    setActiveLang(chosen);
    return chosen;
  });
  const [textScale, setTextScaleState] = useState(() => {
    const scale = readTextScale();
    applyTextScale(scale);
    return scale;
  });
  const [engineMode, setEngineModeState] = useState<EngineMode>(getEngineMode);
  const [serverVersion, setServerVersion] = useState(0);
  const engineModeRef = useRef<EngineMode>(engineMode);
  engineModeRef.current = engineMode;

  function chooseLang(next: Lang) {
    saveLang(next);
    setLangState(next);
  }

  function changeTextScale(next: number) {
    applyTextScale(next);
    setTextScaleState(next);
  }

  function chooseEngineMode(next: EngineMode) {
    const prev = engineModeRef.current;
    setEngineMode(next);
    engineModeRef.current = next;
    setEngineModeState(next);
    if (next === "local") {
      stopVoice();
      setBrain("rules");
      return;
    }
    if (prev === "local") {
      resetVoiceServerCache();
      if (navigator.onLine) refreshAllFromServer();
    }
  }

  const [page, setPage] = useState(routeFromHash);
  const [desktop, setDesktop] = useState(() => window.matchMedia(desktopQuery).matches);
  const [householdId, setHouseholdId] = useState(householdIdFromHash);
  const [householdAdded, setHouseholdAdded] = useState<number | null>(null);
  const [online, setOnline] = useState(navigator.onLine);
  const [today, setToday] = useState<Today | null>(() => readCache<Today>("today") ?? null);
  const [todayUpdatedAt, setTodayUpdatedAt] = useState<string | null>(null);
  const [hisaab, setHisaab] = useState<HisaabData | null>(() => readCache<HisaabData>("hisaab") ?? null);
  const [earned, setEarned] = useState<number | null>(() => readCache<HisaabData>("hisaab")?.earned ?? null);
  const [confirmedHousehold, setConfirmedHousehold] = useState<number | null>(null);
  const [households, setHouseholds] = useState(() => readCache<Household[]>("households") ?? []);
  const [householdsCachedAt, setHouseholdsCachedAt] = useState(() => readCache<string>("households-updated"));
  const [checklistName, setChecklistName] = useState("");
  const [rules, setRules] = useState(() => readCache<RuleData>("rules"));
  const [homeFailed, setHomeFailed] = useState(false);
  const [hisaabFailed, setHisaabFailed] = useState(false);
  const [queueCount, setQueueCount] = useState(0);
  const [syncFailed, setSyncFailed] = useState(false);
  const [queueConflict, setQueueConflict] = useState(false);
  const [syncNote, setSyncNote] = useState("");
  const [offlineDanger, setOfflineDanger] = useState<SpokenText[]>([]);
  const [offlineTurn, setOfflineTurnState] = useState<OfflineTurn | null>(null);
  const [offlineForm, setOfflineForm] = useState<OfflineForm | null>(null);
  const offlineTurnRef = useRef<OfflineTurn | null>(null);
  const [mode, setMode] = useState<VoiceMode>("none");
  const [brain, setBrain] = useState<Brain | null>(null);
  useEffect(() => {
    if (isLocalOnlyMode() || !navigator.onLine) {
      setBrain((b) => b ?? "rules");
      return;
    }
    fetch(apiUrl("/api/health")).then((r) => r.json())
      .then((h) => setBrain((b) => b ?? (h.keys?.gemini ? "gemini" : h.keys?.sarvam ? "sarvam" : "rules")))
      .catch(() => {});
  }, []);
  const [highlighted, setHighlighted] = useState(false);
  const [showMicRationale, setShowMicRationale] = useState(false);
  const [sheet, setSheet] = useState<InputSheet | null>(null);
  const [typingSeed, setTypingSeed] = useState("");
  const [editFieldHint, setEditFieldHint] = useState("");
  const [exampleMode, setExampleMode] = useState<ExampleMode>(readExampleMode);
  const [playing, setPlaying] = useState<Example | null>(null);
  const [exampleStep, setExampleStep] = useState<"cue" | "hear" | "turn">("cue");
  const example = useRef<Example | null>(null);
  const pageAfterHold = useRef<(() => void) | null>(null);
  const [panels, setPanels] = useState<ConversationPanel[]>([]);
  const [expectReply, setExpectReply] = useState(false);
  const [asleep, setAsleep] = useState(false); // told to rest: a sleeping orb until she hears her name
  const [micMuted, setMicMutedState] = useState(false); // orb mode: she speaks, but does not listen
  const micMutedRef = useRef(false);
  const [phase, setPhase] = useState<VoicePhase | "opening">("idle");
  const [partial, setPartial] = useState("");
  const [spokenCaption, setSpokenCaption] = useState("");
  const [lastHeard, setLastHeard] = useState("");
  const [lastReply, setLastReply] = useState("");
  const [prompt, setPrompt] = useState("");
  const [voiceMessage, setVoiceMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [undoEntry, setUndoEntry] = useState<UndoEntry | null>(null);
  const undoTimer = useRef<number>();
  const [tourOpen, setTourOpen] = useState(false);
  const [tourPending, setTourPending] = useState(() => !hasSeenTour());
  const [tourStep, setTourStep] = useState(-1);
  const [tourSample, setTourSample] = useState<Household | null>();
  const [tourSaved, setTourSaved] = useState(false);
  const [failure, setFailure] = useState<{ text: string; retry: () => void } | null>(null);
  const listening = useRef<{ controller: AbortController; stopped: boolean }>();
  // The conversation orb is up from the moment she presses the mic until Didi has answered.
  // `landed`: the saved visit has flown into today's list, so the money and danger slips can show.
  const [stage, setStage] = useState<{ actions: ConversationAction[]; replied: boolean; text: string; speech: string; landed?: boolean; miss?: boolean } | null>(null);
  const stageOpen = useRef(false);
  stageOpen.current = !!stage;
  const [replyMode, setReplyModeState] = useState<ReplyMode>(readReplyMode);
  const replyModeRef = useRef(replyMode);
  replyModeRef.current = replyMode;
  setDuplexSilent(replyMode === "visual");
  const holdReleased = useRef(false);
  const openedByVoice = useRef<number | null>(null); // that house's reply is already speaking its recap
  const voiceEpoch = useRef(0);
  const sessionId = useRef<string | null>(null);
  const activePage = useRef(page);
  const shownScreen = useRef({ page, household: householdId });
  const previousScreen = useRef(shownScreen.current); // where "wapas jao" goes
  const [approvalsAsked, setApprovalsAsked] = useState(false); // hisaab marks what waits for the supervisor
  const todayScroll = useRef<number | null>(null);
  const actionLocked = useRef(false);
  const syncRunning = useRef(false);
  const speakingOfflineRef = useRef(false);
  const desktopInput = useRef<HTMLInputElement>(null);
  const center = useRef<HTMLDivElement>(null);
  const tourStage = useRef(-1);
  const tourPrior = useRef<{ session: string | null; panels: ConversationPanel[] } | null>(null);
  const tourUsed = useRef(new Set<number>());
  const tourCue = useRef<(() => Promise<void>) | null>(null);
  const langRef = useRef(lang);
  langRef.current = lang;

  function armUndo(entry: UndoEntry) {
    window.clearTimeout(undoTimer.current);
    setUndoEntry(entry);
    undoTimer.current = window.setTimeout(() => setUndoEntry(null), 10_000);
  }

  async function triggerUndo() {
    const current = undoEntry;
    if (!current) return;
    window.clearTimeout(undoTimer.current);
    setUndoEntry(null);
    if (current.kind === "offline") {
      await visitQueue.remove(current.visit.client_id);
      setQueueCount((count) => Math.max(0, count - 1));
      openOfflineForm({ initial: current.visit, transcript: current.visit.transcript, audio: current.visit.audio });
      setVoiceMessage(t("undoDoneNote"));
    } else {
      setTypingSeed(current.transcript);
      if (!desktop) openSheet("typing");
      else {
        desktopInput.current?.focus();
        setVoiceMessage(t("undoDoneNote"));
      }
    }
  }

  useEffect(() => {
    const query = window.matchMedia(desktopQuery);
    const update = () => setDesktop(query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    center.current?.scrollTo(0, 0);
  }, [page, householdId]);

  function stopVoice() {
    voiceEpoch.current += 1;
    speakingOfflineRef.current = false;
    listening.current?.controller.abort();
    listening.current = undefined;
    cancelSpeech();
    stopClip();
    setPhase("idle");
    setHighlighted(false);
    setPartial("");
    setSpokenCaption("");
    setVoiceMessage("");
    return voiceEpoch.current;
  }

  function openSheet(next: InputSheet) {
    // "Change" on an example's draft corrects that draft; any other sheet is her own business.
    if (next !== "typing") endExample();
    stopVoice();
    setFailure(null);
    setOfflineDanger([]);
    setChecklistName("");
    setSheet(next);
  }

  function closeSheet() {
    if (actionLocked.current && sheet !== "settings") return; // settings never waits on a turn
    if (sheet === "offline") { endExample(); stopVoice(); }
    setFailure(null);
    setSheet(null);
    setTypingSeed("");
    setEditFieldHint("");
    setOfflineTurn(null);
    setOfflineForm(null);
  }

  function setScreen(next: Page, nextHousehold: number | null = null) {
    const hash = nextHousehold !== null ? `#/ghar/${nextHousehold}`
      : next === "hisaab" || next === "anm" ? `#/${next}` : "#/";
    if (window.location.hash !== hash) window.history.pushState(null, "", hash);
    activePage.current = next;
    remember(next, nextHousehold);
    setPage(next);
    setHouseholdId(nextHousehold);
  }

  function remember(page: Page, household: number | null) {
    if (shownScreen.current.page === page && shownScreen.current.household === household) return;
    if (page !== "hisaab") setApprovalsAsked(false);
    previousScreen.current = shownScreen.current;
    shownScreen.current = { page, household };
  }

  /** The screen she was on before, or home. */
  function goBack() {
    const { page, household } = previousScreen.current;
    if (page === "hisaab") openHisaabScreen();
    else if (page === "household" && household !== null) {
      openedByVoice.current = household; // Didi is saying she is going back; no recap over it
      setScreen("household", household);
    } else setScreen("home");
  }

  /** The app's own "cancel karo" turn, sent without showing or speaking the reply. */
  function dropDraft(session: string | null) {
    if (session) void api.converse(session, "cancel karo", "draft").catch(() => {});
  }

  function playExample(queue: number[], at: number, guided: boolean) {
    if (actionLocked.current || tourOpen) return;
    const kept = example.current?.kept ?? {
      session: sessionId.current, panels, page, household: householdId, expectReply, prompt, offline: offlineTurnRef.current,
    };
    if (example.current) dropDraft(sessionId.current);
    stopVoice();
    example.current = { queue, at, guided, mode: exampleMode, kept };
    setPlaying(example.current);
    setExampleStep("cue");
    sessionId.current = null; // never her own draft's session
    setPanels([]);
    setExpectReply(false);
    setPrompt("");
    setLastHeard("");
    setLastReply("");
    setFailure(null);
    setOfflineDanger([]);
    setOfflineTurn(null);
    setOfflineForm(null);
    setSheet(null);
    setStage(null);
    if (activePage.current !== "home") setScreen("home");
    window.scrollTo(0, 0);
  }

  /** Ends the example at once: its draft is discarded and what she had open comes back.
   * Refs and setters only, so the listeners bound at mount can call it too. */
  function endExample({ press, stay }: { press?: "tap" | "hold"; stay?: boolean } = {}) {
    const ended = example.current;
    if (!ended) return;
    const { kept } = ended;
    example.current = null;
    setPlaying(null);
    dropDraft(sessionId.current);
    stopVoice();
    sessionId.current = kept.session;
    setPanels(kept.panels);
    setExpectReply(kept.expectReply);
    setPrompt(kept.prompt);
    setLastHeard("");
    setLastReply("");
    setFailure(null);
    setOfflineTurn(kept.offline);
    setOfflineForm(null);
    setSheet(null);
    // Pressing the orb itself starts her own turn in the same stage.
    setStage((open) => open && press ? blankStage : null);
    const goBackThere = () => {
      if (stay || activePage.current === kept.page && householdIdFromHash() === kept.household) return;
      openedByVoice.current = kept.household; // no recap and no listening: she never left
      setScreen(kept.page, kept.household);
    };
    // Changing page rebuilds the dock, and the mic under her finger would never see the release.
    if (press === "hold") pageAfterHold.current = goBackThere;
    else goBackThere();
  }

  function chooseExampleMode(next: ExampleMode) {
    saveExampleMode(next);
    setExampleMode(next);
  }

  // One example: the gesture, the sentence word by word, then the real turn. Cancel and unmount clear every timer.
  useEffect(() => {
    if (!playing) return;
    const { transcript } = sampleAt(playing.queue[playing.at], langRef.current);
    const end = () => { if (example.current === playing) endExample(); };
    // A touch anywhere stops it. On the mic or the orb, the tap or hold that follows is her own turn (tapMic ends the example).
    const press = ({ target }: PointerEvent) => {
      if (!(target instanceof Element)) return end();
      if (target.closest('[data-tour="orb"], .stage-orb')) {
        stop();
        for (const up of ["pointerup", "pointercancel"]) window.addEventListener(up, () => window.setTimeout(end, 80), { once: true });
      } else if (!target.closest(".stage")) end(); // the stage closes itself on a tap outside the cards
    };
    const stop = playSentence(transcript, {
      onStart: () => {
        setExampleStep("hear");
        setPhase("listening");
        if (playing.mode === "orb") setStage(blankStage);
      },
      onHeard: setPartial,
      onEnd: () => {
        window.removeEventListener("pointerdown", press, true);
        setExampleStep("turn");
        submit(transcript, undefined, false, true);
      },
    });
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || document.querySelector("dialog[open]")) return;
      event.preventDefault();
      end();
    };
    window.addEventListener("pointerdown", press, true);
    window.addEventListener("keydown", escape, true);
    return () => {
      stop();
      window.removeEventListener("pointerdown", press, true);
      window.removeEventListener("keydown", escape, true);
    };
  }, [playing]);

  function goHome() {
    endExample({ stay: true });
    stopVoice();
    setLastHeard("");
    setLastReply("");
    setFailure(null);
    setOfflineDanger([]);
    setPanels(keepDraft);
    setExpectReply(false);
    setPrompt("");
    setHouseholdAdded(null);
    setScreen("home");
    window.scrollTo(0, 0);
  }

  const tourAvailable = phase === "idle" && !busy && (!sheet || sheet === "settings");

  function openTour() {
    if (!tourAvailable || listening.current || actionLocked.current) return;
    endExample();
    stopVoice();
    setSheet(null);
    rememberTour();
    moveTour(-1);
    setTourPending(false);
    setTourOpen(true);
  }

  function closeTour(finished: boolean) {
    stopVoice();
    if (tourPrior.current) {
      const prior = tourPrior.current;
      tourPrior.current = null;
      if (activePage.current === "draft" || activePage.current === "result") goHome();
      sessionId.current = prior.session;
      setPanels(prior.panels);
      setExpectReply(false);
      setPrompt("");
    }
    moveTour(-1);
    setTourOpen(false);
    if (finished) requestAnimationFrame(() => {
      const orb = document.querySelector<HTMLButtonElement>('[data-tour="orb"]');
      orb?.scrollIntoView({ block: "nearest", behavior: "instant" });
      orb?.focus({ preventScroll: true });
      if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        orb?.querySelector(".mic-face")?.animate(
          [{ transform: "scale(1)" }, { transform: "scale(1.12)" }, { transform: "scale(1)" }],
          { duration: 640, easing: "ease-in-out" },
        );
      }
    });
  }

  useEffect(() => {
    if (!tourPending || phase !== "idle" || busy || sheet) return;
    // let the intro orb land in the mic before the tour covers it
    const timer = window.setTimeout(openTour, document.querySelector(".orb-flight") ? 1_000 : 0);
    return () => window.clearTimeout(timer);
  }, [tourPending, phase, busy, sheet]);

  function moveTour(step: number) {
    tourStage.current = step;
    if (step === 3) setTourSample(undefined);
    setTourStep(step);
  }

  function guideTo(step: number) {
    if (actionLocked.current) return false;
    if (tourStage.current === -1 && step === 0) {
      tourPrior.current = { session: sessionId.current, panels: keepDraft(panels) };
      sessionId.current = null;
      tourUsed.current.clear();
      setTourSaved(false);
      setPanels([]);
    }
    if (step !== 4 && step < 7) {
      goHome();
      setPanels([]);
    }
    moveTour(step);
    return true;
  }

  useEffect(() => {
    if (!tourOpen || tourStep !== 3) return;
    setTourSample(undefined);
    if (!online) { setTourSample(null); return; }
    if (!today?.date || !households.length) return;
    const day = today.date;
    let active = true;
    async function chooseSample() {
      for (const name of tourSampleNames) {
        const household = households.find((item) => item.name === name && item.category === "pregnant" && item.pregnancy_month);
        if (!household || tourUsed.current.has(household.id)) continue;
        try {
          const detail = await api.household(household.id);
          if (!active) return;
          if (!detail.open_alerts?.length && !detail.recent_visits.some((visit) => visit.visit_date === day)) {
            setTourSample(household);
            return;
          }
        } catch { /* Try the next seeded household. */ }
      }
      if (active) setTourSample(null);
    }
    void chooseSample();
    return () => { active = false; };
  }, [tourOpen, tourStep, online, today?.date, households]);

  function runTourSample() {
    if (tourStage.current !== 3 || !tourSample) return;
    submit(`${tourSample.name}, ${tourSample.pregnancy_month} mahine, BP check kiya`, undefined, true, true);
  }

  async function run(action: () => Promise<void>, text?: string) {
    if (actionLocked.current) return;
    actionLocked.current = true;
    setBusy(true);
    setFailure(null);
    const errText = text ?? t("voiceRetryGeneric", undefined, langRef.current);
    try {
      await action();
    } catch {
      setFailure({ text: errText, retry: () => void run(action, errText) });
    } finally {
      actionLocked.current = false;
      setBusy(false);
    }
  }

  async function loadToday() {
    try {
      const data = await api.today();
      setToday(data);
      writeCache("today", data);
      setTodayUpdatedAt(formatTime(new Date(), langRef.current));
      setHomeFailed(false);
    } catch {
      setHomeFailed(true);
    }
  }

  function applyHisaab(data: HisaabData) {
    setHisaab(data);
    setEarned(data.earned);
    writeCache("hisaab", data);
    setHisaabFailed(false);
  }

  async function loadHisaab() {
    try {
      applyHisaab(await api.hisaab());
    } catch {
      setHisaabFailed(true);
    }
  }

  function refreshHome() {
    void loadToday();
    void loadHisaab();
  }

  function refreshAllFromServer() {
    setHomeFailed(false);
    setHisaabFailed(false);
    setServerVersion((v) => v + 1);
    if (!navigator.onLine) return;
    if (isLocalOnlyMode()) {
      setBrain("rules");
    } else {
      fetch(apiUrl("/api/health")).then((r) => r.json())
        .then((h) => setBrain(h.keys?.gemini ? "gemini" : h.keys?.sarvam ? "sarvam" : "rules"))
        .catch(() => {});
    }
    refreshHome();
    void cacheChecklist();
    void syncQueue();
    void voiceStatus().then(({ stt }) => setMode(stt)).catch(() => {});
  }

  function handleServerChanged() {
    resetServerAwake();
    resetVoiceServerCache();
    refreshAllFromServer();
  }

  function openHisaabScreen() {
    stopVoice();
    setFailure(null);
    setScreen("hisaab");
    window.scrollTo(0, 0);
    void loadHisaab();
  }

  async function cacheChecklist() {
    await Promise.allSettled([
      api.households().then((data) => {
        const stamp = new Date().toISOString();
        setHouseholds(data);
        setHouseholdsCachedAt(stamp);
        writeCache("households", data);
        writeCache("households-updated", stamp);
        void cacheNameClips(data.map((household) => household.name_hi || household.name));
      }),
      api.rules().then((data) => { setRules(data); writeCache("rules", data); }),
    ]);
  }

  async function syncQueue() {
    if (syncRunning.current) return;
    syncRunning.current = true;
    setSyncFailed(false);
    let sent = 0;
    try {
      const queued = await visitQueue.list();
      setQueueCount(queued.length);
      if (!navigator.onLine) return;
      setQueueConflict(false);
      for (const visit of queued) {
        if (isLocalOnlyMode() && visit.audio) continue;
        try {
          const result = await api.sync(visit);
          await visitQueue.remove(visit.client_id);
          setQueueCount((count) => Math.max(0, count - 1));
          setEarned(result.earned_total);
          setConfirmedHousehold(result.visit.household_id);
          sent += 1;
        } catch (error) {
          if (!(error instanceof ApiError) || error.status !== 409 || error.message !== "duplicate") throw error;
          setQueueConflict(true);
        }
      }
    } catch {
      setSyncFailed(true);
    } finally {
      syncRunning.current = false;
      if (sent) {
        refreshHome();
        const note = {
          text: t("offlineSyncedLine", { count: sent }, langRef.current),
          speech: `${numberWordsHi(sent)} ${offlineLines.sent.speech}`,
        };
        setSyncNote(note.text);
        window.setTimeout(() => setSyncNote(""), 8000);
        if (!listening.current && !actionLocked.current && !speakingOfflineRef.current && !example.current) void sayOffline(note, false);
      }
    }
  }

  function setOfflineTurn(turn: OfflineTurn | null) {
    offlineTurnRef.current = turn;
    setOfflineTurnState(turn);
  }

  async function sayOffline(reply: SpokenText, listenAfter: boolean, danger?: SpokenText) {
    const epoch = stopVoice();
    const visible = displaySpoken(reply, langRef.current);
    if (replyModeRef.current === "visual") {
      setLastReply(visible);
      // Silent mode still speaks danger, briefly.
      if (danger) await speakOffline(danger.speech);
      return;
    }
    setSpokenCaption(visible);
    setLastReply(visible);
    setPhase("speaking");
    speakingOfflineRef.current = true;
    try {
      await speakOffline(reply.speech);
    } finally {
      if (epoch === voiceEpoch.current) speakingOfflineRef.current = false;
    }
    if (epoch !== voiceEpoch.current) return;
    setSpokenCaption("");
    setPhase("idle");
    if (listenAfter && !micMutedRef.current && (!navigator.onLine || isLocalOnlyMode()) && offlineRecognitionWorks()) void captureOffline();
  }

  /** A baked line of hers (about, thanks, greeting) played from its clip, with the same captions as sayOffline. */
  async function sayBaked({ line, clip }: Spoken) {
    const epoch = stopVoice();
    const visible = displaySpoken(line, langRef.current);
    setLastReply(visible);
    if (replyModeRef.current === "visual") return;
    setSpokenCaption(visible);
    setPhase("speaking");
    await playClip(clip);
    if (epoch !== voiceEpoch.current) return;
    setSpokenCaption("");
    setPhase("idle");
    if (stageOpen.current && !micMutedRef.current && offlineRecognitionWorks()) void captureOffline();
  }

  /** Rest: nothing is said, nothing is heard but her name. */
  function goToSleep() {
    endExample();
    stopVoice();
    setStage(null);
    setSheet(null);
    setAsleep(true);
  }

  /** Her name, or a tap: a short yes, then the same hands-free listening as orb mode. What followed her name is her first turn. */
  async function wakeUp(heard = "") {
    setAsleep(false);
    const after = afterName(heard);
    if (after.split(/\s+/).length >= 2) return submit(after);
    setStage({ actions: [], replied: false, text: "", speech: "" });
    await playClip(wakeLine().clip);
    if (online && !isLocalOnlyMode()) void capture(true);
    else void captureOffline();
  }
  const asleepHearing = useWakeWord(asleep, (heard) => void wakeUp(heard));

  function setMicMuted(muted: boolean) {
    micMutedRef.current = muted;
    setMicMutedState(muted);
    if (!muted || !listening.current) return;
    listening.current.controller.abort();
    listening.current = undefined;
    stopListening();
    setPhase("idle");
    setPartial("");
  }
  useEffect(() => { if (!stage && micMutedRef.current) setMicMuted(false); }, [stage]);
  /** The orb's mic button: mute stops listening; unmuting while she is quiet picks the listening up again. */
  function toggleMute() {
    const next = !micMuted;
    setMicMuted(next);
    if (next || phase !== "idle" || busy) return; // while she speaks, say() listens by itself afterwards
    if (online && !isLocalOnlyMode()) void capture(true);
    else void captureOffline();
  }

  function openOfflineForm(form: OfflineForm | null) {
    setOfflineTurn(null);
    setOfflineForm(form);
    const found = households.find((item) => item.id === form?.initial?.household_id);
    setChecklistName(found ? displayName(found, langRef.current) : "");
    setFailure(null);
    setSheet("offline");
  }

  // The voice module announces phone-side recognition in Hindi through the transcript slot; only Hindi screens show it.
  const heardText = (text: string) => langRef.current !== "hi" && text === "आवाज़ पहचान अभी फ़ोन से हो रही है" ? "" : text;

  /** Mic callbacks shared by the online and offline paths. */
  function micState(state: "opening" | "listening", hold: boolean) {
    setPhase(state);
    // Released before the mic had opened: stop as soon as it does.
    if (hold && state === "listening" && holdReleased.current) queueMicrotask(stopListening);
  }

  async function captureOffline(hold = false) {
    if (actionLocked.current || example.current) return;
    setOfflineDanger([]);
    const epoch = stopVoice();
    const controller = new AbortController();
    const active = { controller, stopped: false };
    listening.current = active;
    try {
      const heard = await (hold ? startHoldOffline : listenOffline)({
        signal: controller.signal,
        onState: (state) => { if (!controller.signal.aborted && !active.stopped) micState(state, hold); },
        onLevel: hearMic,
        onPartial: (text) => { if (!controller.signal.aborted) setPartial(heardText(text)); },
        onRecording: () => setPartial(t("voiceOfflineRecording", undefined, langRef.current)),
      });
      if (epoch !== voiceEpoch.current) return;
      if (heard.transcript.trim()) offlineHeard(heard.transcript.trim());
      else if (heard.audio) {
        openOfflineForm({ audio: heard.audio });
        void sayOffline(offlineLines.recorded, false);
      }
    } catch (error) {
      if (controller.signal.aborted || active.stopped) return;
      const code = error instanceof Error ? error.message : "no-speech";
      if (code === "unsupported" || code === "not-allowed") openOfflineForm(null);
      if (code === "no-speech") missed(offlineLines["not-heard"]);
      setVoiceMessage(code === "no-speech"
        ? displaySpoken(offlineLines["not-heard"], langRef.current)
        : voiceErrorText(code));
    } finally {
      if (listening.current?.controller === controller) {
        listening.current = undefined;
        setPhase("idle");
        setPartial("");
      }
    }
  }

  /** Nothing usable was heard: orb mode stays, and Didi says so instead of closing on her. */
  function missed(line: SpokenText) {
    setStage((open) => open && { ...open, replied: true, miss: true, text: displaySpoken(line, langRef.current), speech: line.speech });
    void sayOffline(line, false);
  }

  /** Orb mode without the server: the same cards, from what the phone has saved. */
  function offlineCards(action: ConversationAction) {
    setStage((open) => open && { ...open, actions: [action], replied: true, text: "", speech: "" });
  }

  function offlineHeard(transcript: string) {
    const pending = offlineTurnRef.current;
    setLastHeard(transcript);
    const target = navTarget(transcript);
    if (target) {
      setSheet(null);
      if (target === "settings") setSheet("settings");
      else if (target === "anm") {
        setScreen("hisaab");
        setApprovalsAsked(true);
        void loadHisaab();
        const saved = hisaab ?? readCache<HisaabData>("hisaab");
        if (saved) {
          const waiting = new Set(saved.lines.filter((line) => line.status === "awaiting_anm").map((line) => line.visit_id)).size;
          const line = waiting
            ? { text: `Supervisor ki manzoori ke liye ${waiting} visit baaki.`, speech: `सुपरवाइज़र की मंज़ूरी के लिए ${waiting} मुलाकात बाकी।` }
            : { text: "Supervisor ki manzoori ke liye abhi kuch baaki nahi.", speech: "सुपरवाइज़र की मंज़ूरी के लिए अभी कुछ बाकी नहीं।" };
          offlineCards({ type: "show_hisaab", hisaab: saved, focus: "approvals" });
          void sayOffline(line, false);
        }
      } else {
        if (target === "back") goBack();
        else setScreen("home");
        setStage(null);
      }
      return;
    }
    const asksReport = reportRequest(transcript);
    if (asksReport || openRequest(transcript)) {
      const { fields } = draftFrom(transcript, households);
      const open = activePage.current === "household" && namesNobody(transcript) ? householdIdFromHash() : null;
      const id = fields.beneficiary_id ?? open;
      if (id !== null) {
        setSheet(null);
        setStage(null);
        if (householdIdFromHash() !== id) setScreen("household", id);
        return;
      }
      if (asksReport) {
        const ask = { text: "Kiski pichhli visit?", speech: "किसकी पिछली विज़िट?" };
        setStage((open) => open && { ...open, replied: true, miss: true, text: displaySpoken(ask, langRef.current), speech: ask.speech });
        void sayOffline(ask, false);
        return;
      }
    }
    // after screens and reports: "supervisor wala dikhao" is a request, not a question about her
    if (!pending && pauseKind(transcript, households)) return goToSleep(); // talking among themselves, or "ek minute": she rests
    const about = aboutTopic(transcript, households);
    if (about === "sleep") return goToSleep();
    if (about && !pending) {
      const answer = aboutAnswer(about);
      if (answer.card) {
        setSheet(null); // the typing sheet would close orb mode again
        setLastHeard(""); // the card stays up while she listens for the next question
        const text = displaySpoken(answer.line, langRef.current);
        setStage({ actions: [{ type: "show_about", topic: about, card: answer.card.card, points: answer.card.points, beats: answer.card.beats }], replied: true, text, speech: answer.line.speech });
      }
      void sayBaked(answer);
      return;
    }
    if (!pending) {
      if (/\b(hisaab|hisab|earning|earnings|kamai|paise)\b|हिसाब|कमाई|पैसे/iu.test(transcript)) {
        setSheet(null);
        setScreen("hisaab");
        window.scrollTo(0, 0);
        void loadHisaab();
        const currentHisaab = hisaab ?? readCache<HisaabData>("hisaab");
        if (currentHisaab) offlineCards({ type: "show_hisaab", hisaab: currentHisaab });
        if (currentHisaab?.speech) void sayOffline({ text: currentHisaab.text, speech: currentHisaab.speech }, false);
        return;
      }
      if (/\b(aaj kahan|aaj ke ghar|today'?s?\s+homes?)\b|आज\s+(?:कहाँ|के\s+घर)/iu.test(transcript)) {
        setSheet(null);
        setScreen("home");
        window.scrollTo(0, 0);
        void loadToday();
        const currentToday = today ?? readCache<Today>("today");
        if (currentToday) offlineCards({ type: "show_today", today: currentToday });
        if (currentToday?.speech) void sayOffline({ text: currentToday.text, speech: currentToday.speech }, false);
        return;
      }
    }
    if (pending && offlineChange.test(transcript)) return changeOffline();
    if (pending && !pending.draft.missing.length && offlineYes.test(transcript)) return confirmOffline();
    const draft = draftFrom(transcript, households, undefined, pending?.draft.fields);
    setOfflineTurn({ draft, transcript: pending ? `${pending.transcript}. ${transcript}` : transcript });
    setOfflineForm(null);
    setChecklistName(lookupHouseholdName(draft.fields.beneficiary_id, draft.fields.beneficiary_name, households, langRef.current));
    setSheet("offline");
    void sayOffline(draft.question ?? draft.readback, true);
  }

  function confirmOffline() {
    const turn = offlineTurnRef.current;
    if (!turn || turn.draft.missing.length) return;
    setOfflineTurn(null);
    saveOffline(visitFrom(turn));
  }

  function changeOffline() {
    const turn = offlineTurnRef.current;
    if (!turn) return;
    const fields = turn.draft.fields;
    openOfflineForm(fields.beneficiary_id !== null && fields.visit_type ? { initial: visitFrom(turn), transcript: turn.transcript }
      : { transcript: turn.transcript });
    void sayOffline(offlineLines.change, false);
  }

  useEffect(() => {
    const reconnect = () => {
      setOnline(true);
      refreshHome();
      void cacheChecklist();
      void syncQueue();
      void voiceStatus().then(({ stt }) => setMode(stt)).catch(() => {});
    };
    const disconnect = () => { setOnline(false); endExample(); stopVoice(); };
    const navigate = () => {
      endExample({ stay: true });
      stopVoice();
      setLastHeard("");
      setLastReply("");
      setFailure(null);
      setSheet(null);
      setPanels(keepDraft);
      setExpectReply(false);
      setPrompt("");
      setHouseholdAdded(null);
      const previous = activePage.current;
      const next = routeFromHash();
      if (next === "hisaab" || next === "anm") setUndoEntry(null);
      setStage(null);
      const guide = tourStage.current;
      if (guide >= 0 && !(guide === 1 && (next === "household" || next === "home"))
        && !(guide === 5 && (next === "hisaab" || next === "home")) && !(guide === 6 && next === "anm")) {
        closeTour(false);
      }
      if (guide === 1 && previous === "household" && next === "home") moveTour(2);
      if (previous === "home" && next === "household") todayScroll.current = window.scrollY;
      activePage.current = next;
      remember(next, householdIdFromHash());
      setPage(next);
      setHouseholdId(householdIdFromHash());
      if (next === "hisaab") void loadHisaab();
      requestAnimationFrame(() => {
        if (next === "home" && previous === "household") {
          if (todayScroll.current !== null) window.scrollTo(0, todayScroll.current);
          else document.getElementById("today-title")?.scrollIntoView();
        } else window.scrollTo(0, 0);
      });
    };
    const workerSync = (event: MessageEvent) => { if (event.data?.type === "sync") void syncQueue(); };
    navigator.serviceWorker?.addEventListener("message", workerSync);
    window.addEventListener("hashchange", navigate);
    window.addEventListener("online", reconnect);
    window.addEventListener("offline", disconnect);
    if (navigator.onLine) reconnect();
    else {
      refreshHome();
      void syncQueue();
    }
    return () => {
      navigator.serviceWorker?.removeEventListener("message", workerSync);
      window.removeEventListener("hashchange", navigate);
      window.removeEventListener("online", reconnect);
      window.removeEventListener("offline", disconnect);
      listening.current?.controller.abort();
      cancelSpeech();
      window.clearTimeout(undoTimer.current);
    };
  }, []);

  // While "offline", keep asking the server: a web view can miss the online event after the screen sleeps.
  useEffect(() => {
    if (online) return;
    const probe = () => {
      if (!isLocalOnlyMode() && document.visibilityState === "visible") {
        void api.reachable().then((up) => { if (up) window.dispatchEvent(new Event("online")); });
      }
    };
    probe();
    const timer = window.setInterval(probe, 10_000);
    document.addEventListener("visibilitychange", probe);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", probe);
    };
  }, [online]);

  // A home fetch that failed during a network blip retries by itself, so the list doesn't stay stuck on the error.
  useEffect(() => {
    if (!homeFailed && !hisaabFailed) return;
    const retry = () => {
      if (document.visibilityState !== "visible" || !navigator.onLine) return;
      if (homeFailed) void loadToday();
      if (hisaabFailed) void loadHisaab();
    };
    const timer = window.setInterval(retry, 8_000);
    document.addEventListener("visibilitychange", retry);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", retry);
    };
  }, [homeFailed, hisaabFailed]);

  useEffect(() => {
    if ((!desktop && page !== "home") || !today?.items.some((item) => item.household_id === confirmedHousehold && item.done_today)) return;
    const timer = window.setTimeout(() => setConfirmedHousehold(null), 650);
    return () => window.clearTimeout(timer);
  }, [confirmedHousehold, desktop, page, today]);

  async function capture(auto: boolean, hold = false) {
    if (example.current || (auto && micMutedRef.current)) return; // the mic stays closed until she presses it herself
    if (tourOpen && tourStage.current !== 3 && tourStage.current !== 4) return;
    const epoch = stopVoice();
    const controller = new AbortController();
    const activeListen = { controller, stopped: false };
    listening.current = activeListen;
    const attempts = auto ? 2 : 1;
    try {
      for (let attempt = 0; attempt < attempts; attempt++) {
        try {
          const transcript = await (hold ? startHold : listenOnce)({
            signal: controller.signal,
            onState: (state) => {
              if (!controller.signal.aborted && !activeListen.stopped) micState(state, hold);
            },
            onLevel: hearMic,
            onPartial: (text) => { if (!controller.signal.aborted) setPartial(heardText(text)); },
          });
          if (epoch === voiceEpoch.current && transcript.trim()) {
            if (tourStage.current === 3) {
              const name = tourSample?.aliases.find((alias) => /^[a-z]+$/i.test(alias)) ?? tourSample?.name.split(" ")[0];
              if (name && (transcript.toLowerCase().includes(name.toLowerCase()) || transcript.includes(tourSample!.name_hi.split(" ")[0]))) runTourSample();
              else setVoiceMessage(t("tourPracticeMismatch", undefined, langRef.current));
            } else if (tourStage.current === 4) {
              if (/^(haan|han|yes|हाँ|हां|सही है|sahi hai)(?:\s+(?:didi|दीदी))?[.!।]*$/iu.test(transcript.trim())) submit("haan darj karo");
              else setVoiceMessage(t("tourPracticeConfirmHint", undefined, langRef.current));
            } else submit(transcript.trim());
            return;
          }
        } catch (error) {
          if (controller.signal.aborted) return;
          const code = error instanceof Error ? error.message : "no-speech";
          if (code === "local-only") {
            void captureOffline(hold);
            return;
          }
          if (code === "stt-recorded-fallback") {
            // Rate limit / budget / Sarvam hiccup: silently keep the recorded audio locally for transcription later.
            const audio = lastRecordedAudio();
            if (audio?.size) {
              openOfflineForm({ audio });
              void sayOffline(offlineLines.recorded, false);
              return;
            }
          }
          if (auto && code === "no-speech") {
            setPartial("");
            continue;
          }
          if (code === "not-allowed" && isNativeApp()) openOfflineForm(null);
          // The live stream died under her: always say so, even on a hands-free listen. The next one uses /api/stt.
          if (code === "stt-retry") {
            missed(offlineLines["not-heard"]);
            setVoiceMessage(voiceErrorText("no-speech"));
            return;
          }
          // A silent follow-up listen she did not ask for stays quiet.
          if (!auto) {
            if (code === "no-speech") missed(offlineLines["not-heard"]);
            else setStage((open) => open && { ...open, replied: true, miss: true, text: voiceErrorText(code), speech: "" });
          }
          setVoiceMessage(voiceErrorText(code));
          return;
        }
      }
    } finally {
      if (listening.current?.controller === controller) {
        listening.current = undefined;
        setPhase("idle");
        setPartial("");
      }
    }
  }

  async function say(reply: SpokenText, expectReply: boolean, epoch: number, readToday: boolean, practiceCue = false, danger?: SpokenText) {
    const visible = displaySpoken(reply, langRef.current);
    if (replyModeRef.current === "visual") {
      setLastReply(visible);
      // Silent mode: the slips are the reply. Danger is still spoken, briefly.
      if (danger) {
        await (example.current ? speakMicClosed : speak)(danger.speech);
        if (epoch !== voiceEpoch.current) return;
      }
      if (practiceCue) await tourCue.current?.();
      return;
    }
    setSpokenCaption(visible);
    setLastReply(visible);
    setPhase("speaking");
    setHighlighted(readToday);
    await (example.current ? speakMicClosed : speak)(reply.speech);
    if (epoch !== voiceEpoch.current) return;
    setSpokenCaption("");
    setPhase("idle");
    setHighlighted(false);
    if (practiceCue) await tourCue.current?.();
    if (epoch !== voiceEpoch.current) return;
    // Orb mode is hands-free: while it is up she just keeps talking, no second press.
    if ((bargedIn() || expectReply || stageOpen.current) && navigator.onLine && !isLocalOnlyMode()) void capture(true);
  }

  function applyReply(response: ConversationReply) {
    const currentPage = activePage.current;
    let nextPage = currentPage;
    let infoPage: "home" | "hisaab" | "household" | null = null;
    let nextHousehold: number | null = null;
    let nextPanels: ConversationPanel[] | null = null;
    for (const action of response.actions) {
      switch (action.type) {
        case "show_draft":
        case "disambiguate":
        case "duplicate":
          nextPage = "draft";
          (nextPanels ??= []).push(action);
          break;
        case "confirmed":
          nextPage = "result";
          (nextPanels ??= []).push(action);
          setEarned(action.result.earned_total);
          setConfirmedHousehold(action.result.visit.household_id);
          if (action.result.alerts.length) navigator.vibrate?.([160, 80, 160]);
          else navigator.vibrate?.(40);
          if (action.result.visit.transcript) armUndo({ kind: "online", transcript: action.result.visit.transcript });
          void loadToday();
          break;
        case "show_today":
          setToday(action.today);
          setTodayUpdatedAt(formatTime(new Date(), langRef.current));
          setHomeFailed(false);
          nextPage = infoPage = "home";
          nextPanels ??= [];
          break;
        case "show_hisaab":
          applyHisaab(action.hisaab);
          setApprovalsAsked(action.focus === "approvals");
          nextPage = infoPage = "hisaab";
          nextPanels ??= [];
          break;
        case "show_household":
        case "household_added":
          if (householdIdFromHash() !== action.household.id) openedByVoice.current = action.household.id;
          nextPage = "household";
          if (action.type === "show_household") infoPage = "household";
          nextHousehold = action.household.id;
          nextPanels ??= [];
          setHouseholdAdded(action.type === "household_added" ? nextHousehold : null);
          if (action.type === "household_added") void cacheChecklist();
          break;
        case "navigate":
          // goBack() moves by itself; nextPage stays put so nothing below moves again.
          setStage(null);
          if (action.to === "settings") setSheet("settings");
          else goBack();
          break;
        case "cancelled":
          nextPage = "home";
          nextPanels = [];
          break;
        case "sleep":
          goToSleep();
          break;
      }
    }
    if (infoPage !== null && nextPanels?.some((panel) => panel.type === "show_draft")) nextPage = infoPage;
    if (nextPanels) setPanels(nextPanels);
    if (nextPage !== currentPage || nextHousehold !== null) {
      if (currentPage === "home" && nextHousehold !== null) todayScroll.current = window.scrollY;
      setScreen(nextPage, nextPage === "household" ? nextHousehold : null);
      window.scrollTo(0, 0);
    }
    return nextPage === "home" && response.actions.some((action) => action.type === "show_today");
  }

  function submit(transcript: string, selectedHousehold?: number, startHousehold = false, isSample = false, assumeOnline = false) {
    if (actionLocked.current) return;
    const screen = activePage.current === "anm" ? "home" : activePage.current;
    const draft = pendingDraft(panels);
    const guide = tourStage.current;
    const guided = guide === 3 || guide === 4;
    const goOffline = () => {
      stopVoice();
      setBrain("rules");
      setTypingSeed("");
      setEditFieldHint("");
      offlineHeard(transcript);
    };
    if (isLocalOnlyMode() && !guided) return goOffline();
    if (!online && !guided && !assumeOnline) {
      // "Offline" may be stale (Android web views miss the online event after the screen sleeps): ask the server first.
      void api.reachable().then((up) => {
        if (!up) return goOffline();
        window.dispatchEvent(new Event("online"));
        submit(transcript, selectedHousehold, startHousehold, isSample, true);
      });
      return;
    }
    const target = draft?.fields.beneficiary_id;
    const saving = target != null && /^(haan|han|yes|हाँ|हां|sahi hai|save kar|darj kar|nayi visit darj karein)/i.test(transcript.trim());
    void run(async () => {
      const epoch = stopVoice();
      setLastHeard(transcript);
      setLastReply("");
      // After a recap, the visit she now speaks builds its cards from nothing, like any other.
      setStage((open) => open && (open.actions.some((action) => action.type === "show_household")
        ? { actions: [], replied: false, text: "", speech: "" } : open));
      const previous = saving ? await api.household(target) : null;
      let response: ConversationReply;
      // Show & play a short "ek second…" cue ONLY if the model takes > 1.5 s.
      const waitTimer = window.setTimeout(() => {
        if (epoch !== voiceEpoch.current || replyModeRef.current === "visual") return;
        setVoiceMessage(t("voiceWaitMoment", undefined, langRef.current));
        void speakOffline("एक सेकंड");
      }, 1500);
      const turnKey = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
      const ask = (via: typeof api.converse) =>
        via(startHousehold ? null : sessionId.current, transcript, screen, selectedHousehold, guided || undefined, turnKey);
      try {
        try {
          // The duplex socket opens the mic to connect, so an example takes the plain request.
          response = await ask(example.current ? api.converse : converse);
        } catch (error) {
          // A network blip: one quiet retry before the offline flow (the same turn id never applies a turn twice).
          // A busy server already answered within its 8 s deadline, so 429/503 go straight to the phone's own brain.
          if (!(error instanceof ApiError) || error.status !== 0 || !navigator.onLine || isLocalOnlyMode()) throw error;
          await new Promise((resolve) => window.setTimeout(resolve, 800));
          if (epoch !== voiceEpoch.current) return;
          response = await ask(api.converse);
        }
      } catch (error) {
        window.clearTimeout(waitTimer);
        if (error instanceof ApiError && (error.status === 422 || error.status === 409)) {
          // Retrying the same words cannot help (nothing heard, or another turn landed first): ask her to say it again.
          void say(offlineLines["not-heard"], true, epoch, false);
          return;
        }
        if (!previous && !guided && error instanceof ApiError && (error.status === 429 || error.status === 503 || error.status === 0)) {
          // Never show 429 or try-later walls: degrade silently to the local rules brain + stitched Bulbul clips.
          setBrain("rules");
          setTypingSeed("");
          setEditFieldHint("");
          offlineHeard(transcript);
          return;
        }
        if (!previous || target == null || !(error instanceof ApiError) || (error.status !== 0 && error.status < 500)) throw error;
        const check = async () => {
          const latest = await api.household(target);
          const previousIds = new Set(previous.recent_visits.map((visit) => visit.id));
          const saved = latest.recent_visits.some((visit) => !previousIds.has(visit.id)
            && visit.visit_type === draft?.fields.visit_type && visit.transcript === draft?.transcript);
          if (saved) {
            setPanels([]);
            setScreen("household", target);
            setExpectReply(false);
            setVoiceMessage(t("draftAlreadySaved", undefined, langRef.current));
            refreshHome();
          } else setFailure({ text: t("draftNotFoundRetry", undefined, langRef.current), retry: () => submit(transcript) });
        };
        const checkMsg = t("draftCheckSaved", undefined, langRef.current);
        setFailure({ text: checkMsg, retry: () => void run(check, checkMsg) });
        return;
      } finally {
        window.clearTimeout(waitTimer);
      }
      setVoiceMessage("");
      if (epoch !== voiceEpoch.current) {
        if (isSample && !guided) dropDraft(response.session_id); // cancelled while Didi was thinking
        return;
      }
      const openedDraft = response.actions.find((action) => action.type === "show_draft");
      const beneficiary = openedDraft?.draft.fields.beneficiary_id;
      const confirmed = response.actions.find((action) => action.type === "confirmed");
      if (guide === 3) {
        const fields = openedDraft?.draft.fields;
        if (!fields || beneficiary !== tourSample?.id || fields.visit_type !== "ANC" || fields.symptoms.length
          || !fields.services_given.includes("bp_check") || openedDraft.draft.missing.length) {
          throw new Error("The practice draft did not match the prepared sample");
        }
        moveTour(4);
      } else if (guide === 4 && response.actions.some((action) => action.type === "duplicate")) {
        if (target != null) tourUsed.current.add(target);
        setPanels([]);
        goHome();
        moveTour(3);
        setVoiceMessage(t("tourPracticeDuplicate", undefined, langRef.current));
        return;
      } else if (guide === 4 && confirmed) {
        setTourSaved(confirmed.result.claim_lines.length > 0);
        moveTour(5);
      }
      if (selectedHousehold !== undefined && beneficiary != null && beneficiary !== selectedHousehold) {
        throw new Error("Unexpected household in draft");
      }
      sessionId.current = response.session_id;
      if (epoch !== voiceEpoch.current) return;
      setBrain(response.brain);
      setSheet(null);
      setTypingSeed("");
      const expect = response.expect_reply && !(guide === 4 && confirmed);
      setExpectReply(expect);
      setPrompt(expect && !response.silent ? nextPrompt(response, langRef.current) : "");
      const readToday = applyReply(response);
      const quiet = response.silent || !response.reply.speech.trim();
      // an answer about herself comes with a card, so it opens orb mode when it is not open
      const about = response.actions.some((action) => action.type === "show_about");
      if (about) setLastHeard(""); // the card stays up while she listens for the next question
      setStage((open) => open || about ? {
        actions: response.actions, replied: true,
        text: quiet ? "" : displaySpoken(response.reply, langRef.current), speech: quiet ? "" : response.reply.speech,
      } : open);
      if (quiet) {
        // Stay completely quiet (fillers, side-talk, half-sentence, or "ruko"/"chup").
        if (expect && navigator.onLine && !isLocalOnlyMode() && replyModeRef.current === "voice") void capture(true);
      } else {
        // A house she opened by voice is listened to once Didi has said where it stands.
        const openedHouse = !openedDraft && response.actions.some((action) => action.type === "show_household");
        void say(response.reply, expect || openedHouse || (selectedHousehold !== undefined && beneficiary === selectedHousehold),
          epoch, readToday, guide === 3, confirmed?.result.alerts[0]);
      }
    }, isSample ? t("sampleFailed", undefined, langRef.current) : undefined);
  }

  /** Her next words are about this house. A draft already open for it keeps its own session. */
  function adoptHouse(id: number, session: string | null) {
    if (pendingDraft(panels)?.fields.beneficiary_id === id) return;
    sessionId.current = session;
    setPanels([]);
    setExpectReply(false);
    setPrompt("");
  }

  // Opening a house: Didi says where things stand, then listens. Nothing is written until the ASHA speaks.
  async function openHouse({ household, open_alerts }: HouseholdDetail) {
    const byVoice = openedByVoice.current === household.id;
    openedByVoice.current = null;
    if (byVoice || tourOpen || listening.current || actionLocked.current) return;
    const epoch = stopVoice();
    const recap = await api.recap(household.id).catch(() => null);
    if (!recap) return;
    // A draft waiting on another house keeps the session: she hears about this one but is not listened to.
    const other = pendingDraft(panels)?.fields.beneficiary_id;
    const listen = (other == null || other === household.id) && navigator.onLine && !isLocalOnlyMode()
      && (!isNativeApp() || await checkNativeMicPermission() === "granted");
    if (epoch !== voiceEpoch.current || householdIdFromHash() !== household.id) return;
    if (listen) adoptHouse(household.id, recap.session_id);
    await say(recap.reply, listen, epoch, false, false, open_alerts[0]);
    // say() listens by itself, except in silent mode.
    if (listen && replyModeRef.current === "visual" && epoch === voiceEpoch.current) void capture(true);
  }

  async function startVisit({ id }: HouseholdCard) {
    stopVoice();
    const recap = await api.recap(id).catch(() => null);
    if (householdIdFromHash() !== id) return;
    adoptHouse(id, recap?.session_id ?? null);
    tapMic();
  }

  function startMicCapture(hold = false) {
    if (actionLocked.current) return;
    orbLevel.current = 0;
    setLastHeard("");
    // Only a hold opens orb mode; a tap listens right here on the screen. The offline review sheet keeps its own screen.
    if (!sheet && hold) {
      setFailure(null);
      setStage({ actions: [], replied: false, text: "", speech: "" });
    }
    // A hold only opens orb mode; she lets go and talks, and the turn ends when she stops (not on release).
    if (!online || isLocalOnlyMode()) void captureOffline(false);
    else void capture(false, false);
  }

  function tapMic(hold = false) {
    endExample({ press: hold ? "hold" : "tap" });
    setMicMuted(false); // her own press is the wish to talk
    if (listening.current) {
      // Online a second tap is "mic off": nothing is sent, no thinking. Offline it still keeps the recording for later.
      if (navigator.onLine && !isLocalOnlyMode()) {
        stopListening();
        stopVoice();
        return;
      }
      listening.current.stopped = true;
      setPhase("transcribing");
      setPartial("");
      stopListening();
      return;
    }
    if (isNativeApp()) {
      void checkNativeMicPermission().then((perm) => {
        if (perm === "granted") startMicCapture(hold);
        else setShowMicRationale(true);
      });
      return;
    }
    startMicCapture(hold);
  }

  function holdMicStart() {
    // Holding while Didi talks, or while a tap turn is open, starts a fresh push-to-talk turn.
    if (listening.current) stopVoice();
    holdReleased.current = false;
    tapMic(true);
  }

  function holdMicEnd() {
    holdReleased.current = true;
    // Letting go does not end the turn: orb mode keeps listening until she stops talking.
    pageAfterHold.current?.();
    pageAfterHold.current = null;
  }

  function closeStage() {
    endExample();
    stopVoice();
    setStage(null);
  }

  function chooseReplyMode(next: ReplyMode) {
    saveReplyMode(next);
    replyModeRef.current = next;
    setReplyModeState(next);
    // Silencing Didi mid-sentence leaves her answer on screen as cards. Turning the voice back on says nothing again:
    // it applies from her next reply, never a replay of the one on the screen.
    if (next === "visual" && phase === "speaking") stopVoice();
  }

  const micHold = useHold({
    canHold: !busy && phase !== "transcribing" && (!tourOpen || tourStep === 3 || tourStep === 4) && !listening.current,
    onTap: () => tapMic(), onHoldStart: holdMicStart, onHoldEnd: holdMicEnd,
  });

  async function allowNativeMic() {
    setShowMicRationale(false);
    const result = await requestNativeMicPermission({ skipNativeRationale: true });
    if (result.granted) {
      startMicCapture();
    } else {
      openOfflineForm(null);
      setVoiceMessage(t("voiceMicNotAllowed", undefined, langRef.current));
    }
  }

  function declineNativeMic() {
    setShowMicRationale(false);
    openOfflineForm(null);
  }

  function saveOffline(visit: QueuedVisit) {
    void run(async () => {
      await visitQueue.add(visit);
      setQueueCount((count) => count + 1);
      setSheet(null);
      setOfflineForm(null);
      armUndo({ kind: "offline", visit });
      const household = households.find((item) => item.id === visit.household_id);
      const alerts = household && rules && visit.confirmed !== false
        ? offlineAlerts(rules.danger_rules, household, visit.visit_type, visit.symptoms, new Date(visit.recorded_at), visit.child_age_days) : [];
      setOfflineDanger(alerts);
      if (alerts.length) navigator.vibrate?.([160, 80, 160]);
      else navigator.vibrate?.(40);
      const willSyncNow = navigator.onLine && !(isLocalOnlyMode() && Boolean(visit.audio));
      const lines = willSyncNow ? alerts : [...alerts, offlineLines.saved];
      if (lines.length) void sayOffline({ text: lines.map((line) => line.text).join(" "), speech: lines.map((line) => line.speech).join(" ") }, false, alerts[0]);
      if (willSyncNow) {
        void navigator.serviceWorker?.ready
          .then((registration) => (registration as ServiceWorkerRegistration & { sync?: { register(tag: string): Promise<void> } }).sync?.register("visits"))
          .catch(() => {});
        void syncQueue();
      }
    }, t("offlineSaveFailed", undefined, langRef.current));
  }

  function saveChecklist(visit: QueuedVisit) {
    const form = offlineForm;
    const initial = form?.initial;
    const same = initial && initial.household_id === visit.household_id && initial.visit_type === visit.visit_type;
    saveOffline({
      ...(same ? { pregnancy_month: initial.pregnancy_month, child_age_days: initial.child_age_days, readings: initial.readings,
        other: initial.other, referral_made: initial.referral_made } : {}),
      ...visit, transcript: form?.transcript, audio: form?.audio,
    });
  }

  function saveAudioOnly(household: Household) {
    const types: Record<Household["category"], VisitType> = { pregnant: "ANC", newborn: "HBNC", child: "OTHER", eligible_couple: "FP_REFERRAL" };
    saveOffline({
      client_id: visitId(), household_id: household.id, visit_type: types[household.category], symptoms: [], services_given: [],
      recorded_at: localVisitTime(new Date()), audio: offlineForm?.audio, confirmed: false,
    });
  }

  useEffect(() => {
    if (!desktop || page === "anm" || sheet || (tourOpen && tourStep !== 3 && tourStep !== 4)) return;
    const keyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing) return;
      if (event.key === "Escape" && (listening.current || phase !== "idle" || stage)) {
        if (tourOpen) return;
        event.preventDefault();
        closeStage();
      }
      if (event.code !== "Space" || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      const target = event.target;
      if (target instanceof HTMLElement && (target.isContentEditable || target.closest("input, textarea, select, [role='textbox']"))) return;
      event.preventDefault();
      if (!event.repeat && !actionLocked.current && phase !== "transcribing" && (!tourOpen || phase !== "speaking")) tapMic();
    };
    window.addEventListener("keydown", keyDown);
    return () => window.removeEventListener("keydown", keyDown);
  });

  const failureNotice = failure && <Notice onRetry={failure.retry}>{failure.text}</Notice>;
  const openType = (seed = "", fieldHint = "") => {
    if (example.current) example.current.changing = true;
    setTypingSeed(seed);
    setEditFieldHint(fieldHint);
    if (!desktop) openSheet("typing");
    else {
      stopVoice();
      if (desktopInput.current) {
        if (seed) desktopInput.current.value = seed;
        desktopInput.current.focus();
      }
    }
  };
  const quickReply = expectReply && online && !panels.some((panel) => panel.type === "show_draft" || panel.type === "disambiguate" || panel.type === "duplicate");
  // Haan / Nahi only for a true yes/no question; anything that asks who, which or what is answered by voice or by picking a house.
  const yesNo = isYesNo(prompt);
  const houseChoices = !yesNo && isOpenQuestion(prompt) && /ghar|kiske|kisse|kisko|naam|घर|नाम|किस/iu.test(prompt)
    ? (today?.items ?? []).filter((item) => !item.done_today).slice(0, 6) : [];
  const quickCard = quickReply && prompt !== ""; // the card says the prompt, so the voice dock below stays quiet
  const quickActions = quickCard && <div className="card stack quick-reply">
    <p>{prompt}</p>
    {yesNo ? <div className="answer-actions">
      <button type="button" className="button button--gold" disabled={busy} onClick={() => submit("haan")}><Icon name="check" /> {t("quickYes")}</button>
      <button type="button" className="button button--outline" disabled={busy} onClick={() => submit("nahi")}>{t("quickNo")}</button>
    </div> : <>
      {houseChoices.length > 0 && <div className="house-choices">
        {houseChoices.map((item) => <button key={item.household_id} type="button" className="button button--outline" disabled={busy}
          onClick={() => submit(item.name)}>{displayName(item, lang)}</button>)}
      </div>}
      <p className="quick-hint"><Icon name="mic" size={18} /> {houseChoices.length > 0 ? t("quickHintSpeakOrPick") : t("quickHintSpeak")}</p>
    </>}
  </div>;

  const handoverShown = !!playing && exampleStep === "turn" && !busy && phase === "idle";
  const handover = handoverShown && <ExampleHandover mode={playing.mode} inStage={!!stage} disabled={busy}
    count={playing.guided ? `${playing.at + 1}/${playing.queue.length}` : undefined}
    onNext={playing.at + 1 < playing.queue.length ? () => playExample(playing.queue, playing.at + 1, playing.guided) : undefined}
    onDone={() => endExample()} />;

  const openingMic = phase === "opening";
  const viewingInfo = page === "home" || page === "hisaab" || page === "household";
  const suspendedDraft = viewingInfo ? pendingDraft(panels) : undefined;
  const pendingLine = t("offlineQueuedLine", { count: queueCount });
  const voice = page === "anm" || desktop ? null : <VoiceDock phase={openingMic || stage ? "idle" : phase} waiting={!openingMic && busy}
    partial={partial} spoken={quickCard && spokenCaption.trim() === prompt.trim() ? "" : spokenCaption} prompt={online && !quickCard ? prompt : ""}
    message={openingMic ? t("voiceOpening") : voiceMessage || (online ? "" : t("voiceOfflineHint"))}
    offline={!online} failure={!openingMic && !sheet ? failure : null}
    hold={micHold} onSamples={() => openSheet("samples")} onType={() => {
      endExample();
      if (online) openType();
      else openOfflineForm(null);
    }}
    example={!!playing} handover={!stage && !sheet && handover} />;

  const resumeDraftName = suspendedDraft
    ? lookupHouseholdName(suspendedDraft.fields.beneficiary_id, suspendedDraft.fields.beneficiary_name, households, lang) || t("draftResumeMissingName")
    : "";
  const resumeVisit = suspendedDraft && <button type="button" className="draft-resume" onClick={() => {
    setScreen("draft");
    window.scrollTo(0, 0);
  }}>
    <span>{t("draftResumeLabel", { name: resumeDraftName })}</span>
    <span className="draft-resume-action">{t("draftResumeAction")} <Icon name="arrow" size={17} /></span>
  </button>;

  const localOnly = engineMode === "local";
  const effectiveOnline = online && !localOnly;
  const engineLabel = engineMode === "online" ? t("engineModeOnline")
    : engineMode === "local" ? t("engineModeLocal")
    : engineMode === "gemini" ? t("engineModeGemini")
    : t("engineModeAuto");
  const offlineStatus = !effectiveOnline && page !== "anm" && <p className="offline-status" role="status"><Icon name="offline" size={19} />
    {queueCount > 0 ? pendingLine : (localOnly && online ? t("engineLocalBanner") : t("offlineBanner"))}</p>;

  const offlineAlertCard = page !== "anm" && offlineDanger.length > 0 && <AlertCard alerts={offlineDanger} action={
    <button className="button button--danger" type="button" onClick={() => setOfflineDanger([])}>{t("dangerDismiss")}</button>
  } />;

  const undoBanner = undoEntry && page !== "anm" && <div className="undo-bar" role="status">
    <span>{t("undoSavedMessage")}</span>
    <button type="button" className="button button--outline" onClick={() => void triggerUndo()}>
      <Icon name="undo" size={18} /> {t("undoButton")}
    </button>
  </div>;

  const surface = <>
    {(page === "draft" || page === "result") && <Suspense fallback={null}><ConversationCards panels={panels} households={households} expectReply={expectReply}
      reviewing={phase === "speaking"} prompt={prompt} busy={busy || !online}
      onTurn={submit} onType={() => openType()} onEditField={(field) => openType("", field)} onDone={goHome} /></Suspense>}
    {page === "household" && householdId !== null && <Suspense fallback={null}><HouseholdScreen key={householdId} id={householdId}
      added={householdAdded === householdId}
      offline={!online} reloadKey={serverVersion} busy={busy} onOpened={(detail) => void openHouse(detail)}
      onStart={(household) => void startVisit(household)} /></Suspense>}
    {page === "hisaab" && <Suspense fallback={null}><Hisaab
      data={hisaab} households={households} failed={hisaabFailed} onRetry={() => void loadHisaab()} onSpeak={() => submit("Mera hisaab")}
      busy={busy || !online} approvalsAsked={approvalsAsked}
    /></Suspense>}
  </>;

  const featured = desktop ? today?.items.find((item) => urgencyOf(item) === "danger") ?? today?.items.find((item) => !item.done_today) : undefined;
  const home = <Home today={today} updatedAt={todayUpdatedAt} earned={earned} stuck={hisaab?.pending_followup_total} highlighted={highlighted} offline={!online}
    actions={desktop ? undefined : quickActions} voice={voice} sidebar={desktop} featuredId={featured?.household_id}
    failed={homeFailed} onRetry={() => void loadToday()} onSpeak={() => { endExample(); submit("Aaj kahan jaana hai?"); }}
    onHisaab={() => {
      endExample();
      if (!online || isLocalOnlyMode()) openHisaabScreen();
      else submit("Mera hisaab");
    }} busy={busy} confirmedHousehold={confirmedHousehold} />;

  const queueNotice = page !== "anm" && online && queueCount > 0 && <Notice onRetry={syncFailed ? () => void syncQueue() : undefined}>
    <Icon name="offline" /> {t("offlineOnlineQueued", { count: queueCount })}
    {queueConflict && <><br />{t("offlineConflictNote")}</>}
  </Notice>;

  const syncStatus = page !== "anm" && syncNote && <p className="offline-status offline-status--synced" role="status">
    <Icon name="check" size={19} /> {syncNote}
  </p>;

  const heard = partial || lastHeard;
  const desktopScreen = desktop && page !== "anm";
  const practiceAudioKey = tourSample?.aliases.find((alias) => /^[a-z]+$/i.test(alias)) ?? tourSample?.name.split(" ")[0];
  const practiceDisplayName = tourSample ? displayName(tourSample, lang).split(" ")[0] : undefined;
  const guideTryBox = desktop && tourStep === 3 && !!practiceDisplayName && !!voiceMessage && phase === "idle";
  const sheetTitles: Record<InputSheet, string> = {
    samples: t("sheetExamples"),
    typing: t("sheetTyping"),
    offline: t("sheetOffline"),
    settings: t("settingsTitle"),
  };

  const stageView: StageView = phase === "listening" || phase === "opening" ? "listening"
    : phase === "speaking" ? "speaking"
      : busy || phase === "transcribing" || (!stage?.replied && !micMuted) ? "thinking" : "cards";
  // Live cards: the on-device extractor reads her words as they arrive; the server's draft replaces it once it replies.
  const confirmedTurn = stage?.actions.find((action) => action.type === "confirmed");
  const draftTurn = stage?.actions.find((action) => action.type === "show_draft");
  const hearing = (phase === "listening" ? partial : stage && !stage.replied ? lastHeard : "").trim();
  const heardFields = useMemo(() => {
    if (!hearing) return null;
    const { fields } = draftFrom(hearing, households);
    return fields.beneficiary_id !== null || fields.symptoms.length || fields.services_given.length || Object.keys(fields.readings ?? {}).length
      ? fields as DraftFields : null;
  }, [hearing, households]);
  const liveSource = confirmedTurn?.result.visit ?? draftTurn?.draft.fields ?? heardFields;
  const liveName = !liveSource ? "" : "household_id" in liveSource
    ? lookupHouseholdName(liveSource.household_id, "", households, lang)
    : lookupHouseholdName(liveSource.beneficiary_id, liveSource.beneficiary_name, households, lang);
  const facts = liveSource ? liveFacts(liveSource, liveName) : [];
  const livePhase: LivePhase = confirmedTurn ? "sealed"
    : draftTurn && !draftTurn.draft.missing.length && !draftTurn.draft.candidates.length ? "card" : "orbit";
  const showLive = !!stage && !stage.landed && facts.length > 0;

  // Orb mode ends when the visit is saved, when she closes it, or after 8 s with nothing to show.
  // A sheet or a retry notice needs the screen at once.
  const story = useMemo(() => storyOf(stage?.actions ?? []), [stage?.actions, lang]);
  const orbShows = !!stage && (showLive || story.length > 0 || replyCards(stage.actions, households).length > 0);
  useEffect(() => {
    if (!stage) return;
    if (sheet || failure) { setStage(null); return; }
    if (orbShows || phase !== "idle" || busy || playing || micMuted) return;
    const timer = window.setTimeout(() => setStage(null), 8_000);
    return () => window.clearTimeout(timer);
  }, [stage, orbShows, phase, busy, sheet, failure, playing, micMuted]);

  function landed() {
    if (confirmedTurn?.result.alerts.length) setStage((open) => open && { ...open, landed: true });
    else setStage(null); // only the overlay goes: Didi may still be speaking the confirmation
  }

  const stageDraft = pendingDraft(panels);
  const stageFooter = stageDraft && !stageDraft.missing.length && !stageDraft.candidates.length
    && stage?.actions.some((action) => action.type === "show_draft") ? <>
      <button type="button" className="button button--gold" disabled={busy} onClick={() => submit("haan darj karo")}><Icon name="check" /> {t("draftConfirm")}</button>
      <button type="button" className="button button--outline" onClick={() => {
        if (!playing) return closeStage();
        stopVoice();
        setStage(null); // the example's draft is on the screen behind, ready to correct
      }}>{t("draftChange")}</button>
    </> : handoverShown ? undefined : <button type="button" className="button button--outline" onClick={closeStage}>{t("replyOk")}</button>;

  return <div className={`app${page === "anm" ? " app--anm" : desktop ? " app--workspace" : " app--has-dock"}${!desktop && page === "home" ? " app--today" : ""}`}>
    <Header desktop={desktop} today={today} earned={earned}
      onSettings={() => openSheet("settings")}
      onHome={(event) => {
        if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
          event.preventDefault();
          if (tourOpen && page === "anm") closeTour(false);
          goHome();
        }
      }} />
    {desktopScreen && <div className="desktop-workspace">
      <aside className="desktop-sidebar" aria-label={t("desktopSidebarAria")} data-tour="sidebar">{home}</aside>
      <div className="desktop-center" ref={center}>
        <div className="desktop-center-content">
          {resumeVisit}
          {offlineStatus}
          {undoBanner}
          {offlineAlertCard}
          {heard && <div className="desktop-context"><Icon name="mic" size={20} /><div><strong>{t("voiceHeardLabel")}</strong><p>{heard}</p></div></div>}
          {page === "home" && <Suspense fallback={null}><DesktopHome today={today} featured={featured} hisaab={hisaab} households={households} earned={earned} offline={!online} busy={busy}
            onStart={(item) => { endExample(); stopVoice(); setScreen("household", item.household_id); }} /></Suspense>}
          {surface}
          {quickActions}
          {lastReply && <div className="desktop-context desktop-context--reply"><Icon name="speaker" size={21} /><div><strong>{t("voiceReplyLabel")}</strong><p>{lastReply}</p></div></div>}
          {queueNotice}
          {syncStatus}
        </div>
      </div>
      <Suspense fallback={null}><DesktopVoice phase={phase} busy={busy} online={online}
        caption={voiceMessage || (phase === "listening" ? partial : spokenCaption || prompt)} failure={!sheet ? failure : null}
        inputRef={desktopInput} hold={micHold} onTurn={submit}
        onFocus={() => { if (!example.current?.changing) endExample(); }}
        exampleMode={exampleMode} onExampleMode={chooseExampleMode} onExample={playExample}
        example={!!playing} handover={!stage && !sheet && handover}
        practiceName={guideTryBox ? practiceDisplayName : undefined} onPractice={runTourSample} /></Suspense>
    </div>}
    {!desktop && <>
      {resumeVisit}
      {offlineStatus}
      {undoBanner}
      {offlineAlertCard}
      {surface}
      {page === "home" && home}
      {page !== "home" && quickActions}
      {queueNotice}
      {syncStatus}
      {page !== "home" && voice}
    </>}
    {sheet && <Sheet title={sheetTitles[sheet]} subtitle={sheet === "offline" ? checklistName : undefined}
      short={sheet !== "offline" && sheet !== "settings"} onClose={closeSheet} locked={busy && sheet !== "settings"}>
      {sheet !== "samples" && sheet !== "settings" && failureNotice}
      {sheet === "samples" && <div className="stack samples">
        <ExampleStart mode={exampleMode} onMode={chooseExampleMode} onPlay={playExample} disabled={busy || (!online && !localOnly)} />
        <ExampleList lang={lang} onPlay={playExample} disabled={busy || (!online && !localOnly)} />
        {debugMode && <details className="samples-providers">
          <summary>{t("debugTitle")}</summary>
          <small>{t("debugSummary", { brain: brain ? brainNames[brain] : "…", voice: engineMode === "gemini" ? "Gemini" : voiceModes[mode], engine: engineLabel })}</small>
        </details>}
      </div>}
      {sheet === "typing" && <TranscriptForm correction={page === "draft"} fieldHint={editFieldHint} initialText={typingSeed} onSubmit={submit} disabled={busy || (!online && !localOnly)} />}
      {sheet === "offline" && offlineTurn && <Suspense fallback={null}><OfflineReview draft={offlineTurn.draft} households={households} transcript={offlineTurn.transcript}
        listening={phase === "listening" || phase === "opening"} partial={partial} busy={busy}
        onYes={confirmOffline} onChange={changeOffline} onMic={() => tapMic()} /></Suspense>}
      {sheet === "offline" && !offlineTurn && <Suspense fallback={null}><OfflineChecklist key={offlineForm?.initial?.client_id ?? "blank"} households={households}
        cachedAt={householdsCachedAt} rules={rules} onSave={saveChecklist} busy={busy} onHouseholdChange={setChecklistName}
        initial={offlineForm?.initial} onSaveAudio={offlineForm?.audio ? saveAudioOnly : undefined}
        onRetry={() => void cacheChecklist()} /></Suspense>}
      {sheet === "offline" && handover}
      {sheet === "settings" && <Suspense fallback={null}><SettingsPanel lang={lang} onLang={chooseLang} textScale={textScale} onTextScale={changeTextScale}
        engineMode={engineMode} onEngineMode={chooseEngineMode} onServerChanged={handleServerChanged}
        onTour={openTour} tourAvailable={tourAvailable} /></Suspense>}
    </Sheet>}
    {stage && <Stage view={stageView} heard={partial || lastHeard} caption={stageView === "cards" ? (stage.miss ? stage.text : prompt || stage.text) : spokenCaption || stage.text}
      speech={stage.speech} story={story} cards={replyCards(stage.actions, households)} footer={showLive && livePhase === "sealed" ? undefined : stageFooter}
      live={showLive && <LiveCard facts={facts} phase={livePhase} date={today ? shortDate(today.date) : ""} visits={today?.items ?? []} onLanded={landed} />}
      ask={showLive && livePhase === "card" ? t("liveAsk") : undefined} mode={replyMode}
      keepCards={stage.replied && stage.actions.some((action) => action.type === "show_household" || action.type === "show_about")}
      hint={playing ? t("examplePlaying") : undefined} handover={handover}
      onMode={chooseReplyMode} onClose={closeStage} hold={micHold} muted={micMuted} onMute={toggleMute} />}
    {asleep && <main className="face face--intro face--asleep face--sleeping" onPointerUp={(event) => {
      if (!(event.target as Element).closest("button")) void wakeUp();
    }}>
      <div className="face-orb" aria-hidden="true"><LivingOrb state="idle" size={desktop ? 440 : 320} /></div>
      <button type="button" className={`text-button intro-hint${asleepHearing ? " intro-hint--listening" : ""}`} onClick={() => void wakeUp()}>
        {t(asleepHearing ? "introWakeSay" : "introWake")}</button>
    </main>}
    {playing && exampleStep === "cue" && <GestureCue mode={playing.mode} />}
    <Suspense fallback={null}><Notices online={online} hidden={page === "anm"} lines={hisaab?.lines} onChanged={() => void loadHisaab()}
      quiet={phase !== "idle" || busy || !!stage || page === "draft" || !!pendingDraft(panels) || offlineDanger.length > 0 || tourOpen || !!sheet || !!offlineTurn} /></Suspense>
    {showMicRationale && <Suspense fallback={null}><MicRationaleDialog onAllow={() => void allowNativeMic()} onUseForm={declineNativeMic} /></Suspense>}
    {tourOpen && <Suspense fallback={null}><GuidedTour index={tourStep} onMove={guideTo} onClose={closeTour} todayReady={Boolean(today)}
      desktop={desktop} page={page} practiceName={practiceDisplayName} practiceAudioKey={practiceAudioKey}
      tryBox={guideTryBox} practiceCue={tourCue}
      sampleMissing={tourSample === null} onSample={runTourSample} saved={tourSaved} phase={phase}
      message={failure?.text || voiceMessage} busy={busy} /></Suspense>}
  </div>;
}

if (import.meta.env.PROD && !isNativeApp() && "serviceWorker" in navigator) {
  void navigator.serviceWorker.register("/sw.js").catch(() => {});
  void navigator.storage?.persist?.().catch(() => false);
}

createRoot(document.getElementById("root")!).render(<RoleGate asha={<App />} />);
