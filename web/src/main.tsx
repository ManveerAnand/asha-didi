import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  api, ApiError, type Brain, type ConversationReply, type ConversationScreen,
  type HisaabData, type Household, type QueuedVisit, type RuleData, type SpokenText, type Today,
} from "./api";
import { ConversationCards, type ConversationPanel } from "./conversation";
import { Anm } from "./anm";
import { HouseholdScreen } from "./household";
import { offlineAlerts, readCache, visitQueue, writeCache } from "./offline";
import { SAMPLE_UTTERANCES } from "./samples";
import { Header, Hisaab, Home, VoiceDock } from "./screens";
import { GuidedTour, hasSeenTour, rememberTour } from "./tour";
import { Icon, Notice } from "./ui";
import { OfflineChecklist, Sheet, TranscriptForm } from "./visit";
import { cancelSpeech, listenOnce, speak, stopListening, voiceStatus, type VoiceMode } from "./voice";
import type { VoicePhase } from "./voice-orb";
import "./styles.css";

type Page = ConversationScreen | "anm";
type InputSheet = "samples" | "typing" | "offline";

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

const retryMessage = "Abhi baat nahi ban paayi. Phir koshish kar sakti hain.";
const voiceMessages: Record<string, string> = {
  "not-allowed": "Mic ki anumati nahi mili. Neeche se likh sakti hain.",
  unsupported: "Is phone mein mic se sunna uplabdh nahi hai. Neeche se likh sakti hain.",
  "no-speech": "Awaaz saaf nahi aayi. Dobara bol sakti hain ya likh sakti hain.",
  network: "Awaaz abhi nahi aa rahi. Dobara bol sakti hain ya likh sakti hain.",
};
const voiceModes: Record<VoiceMode, string> = { sarvam: "Sarvam", browser: "Browser", none: "Band" };
const brainNames: Record<Brain, string> = { gemini: "Gemini", sarvam: "Sarvam", rules: "Rules" };
const sheetTitles = { samples: "Sample aazmayein", typing: "Apni baat likhein", offline: "Offline visit" };
const sampleGroups = [
  { title: "Visit ke samples", entries: [[0, "Garbh ki jaanch"], [1, "Garbh mein khatre ka sanket"], [2, "Navjaat ko bukhar"], [4, "Teeka lagaya"], [5, "Parivar niyojan"], [6, "Ek jaise naam"]] },
  { title: "Hisaab aur badlav", entries: [[7, "Mera hisaab"], [3, "Mahina badlein"]] },
] as const;

function nextPrompt({ actions, expect_reply, reply }: ConversationReply) {
  if (!expect_reply) return "";
  for (const action of [...actions].reverse()) {
    if (action.type === "disambiguate") return "Kaun sa ghar? — Card chunein ya bolein";
    if (action.type === "show_draft") return action.draft.question?.text ?? "Sahi hai? — Haan ya Badlo";
  }
  return reply.text.trim().split(/(?<=[.!?])\s+/).reverse().find((sentence) => sentence.endsWith("?")) ?? reply.text;
}

function pendingDraft(panels: ConversationPanel[]) {
  return panels.find((panel) => panel.type === "show_draft" || panel.type === "duplicate")?.draft;
}

function keepDraft(panels: ConversationPanel[]) {
  return pendingDraft(panels) ? panels.filter((panel) => panel.type !== "confirmed") : [];
}

