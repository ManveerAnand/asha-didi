import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  api, ApiError, type Brain, type ConversationReply, type ConversationScreen, type ConversationTurn,
  type HisaabData, type Household, type QueuedVisit, type RuleData, type Today,
} from "./api";
import { ConversationCards, ConversationStrip, type ConversationPanel } from "./conversation";
import { Anm } from "./anm";
import { offlineAlerts, readCache, visitQueue, writeCache } from "./offline";
import { SAMPLE_UTTERANCES } from "./samples";
import { Header, Hisaab, Home, VoiceDock } from "./screens";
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
  return "home";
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
const sheetTitles = { samples: "Sample bolo", typing: "Apni baat likhein", offline: "Offline visit" };

function App() {
  const [page, setPage] = useState(routeFromHash);
  const [online, setOnline] = useState(navigator.onLine);
  const [today, setToday] = useState<Today | null>(null);
  const [hisaab, setHisaab] = useState<HisaabData | null>(null);
  const [earned, setEarned] = useState<number | null>(null);
  const [earnedDelta, setEarnedDelta] = useState(0);
  const [confirmedHousehold, setConfirmedHousehold] = useState<number | null>(null);
  const [households, setHouseholds] = useState(() => readCache<Household[]>("households") ?? []);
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
  const [panels, setPanels] = useState<ConversationPanel[]>([]);
  const [turns, setTurns] = useState<ConversationTurn[]>([]);
  const [expectReply, setExpectReply] = useState(false);
  const [phase, setPhase] = useState<VoicePhase>("idle");
  const [partial, setPartial] = useState("");
  const [voiceMessage, setVoiceMessage] = useState("");
  const [handsFree, setHandsFree] = useState(true);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<{ text: string; retry: () => void } | null>(null);
  const listening = useRef<{ controller: AbortController; auto: boolean; stopped: boolean }>();
  const handsFreeRef = useRef(true);
  const voiceEpoch = useRef(0);
  const sessionId = useRef<string | null>(null);
  const activePage = useRef(page);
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
    setVoiceMessage("");
    return voiceEpoch.current;
  }

  function openSheet(next: InputSheet) {
    stopVoice();
    setFailure(null);
    setSheet(next);
  }

  function closeSheet() {
    if (actionLocked.current) return;
    setFailure(null);
    setSheet(null);
  }

  function setScreen(next: Page) {
    const hash = next === "hisaab" || next === "anm" ? `#/${next}` : "#/";
    if (window.location.hash !== hash) window.history.pushState(null, "", hash);
    activePage.current = next;
    setPage(next);
  }

  function goHome() {
    stopVoice();
    setFailure(null);
    setPanels([]);
    setExpectReply(false);
    setScreen("home");
    window.scrollTo(0, 0);
  }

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
      api.households().then((data) => { setHouseholds(data); writeCache("households", data); }),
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
      setFailure(null);
      setSheet(null);
      setPanels([]);
      setExpectReply(false);
      const next = routeFromHash();
      activePage.current = next;
      setPage(next);
      if (next === "hisaab") void loadHisaab();
      window.scrollTo(0, 0);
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
    if (!earnedDelta || page !== "home") return;
    const timer = window.setTimeout(() => setEarnedDelta(0), 4500);
    return () => window.clearTimeout(timer);
  }, [earnedDelta, page]);

  useEffect(() => {
    if (page !== "home" || !today?.items.some((item) => item.household_id === confirmedHousehold && item.done_today)) return;
    const timer = window.setTimeout(() => setConfirmedHousehold(null), 650);
    return () => window.clearTimeout(timer);
  }, [confirmedHousehold, page, today]);

  function toggleHandsFree() {
    const next = !handsFreeRef.current;
    handsFreeRef.current = next;
    setHandsFree(next);
    if (!next && listening.current?.auto) stopVoice();
  }

  async function capture(auto: boolean) {
    const epoch = stopVoice();
    const controller = new AbortController();
    const activeListen = { controller, auto, stopped: false };
    listening.current = activeListen;
    setPhase("listening");
    const attempts = auto ? 2 : 1;
    try {
      for (let attempt = 0; attempt < attempts; attempt++) {
        try {
          const transcript = await listenOnce({
            signal: controller.signal,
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

  async function say(speech: string, expectReply: boolean, epoch: number, readToday: boolean) {
    setPhase("speaking");
    setHighlighted(readToday);
    await speak(speech);
    if (epoch !== voiceEpoch.current) return;
    setPhase("idle");
    setHighlighted(false);
    if (expectReply && handsFreeRef.current && navigator.onLine) void capture(true);
  }

  function applyReply(response: ConversationReply) {
    const currentPage = activePage.current;
    let nextPage = currentPage;
    let nextPanels: ConversationPanel[] | null = null;
    for (const action of response.actions) {
      switch (action.type) {
        case "show_draft":
        case "disambiguate":
          nextPage = "draft";
          (nextPanels ??= []).push(action);
          break;
        case "confirmed":
          nextPage = "result";
          (nextPanels ??= []).push(action);
          setEarned(action.result.earned_total);
          setConfirmedHousehold(action.result.visit.household_id);
          setEarnedDelta(action.result.claim_lines
            .filter((line) => line.status === "awaiting_anm" || line.status === "approved")
            .reduce((total, line) => total + line.amount, 0));
          if (action.result.alerts.length) navigator.vibrate?.([160, 80, 160]);
          void loadToday();
          break;
        case "show_today":
          setToday(action.today);
          setHomeFailed(false);
          nextPage = "home";
          nextPanels ??= [];
          break;
        case "show_hisaab":
          applyHisaab(action.hisaab);
          nextPage = "hisaab";
          nextPanels ??= [];
          break;
        case "show_household":
        case "household_added":
          nextPage = "household";
          (nextPanels ??= []).push(action);
          if (action.type === "household_added") void cacheChecklist();
          break;
        case "cancelled":
          nextPage = "home";
          nextPanels = [];
          break;
      }
    }
    if (nextPanels) setPanels(nextPanels);
    if (nextPage !== currentPage) {
      setScreen(nextPage);
      window.scrollTo(0, 0);
    }
    return nextPage === "home" && response.actions.some((action) => action.type === "show_today");
  }

  function submit(transcript: string) {
    if (actionLocked.current) return;
    const screen = activePage.current === "anm" ? "home" : activePage.current;
    void run(async () => {
      const epoch = stopVoice();
      const response = await api.converse(sessionId.current, transcript, screen);
      sessionId.current = response.session_id;
      if (epoch !== voiceEpoch.current) return;
      setBrain(response.brain);
      setSheet(null);
      setExpectReply(response.expect_reply);
      setTurns((previous) => [...previous.slice(-2), {
        id: (previous.at(-1)?.id ?? 0) + 1, transcript, reply: response.reply.text,
      }]);
      const readToday = applyReply(response);
      void say(response.reply.speech, response.expect_reply, epoch, readToday);
    });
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
          void say(alerts.map((alert) => alert.speech).join(" "), false, stopVoice(), false);
        }
      }
      if (navigator.onLine) void syncQueue();
    }, "Visit phone mein save nahi hui. Phir koshish karein.");
  }

  const failureNotice = failure && <Notice onRetry={failure.retry}>{failure.text}</Notice>;
  const openType = () => openSheet("typing");
  const quickReply = expectReply && online && !panels.some((panel) => panel.type === "show_draft" || panel.type === "disambiguate");
  return <div className={`app app--has-dock${page === "anm" ? " app--anm" : ""}`}>
    <Header anm={page === "anm"} onHome={(event) => {
      if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
        event.preventDefault();
        goHome();
      }
    }} />
    {page !== "anm" && queueCount > 0 && <Notice onRetry={syncFailed && online ? () => void syncQueue() : undefined}>
      <Icon name="offline" /> Phone mein save hai · {queueCount} {queueCount === 1 ? "visit" : "visits"}
      {queueConflict && <><br />Ek visit pehle se judi hai. Uski offline copy phone mein hai.</>}
    </Notice>}
    {!sheet && failureNotice}
    <ConversationStrip turns={turns} />
    {quickReply && <div className="answer-actions quick-reply">
      <button className="button button--gold" disabled={busy} onClick={() => submit("haan")}><Icon name="check" /> Haan</button>
      <button className="button button--outline" disabled={busy} onClick={() => submit("nahi")}>Nahi</button>
    </div>}
    <ConversationCards panels={panels} reply={turns.at(-1)?.reply} expectReply={expectReply} busy={busy || !online}
      onTurn={submit} onType={openType} onDone={goHome} />
    {page === "anm" && <Anm households={households} />}
    {page === "hisaab" && <Hisaab
      data={hisaab} failed={hisaabFailed} onRetry={() => void loadHisaab()} onSpeak={() => submit("Mera hisaab")}
      onHome={goHome} busy={busy || !online}
    />}
    {page === "home" && <Home today={today} earned={earned} earnedDelta={earnedDelta} highlighted={highlighted} offline={!online}
      failed={homeFailed || hisaabFailed} onRetry={refreshHome} onSpeak={() => submit("Aaj kahan jaana hai?")}
      onHisaab={() => submit("Mera hisaab")} busy={busy} confirmedHousehold={confirmedHousehold} />}
    {page !== "anm" && <VoiceDock phase={phase} waiting={busy} partial={partial} message={voiceMessage} offline={!online}
      mode={voiceModes[mode]} brain={brain && brainNames[brain]} handsFree={handsFree} onHandsFree={toggleHandsFree}
      onMic={tapMic} onSamples={() => openSheet("samples")} onType={openType} />}
    {sheet && <Sheet title={sheetTitles[sheet]} short={sheet !== "offline"} onClose={closeSheet} locked={busy}>
      {failureNotice}
      {sheet === "samples" && <div className="stack samples">
        {SAMPLE_UTTERANCES.map((sample) => <button key={sample.transcript} className="sample-choice" disabled={busy || !online}
          onClick={() => submit(sample.transcript)}>
          <Icon name="speaker" size={27} /><span><strong>{sample.label}</strong><span>{sample.transcript}</span></span><Icon name="arrow" size={22} />
        </button>)}
      </div>}
      {sheet === "typing" && <TranscriptForm correction={page === "draft"} onSubmit={submit} disabled={busy || !online} />}
      {sheet === "offline" && <OfflineChecklist households={households} rules={rules} onSave={saveOffline} busy={busy}
        onRetry={() => void cacheChecklist()} />}
    </Sheet>}
  </div>;
}

createRoot(document.getElementById("root")!).render(<App />);