function App() {
  const [page, setPage] = useState(routeFromHash);
  const [householdId, setHouseholdId] = useState(householdIdFromHash);
  const [householdAdded, setHouseholdAdded] = useState<number | null>(null);
  const [online, setOnline] = useState(navigator.onLine);
  const [today, setToday] = useState<Today | null>(null);
  const [todayUpdatedAt, setTodayUpdatedAt] = useState<string | null>(null);
  const [hisaab, setHisaab] = useState<HisaabData | null>(null);
  const [earned, setEarned] = useState<number | null>(null);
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
  const [mode, setMode] = useState<VoiceMode>("none");
  const [brain, setBrain] = useState<Brain | null>(null);
  // Show which brain will answer before the first turn (same provider order as the server).
  useEffect(() => {
    fetch("/api/health").then((r) => r.json())
      .then((h) => setBrain((b) => b ?? (h.keys?.gemini ? "gemini" : h.keys?.sarvam ? "sarvam" : "rules")))
      .catch(() => {});
  }, []);
  const [highlighted, setHighlighted] = useState(false);
  const [sheet, setSheet] = useState<InputSheet | null>(null);
  const [sampleTurn, setSampleTurn] = useState<string | null>(null);
  const [panels, setPanels] = useState<ConversationPanel[]>([]);
  const [expectReply, setExpectReply] = useState(false);
  const [phase, setPhase] = useState<VoicePhase | "opening">("idle");
  const [partial, setPartial] = useState("");
  const [spokenCaption, setSpokenCaption] = useState("");
  const [prompt, setPrompt] = useState("");
  const [voiceMessage, setVoiceMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [tourOpen, setTourOpen] = useState(false);
  const [tourPending, setTourPending] = useState(() => !hasSeenTour());
  const [failure, setFailure] = useState<{ text: string; retry: () => void } | null>(null);
  const listening = useRef<{ controller: AbortController; stopped: boolean }>();
  const voiceEpoch = useRef(0);
  const sessionId = useRef<string | null>(null);
  const activePage = useRef(page);
  const todayScroll = useRef<number | null>(null);
  const actionLocked = useRef(false);
  const syncRunning = useRef(false);

  function stopVoice() {
    voiceEpoch.current += 1;
    listening.current?.controller.abort();
    listening.current = undefined;
    cancelSpeech();
    setPhase("idle");
    setHighlighted(false);
    setPartial("");
    setSpokenCaption("");
    setVoiceMessage("");
    return voiceEpoch.current;
  }

  function openSheet(next: InputSheet) {
    stopVoice();
    setFailure(null);
    setSampleTurn(null);
    setChecklistName("");
    setSheet(next);
  }

  function closeSheet() {
    if (actionLocked.current) return;
    setFailure(null);
    setSheet(null);
  }

  function setScreen(next: Page, nextHousehold: number | null = null) {
    const hash = nextHousehold !== null ? `#/ghar/${nextHousehold}`
      : next === "hisaab" || next === "anm" ? `#/${next}` : "#/";
    if (window.location.hash !== hash) window.history.pushState(null, "", hash);
    activePage.current = next;
    setPage(next);
    setHouseholdId(nextHousehold);
  }

  function goHome() {
    stopVoice();
    setFailure(null);
    setPanels(keepDraft);
    setExpectReply(false);
    setPrompt("");
    setHouseholdAdded(null);
    setScreen("home");
    window.scrollTo(0, 0);
  }

  const tourAvailable = phase === "idle" && !busy && !sheet;

  function openTour() {
    if (!tourAvailable || listening.current || actionLocked.current) return;
    stopVoice();
    rememberTour();
    setTourPending(false);
    setTourOpen(true);
  }

  function closeTour(finished: boolean) {
    cancelSpeech();
    setTourOpen(false);
    if (finished) requestAnimationFrame(() => {
      const orb = document.querySelector<HTMLButtonElement>('[data-tour="orb"]');
      orb?.scrollIntoView({ block: "nearest", behavior: "instant" });
      orb?.focus({ preventScroll: true });
      if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        orb?.querySelector(".voice-orb")?.animate(
          [{ transform: "scale(1)" }, { transform: "scale(1.15)" }, { transform: "scale(1)" }],
          { duration: 640, easing: "ease-in-out" },
        );
      }
    });
  }

  useEffect(() => {
    if (tourPending && tourAvailable) openTour();
  }, [tourPending, tourAvailable]);

  async function run(action: () => Promise<void>, text = retryMessage) {
    if (actionLocked.current) return;
    actionLocked.current = true;
    setBusy(true);
    setFailure(null);
    try {
      await action();
    } catch {
      setFailure({ text, retry: () => void run(action, text) });
    } finally {
      actionLocked.current = false;
      setBusy(false);
    }
  }

  async function loadToday() {
    try {
      setToday(await api.today());
      setTodayUpdatedAt(new Date().toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }));
      setHomeFailed(false);
    } catch {
      setHomeFailed(true);
    }
  }

  function applyHisaab(data: HisaabData) {
    setHisaab(data);
    setEarned(data.earned);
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

  async function cacheChecklist() {
    await Promise.allSettled([
      api.households().then((data) => {
        const stamp = new Date().toISOString();
        setHouseholds(data);
        setHouseholdsCachedAt(stamp);
        writeCache("households", data);
        writeCache("households-updated", stamp);
      }),
      api.rules().then((data) => { setRules(data); writeCache("rules", data); }),
    ]);
  }

  async function syncQueue() {
    if (syncRunning.current) return;
    syncRunning.current = true;
    setSyncFailed(false);
    let sent = false;
    try {
      const queued = await visitQueue.list();
      setQueueCount(queued.length);
      if (!navigator.onLine) return;
      setQueueConflict(false);
      for (const visit of queued) {
        try {
          const result = await api.sync(visit);
          await visitQueue.remove(visit.client_id);
          setQueueCount((count) => Math.max(0, count - 1));
          setEarned(result.earned_total);
          setConfirmedHousehold(result.visit.household_id);
          sent = true;
        } catch (error) {
          if (!(error instanceof ApiError) || error.status !== 409 || error.message !== "duplicate") throw error;
          setQueueConflict(true);
        }
      }
    } catch {
      setSyncFailed(true);
    } finally {
      syncRunning.current = false;
      if (sent) refreshHome();
    }
  }

  useEffect(() => {
    const reconnect = () => {
      setOnline(true);
      refreshHome();
      void cacheChecklist();
      void syncQueue();
      void voiceStatus().then(({ stt }) => setMode(stt)).catch(() => {});
    };
    const disconnect = () => { setOnline(false); stopVoice(); };
    const navigate = () => {
      stopVoice();
      setTourOpen(false);
      setFailure(null);
      setSheet(null);
      setPanels(keepDraft);
      setExpectReply(false);
      setPrompt("");
      setHouseholdAdded(null);
      const previous = activePage.current;
      const next = routeFromHash();
      if (previous === "home" && next === "household") todayScroll.current = window.scrollY;
      activePage.current = next;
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
    window.addEventListener("hashchange", navigate);
    window.addEventListener("online", reconnect);
    window.addEventListener("offline", disconnect);
    if (navigator.onLine) reconnect();
    else {
      if (routeFromHash() === "hisaab") setHisaabFailed(true);
      void syncQueue();
    }
    return () => {
      window.removeEventListener("hashchange", navigate);
      window.removeEventListener("online", reconnect);
      window.removeEventListener("offline", disconnect);
      listening.current?.controller.abort();
      cancelSpeech();
    };
  }, []);

  useEffect(() => {
    if (page !== "home" || !today?.items.some((item) => item.household_id === confirmedHousehold && item.done_today)) return;
    const timer = window.setTimeout(() => setConfirmedHousehold(null), 650);
    return () => window.clearTimeout(timer);
  }, [confirmedHousehold, page, today]);

  async function capture(auto: boolean) {
    if (tourOpen) return;
    const epoch = stopVoice();
    const controller = new AbortController();
    const activeListen = { controller, stopped: false };
    listening.current = activeListen;
    const attempts = auto ? 2 : 1;
    try {
      for (let attempt = 0; attempt < attempts; attempt++) {
        try {
          const transcript = await listenOnce({
            signal: controller.signal,
            onState: (state) => {
              if (!controller.signal.aborted && !activeListen.stopped) setPhase(state);
            },
            onPartial: (text) => { if (!controller.signal.aborted) setPartial(text); },
          });
          if (epoch === voiceEpoch.current && transcript.trim()) {
            submit(transcript.trim());
            return;
          }
        } catch (error) {
          if (controller.signal.aborted || activeListen.stopped) return;
          const code = error instanceof Error ? error.message : "no-speech";
          if (auto && code === "no-speech") {
            setPartial("");
            continue;
          }
          setVoiceMessage(voiceMessages[code] ?? voiceMessages["no-speech"]);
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

  async function say(reply: SpokenText, expectReply: boolean, epoch: number, readToday: boolean) {
    setSpokenCaption(reply.text);
    setPhase("speaking");
    setHighlighted(readToday);
    await speak(reply.speech);
    if (epoch !== voiceEpoch.current) return;
    setSpokenCaption("");
    setPhase("idle");
    setHighlighted(false);
    if (expectReply && navigator.onLine) void capture(true);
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
          void loadToday();
          break;
        case "show_today":
          setToday(action.today);
          setTodayUpdatedAt(new Date().toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }));
          setHomeFailed(false);
          nextPage = infoPage = "home";
          nextPanels ??= [];
          break;
        case "show_hisaab":
          applyHisaab(action.hisaab);
          nextPage = infoPage = "hisaab";
          nextPanels ??= [];
          break;
        case "show_household":
        case "household_added":
          nextPage = "household";
          if (action.type === "show_household") infoPage = "household";
          nextHousehold = action.household.id;
          nextPanels ??= [];
          setHouseholdAdded(action.type === "household_added" ? nextHousehold : null);
          if (action.type === "household_added") void cacheChecklist();
          break;
        case "cancelled":
          nextPage = "home";
          nextPanels = [];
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

  function submit(transcript: string, selectedHousehold?: number, startHousehold = false, isSample = false) {
    if (actionLocked.current) return;
    const screen = activePage.current === "anm" ? "home" : activePage.current;
    const draft = pendingDraft(panels);
    const target = draft?.fields.beneficiary_id;
    const saving = target != null && /^(haan|han|yes|हाँ|हां|sahi hai|save kar|darj kar|nayi visit darj karein)/i.test(transcript.trim());
    void run(async () => {
      const epoch = stopVoice();
      const previous = saving ? await api.household(target) : null;
      let response: ConversationReply;
      try {
        response = await api.converse(startHousehold ? null : sessionId.current, transcript, screen, selectedHousehold);
      } catch (error) {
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
            setVoiceMessage("Visit darj ho chuki hai.");
            refreshHome();
          } else setFailure({ text: "Nayi visit nahi mili. Darj karne ki koshish dobara karein.", retry: () => submit(transcript) });
        };
        setFailure({ text: "Visit ka status check karein", retry: () => void run(check, "Visit ka status check karein") });
        return;
      }
      if (epoch !== voiceEpoch.current) return;
      const openedDraft = response.actions.find((action) => action.type === "show_draft");
      const beneficiary = openedDraft?.draft.fields.beneficiary_id;
      if (selectedHousehold !== undefined && beneficiary != null && beneficiary !== selectedHousehold) {
        throw new Error("Unexpected household in draft");
      }
      sessionId.current = response.session_id;
      if (epoch !== voiceEpoch.current) return;
      setBrain(response.brain);
      setSheet(null);
      setExpectReply(response.expect_reply);
      setPrompt(nextPrompt(response));
      const readToday = applyReply(response);
      void say(response.reply, response.expect_reply || (selectedHousehold !== undefined && beneficiary === selectedHousehold), epoch, readToday);
    }, isSample ? "Sample abhi nahi chal paaya. Dobara chalayein." : undefined);
  }

  function tapMic() {
    if (listening.current) {
      listening.current.stopped = true;
      setPhase("transcribing");
      setPartial("");
      stopListening();
      return;
    }
    if (!online) {
      openSheet("offline");
      return;
    }
    if (!actionLocked.current) void capture(false);
  }

  function saveOffline(visit: QueuedVisit) {
    void run(async () => {
      await visitQueue.add(visit);
      setQueueCount((count) => count + 1);
      setSheet(null);
      const household = households.find((item) => item.id === visit.household_id);
      if (household && rules) {
        const alerts = offlineAlerts(rules.danger_rules, household, visit.visit_type, visit.symptoms, new Date(visit.recorded_at));
        if (alerts.length) {
          navigator.vibrate?.([160, 80, 160]);
          void say({
            text: alerts.map((alert) => alert.text).join(" "),
            speech: alerts.map((alert) => alert.speech).join(" "),
          }, false, stopVoice(), false);
        }
      }
      if (navigator.onLine) void syncQueue();
    }, "Visit phone mein save nahi hui. Phir koshish karein.");
  }

  const failureNotice = failure && <Notice onRetry={failure.retry}>{failure.text}</Notice>;
  const openType = () => openSheet("typing");
  const quickReply = expectReply && online && !panels.some((panel) => panel.type === "show_draft" || panel.type === "disambiguate" || panel.type === "duplicate");
  const quickActions = quickReply && <div className="card stack quick-reply">
    {prompt && <p>{prompt}</p>}
    <div className="answer-actions">
      <button className="button button--gold" disabled={busy} onClick={() => submit("haan")}><Icon name="check" /> Haan</button>
      <button className="button button--outline" disabled={busy} onClick={() => submit("nahi")}>Nahi</button>
    </div>
  </div>;
  const openingMic = phase === "opening";
  const viewingInfo = page === "home" || page === "hisaab" || page === "household";
  const suspendedDraft = viewingInfo ? pendingDraft(panels) : undefined;
  const voice = page === "anm" ? null : online ? <VoiceDock phase={openingMic ? "idle" : phase} waiting={!openingMic && busy}
    partial={partial} spoken={spokenCaption} prompt={prompt} message={openingMic ? "Mic khul raha hai…" : voiceMessage}
    offline={false} failure={!openingMic && !sheet ? failure : null}
    onMic={tapMic} onSamples={() => openSheet("samples")} onType={openType} /> : <aside className="voice-dock offline-dock">
    <button className="button button--gold" onClick={() => openSheet("offline")}><Icon name="paper" /> Bina internet visit darj karein</button>
    {queueCount > 0 && <p role="status">Phone mein save · bhejna baaki ({queueCount})</p>}
  </aside>;
  return <div className={`app${page === "anm" ? " app--anm" : " app--has-dock"}${page === "home" ? " app--today" : ""}`}>
    <Header anm={page === "anm"} onTour={openTour} tourAvailable={tourAvailable} onHome={(event) => {
      if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
        event.preventDefault();
        goHome();
      }
    }} />
    {suspendedDraft && <button className="draft-resume" onClick={() => {
      setScreen("draft");
      window.scrollTo(0, 0);
    }}>
      <span>Visit jaari hai: <strong>{suspendedDraft.fields.beneficiary_name || "Naam baaki"}</strong></span>
      <span className="draft-resume-action">· Wapas jaayein <Icon name="arrow" size={17} /></span>
    </button>}
    {!online && page !== "anm" && <p className="offline-status" role="status"><Icon name="offline" size={19} /> Internet band hai</p>}
    {(page === "draft" || page === "result") && <ConversationCards panels={panels} expectReply={expectReply}
      reviewing={phase === "speaking"} prompt={prompt} busy={busy || !online}
      onTurn={submit} onType={openType} onDone={goHome} />}
    {page === "anm" && <Anm households={households} />}
    {page === "household" && householdId !== null && <HouseholdScreen key={householdId} id={householdId}
      added={householdAdded === householdId}
      offline={!online} busy={busy} onStart={(household) =>
        submit(`${household.name} (${household.summary_text})`, household.id, true)} />}
    {page === "hisaab" && <Hisaab
      data={hisaab} failed={hisaabFailed} onRetry={() => void loadHisaab()} onSpeak={() => submit("Mera hisaab")}
      busy={busy || !online}
    />}
    {page === "home" && <Home today={today} updatedAt={todayUpdatedAt} earned={earned} highlighted={highlighted} offline={!online} actions={quickActions} voice={voice}
      failed={homeFailed} onRetry={() => void loadToday()} onSpeak={() => submit("Aaj kahan jaana hai?")}
      onHisaab={() => submit("Mera hisaab")} busy={busy} confirmedHousehold={confirmedHousehold} />}
    {page !== "home" && quickActions}
    {page !== "anm" && online && queueCount > 0 && <Notice onRetry={syncFailed ? () => void syncQueue() : undefined}>
      <Icon name="offline" /> Phone mein save hai · {queueCount} {queueCount === 1 ? "visit" : "visits"}
      {queueConflict && <><br />Ek visit pehle se judi hai. Uski offline copy phone mein hai.</>}
    </Notice>}
    {page !== "home" && voice}
    {sheet && <Sheet title={sheetTitles[sheet]} subtitle={sheet === "offline" ? checklistName : undefined} short={sheet !== "offline"} onClose={closeSheet} locked={busy}>
      {sheet !== "samples" && failureNotice}
      {sheet === "samples" && <div className="stack samples">
        {sampleGroups.map(({ title, entries }) => <section key={title} className="stack">
          <h3>{title}</h3>
          {entries.map(([index, label]) => {
            const sample = SAMPLE_UTTERANCES[index];
            return <div key={sample.transcript} className="stack">
          {failure && sampleTurn === sample.transcript && <div role="status" tabIndex={-1} ref={(el) => el?.focus({ preventScroll: true })}>{failure.text}</div>}
          <button className="sample-choice" disabled={busy || !online}
          onClick={() => { setSampleTurn(sample.transcript); submit(sample.transcript, undefined, false, true); }}>
          <Icon name="speaker" size={27} /><span><strong>{label}</strong><span>{sample.transcript}</span></span><Icon name="arrow" size={22} />
          </button></div>;
          })}
        </section>)}
        <details className="samples-providers"><summary>Demo details</summary><small>Samajh: {brain ? brainNames[brain] : "…"} · Awaaz: {voiceModes[mode]}</small></details>
      </div>}
      {sheet === "typing" && <TranscriptForm correction={page === "draft"} onSubmit={submit} disabled={busy || !online} />}
      {sheet === "offline" && <OfflineChecklist households={households} cachedAt={householdsCachedAt} rules={rules} onSave={saveOffline} busy={busy} onHouseholdChange={setChecklistName}
        onRetry={() => void cacheChecklist()} />}
    </Sheet>}
    {tourOpen && <GuidedTour onStart={goHome} onClose={closeTour} todayReady={Boolean(today)} />}
  </div>;
}

createRoot(document.getElementById("root")!).render(<App />);
