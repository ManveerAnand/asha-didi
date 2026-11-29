import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, ApiError, type ConfirmResult, type Draft, type HisaabData, type Household, type QueuedVisit, type RuleData, type Today } from "./api";
import { offlineAlerts, readCache, visitQueue, writeCache } from "./offline";
import { SAMPLE_UTTERANCES } from "./samples";
import { Anm, Header, Hisaab, Home, VoiceDock } from "./screens";
import { Icon, Notice, visitTypeInfo } from "./ui";
import { OfflineChecklist, Readback, Result, Sheet, TranscriptForm, Waveform } from "./visit";
import { cancelSpeech, listenOnce, speak, stopListening, voiceStatus, type VoiceMode } from "./voice";
import "./styles.css";

type SheetContent =
  | { kind: "samples" | "typing" | "offline" }
  | { kind: "draft" | "duplicate"; draft: Draft }
  | { kind: "result"; result: ConfirmResult };

function routeFromHash() {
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

function App() {
  const [route, setRoute] = useState(routeFromHash);
  const [online, setOnline] = useState(navigator.onLine);
  const [today, setToday] = useState<Today | null>(null);
  const [hisaab, setHisaab] = useState<HisaabData | null>(null);
  const [earned, setEarned] = useState<number | null>(null);
  const [earnedDelta, setEarnedDelta] = useState(0);
  const [households, setHouseholds] = useState(() => readCache<Household[]>("households") ?? []);
  const [rules, setRules] = useState(() => readCache<RuleData>("rules"));
  const [homeFailed, setHomeFailed] = useState(false);
  const [hisaabFailed, setHisaabFailed] = useState(false);
  const [queueCount, setQueueCount] = useState(0);
  const [syncFailed, setSyncFailed] = useState(false);
  const [queueConflict, setQueueConflict] = useState(false);
  const [mode, setMode] = useState<VoiceMode>("none");
  const [highlighted, setHighlighted] = useState(false);
  const [sheet, setSheet] = useState<SheetContent | null>(null);
  const [correctionOpen, setCorrectionOpen] = useState(false);
  const [listening, setListening] = useState(false);
  const [partial, setPartial] = useState("");
  const [voiceMessage, setVoiceMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<{ text: string; retry?: () => void } | null>(null);
  const activeListen = useRef<AbortController>();
  const voiceEpoch = useRef(0);
  const actionLocked = useRef(false);
  const syncRunning = useRef(false);
  const speechForOpening = useRef(false);

  function clearVoice() {
    voiceEpoch.current += 1;
    activeListen.current?.abort();
    activeListen.current = undefined;
    cancelSpeech();
    setListening(false);
    setHighlighted(false);
    setPartial("");
    setVoiceMessage("");
    return voiceEpoch.current;
  }

  function closeSheet() {
    if (actionLocked.current) return;
    clearVoice();
    setFailure(null);
    setCorrectionOpen(false);
    setSheet(null);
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
    const data = await api.today();
    setToday(data);
    return data;
  }

  async function loadHisaab() {
    try {
      const data = await api.hisaab();
      setHisaabFailed(false);
      setHisaab(data);
      setEarned(data.earned);
      if (routeFromHash() === "hisaab" && speechForOpening.current) {
        speechForOpening.current = false;
        clearVoice();
        void speak(data.speech);
      }
    } catch {
      setHisaabFailed(true);
    }
  }

  async function refreshHome() {
    const settled = await Promise.allSettled([loadToday(), loadHisaab()]);
    setHomeFailed(settled[0].status === "rejected");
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
      if (sent) void refreshHome();
    }
  }

  useEffect(() => {
    const loadVoiceMode = () => void voiceStatus().then(({ stt }) => setMode(stt)).catch(() => {});
    const reconnect = () => {
      setOnline(true);
      void refreshHome();
      void cacheChecklist();
      void syncQueue();
      loadVoiceMode();
    };
    const disconnect = () => { setOnline(false); clearVoice(); };
    const navigate = () => {
      clearVoice();
      setFailure(null);
      setSheet(null);
      setCorrectionOpen(false);
      setRoute(routeFromHash());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", navigate);
    window.addEventListener("online", reconnect);
    window.addEventListener("offline", disconnect);
    if (navigator.onLine) reconnect();
    else void syncQueue();
    return () => {
      window.removeEventListener("hashchange", navigate);
      window.removeEventListener("online", reconnect);
      window.removeEventListener("offline", disconnect);
      activeListen.current?.abort();
      cancelSpeech();
    };
  }, []);

  useEffect(() => {
    speechForOpening.current = route === "hisaab";
    if (route !== "hisaab") return;
    void loadHisaab();
  }, [route]);

  useEffect(() => {
    if (!earnedDelta || sheet) return;
    const timer = window.setTimeout(() => setEarnedDelta(0), 4500);
    return () => window.clearTimeout(timer);
  }, [earnedDelta, sheet]);

  async function sayToday(data: Today, epoch = clearVoice()) {
    setHighlighted(true);
    if (routeFromHash() === "home") document.getElementById("today-title")?.scrollIntoView({ block: "nearest" });
    await speak(data.speech);
    if (epoch === voiceEpoch.current) setHighlighted(false);
  }

  async function capture(onText: (transcript: string) => void) {
    const epoch = clearVoice();
    const controller = new AbortController();
    activeListen.current = controller;
    setListening(true);
    try {
      const transcript = await listenOnce({
        signal: controller.signal,
        onPartial: (text) => { if (!controller.signal.aborted) setPartial(text); },
      });
      if (epoch === voiceEpoch.current && transcript.trim()) onText(transcript.trim());
    } catch (error) {
      if (!controller.signal.aborted) {
        const code = error instanceof Error ? error.message : "";
        setVoiceMessage(voiceMessages[code] ?? voiceMessages["no-speech"]);
        setCorrectionOpen(true);
      }
    } finally {
      if (activeListen.current === controller) {
        activeListen.current = undefined;
        setListening(false);
        setPartial("");
      }
    }
  }

  function showDraft(draft: Draft) {
    if (routeFromHash() !== "home") return;
    setSheet({ kind: "draft", draft });
    setCorrectionOpen(false);
    const epoch = clearVoice();
    void (async () => {
      await speak(draft.readback.speech);
      if (epoch !== voiceEpoch.current) return;
      if (draft.question) await speak(draft.question.speech);
      if (epoch === voiceEpoch.current && navigator.onLine) {
        await capture((answer) => handleAnswer(draft, answer));
      }
    })();
  }

  function handleTranscript(text: string) {
    clearVoice();
    void run(async () => {
      const { intent } = await api.intent(text);
      if (routeFromHash() !== "home") return;
      if (intent === "today_list") {
        const data = today ?? await loadToday();
        setSheet(null);
        void sayToday(data);
      } else if (intent === "hisaab") {
        window.location.hash = "/hisaab";
      } else {
        showDraft(await api.draft(text));
      }
    });
  }

  async function commitDraft(draft: Draft, force = false) {
    try {
      const result = await api.confirm(draft.draft_id, force);
      setEarned(result.earned_total);
      setEarnedDelta(result.claim_lines
        .filter((line) => line.status === "awaiting_anm" || line.status === "approved")
        .reduce((total, line) => total + line.amount, 0));
      if (routeFromHash() !== "home") return;
      setSheet({ kind: "result", result });
      if (result.alerts.length) navigator.vibrate?.([160, 80, 160]);
      const alertSpeech = result.alerts.map((alert) => alert.speech).join(" ");
      let receiptSpeech = result.speech;
      for (const alert of result.alerts) receiptSpeech = receiptSpeech.replace(alert.speech, "").trim();
      const epoch = clearVoice();
      void (async () => {
        if (alertSpeech) await speak(alertSpeech);
        if (epoch === voiceEpoch.current && receiptSpeech) await speak(receiptSpeech);
      })();
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 409) throw error;
      if (routeFromHash() !== "home") return;
      if (error.message === "duplicate") {
        setSheet({ kind: "duplicate", draft });
        void speak(`आज ${draft.fields.beneficiary_name ?? "इस घर"} की विज़िट पहले से है। फिर भी जोड़ना है?`);
      } else {
        setFailure({ text: "Visit jodne se pehle naam aur visit ki jankari poori karein." });
      }
    }
  }

  function confirm(draft: Draft, force = false) {
    clearVoice();
    void run(() => commitDraft(draft, force));
  }

  function correct(draft: Draft, text: string) {
    clearVoice();
    void run(async () => showDraft(await api.correct(draft.draft_id, text)));
  }

  function handleAnswer(draft: Draft, text: string) {
    clearVoice();
    void run(async () => {
      const { intent } = await api.intent(text);
      if (intent === "yes") {
        if (draft.missing.length || draft.candidates.length) {
          setCorrectionOpen(true);
          if (draft.question) void speak(draft.question.speech);
        } else {
          await commitDraft(draft);
        }
      } else {
        showDraft(await api.correct(draft.draft_id, text));
      }
    });
  }

  function tapHomeMic() {
    if (listening) {
      stopListening();
      return;
    }
    if (!online) {
      clearVoice();
      setFailure(null);
      setSheet({ kind: "offline" });
      return;
    }
    void capture(handleTranscript);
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
          void speak(alerts.map((alert) => alert.speech).join(" "));
        }
      }
      if (navigator.onLine) void syncQueue();
    }, "Visit phone mein save nahi hui. Phir koshish karein.");
  }

  const sheetTitles = {
    samples: "Sample bolo", typing: "Visit likhein", offline: "Offline visit",
    draft: "Visit sahi hai?", duplicate: "Pehle se visit hai", result: "Visit ho gayi",
  };
  const failureNotice = failure && <Notice onRetry={failure.retry}>{failure.text}</Notice>;

  return <div className={`app${route === "anm" ? " app--anm" : ""}`}>
    <Header anm={route === "anm"} />
    {route !== "anm" && queueCount > 0 && <Notice onRetry={syncFailed && online ? () => void syncQueue() : undefined}>
      <Icon name="offline" /> Phone mein save hai · {queueCount} {queueCount === 1 ? "visit" : "visits"}
      {queueConflict && <><br />Ek visit pehle se judi hai. Uski offline copy phone mein hai.</>}
    </Notice>}
    {route === "anm" ? <Anm /> : route === "hisaab" ? <Hisaab
      data={hisaab} failed={hisaabFailed} onRetry={() => void loadHisaab()} onSpeak={() => {
        clearVoice();
        if (hisaab) void speak(hisaab.speech);
      }}
    /> : <>
      {!sheet && failureNotice}
      <Home today={today} earned={earned} earnedDelta={earnedDelta} highlighted={highlighted} offline={!online}
        failed={homeFailed || hisaabFailed} onRetry={() => void refreshHome()} onSpeak={() => { if (today) void sayToday(today); }} />
      <VoiceDock listening={!sheet && listening} waiting={busy} partial={partial} message={!sheet ? voiceMessage : ""}
        offline={!online} mode={voiceModes[mode]} onMic={tapHomeMic}
        onSamples={() => { clearVoice(); setFailure(null); setSheet({ kind: "samples" }); }}
        onType={() => { clearVoice(); setFailure(null); setSheet({ kind: "typing" }); }} />
    </>}

    {sheet && <Sheet title={sheetTitles[sheet.kind]} short={sheet.kind === "samples" || sheet.kind === "typing"}
      onClose={closeSheet} locked={busy}>
      {failureNotice}
      {sheet.kind === "samples" && <div className="stack samples">
        {SAMPLE_UTTERANCES.map((sample) => <button key={sample.transcript} className="sample-choice" disabled={busy} onClick={() => handleTranscript(sample.transcript)}>
          <Icon name="speaker" size={27} /><span><strong>{sample.label}</strong><span>{sample.transcript}</span></span><Icon name="arrow" size={22} />
        </button>)}
      </div>}
      {sheet.kind === "typing" && <TranscriptForm onSubmit={handleTranscript} disabled={busy} />}
      {sheet.kind === "offline" && <OfflineChecklist households={households} rules={rules} onSave={saveOffline} busy={busy}
        onRetry={() => void cacheChecklist()} />}
      {sheet.kind === "draft" && <div className="stack">
        <Readback draft={sheet.draft} onSpeak={() => {
          clearVoice();
          void speak(sheet.draft.readback.speech);
        }} />
        {sheet.draft.question && <div className="question">
          <p>{sheet.draft.question.text}</p>
          {sheet.draft.candidates.map((candidate) => <button className="button button--outline" key={candidate.id}
            onClick={() => correct(sheet.draft, candidate.name)} disabled={busy}><Icon name="home" />{candidate.name}</button>)}
          {sheet.draft.missing[0] === "beneficiary" && !sheet.draft.candidates.length && households.length > 0 &&
            <select aria-label="Ghar ka naam" value="" disabled={busy} onChange={(event) => {
              if (event.target.value) correct(sheet.draft, event.target.value);
            }}>
              <option value="">Naam chunein</option>
              {households.map((household) => <option key={household.id} value={household.name}>{household.name}</option>)}
            </select>}
          {sheet.draft.missing[0] === "visit_type" && <div className="pick-grid">
            {([["ANC", "ANC visit"], ["HBNC", "HBNC visit"], ["IMMUNISATION", "teekakaran"],
              ["FP_REFERRAL", "family planning"], ["OTHER", "aam mulaqat"]] as const).map(([type, utterance]) => (
              <button className="pick" key={type} disabled={busy} onClick={() => correct(sheet.draft, utterance)}>
                <Icon name={visitTypeInfo[type].icon} />{visitTypeInfo[type].label}
              </button>
            ))}
          </div>}
        </div>}
        <div className="answer-actions">
          <button className="button button--gold" disabled={busy || !!sheet.draft.missing.length || !!sheet.draft.candidates.length}
            onClick={() => confirm(sheet.draft)}><Icon name="check" /> Haan</button>
          <button className="button button--outline" disabled={busy} onClick={() => {
            clearVoice();
            setCorrectionOpen(true);
          }}><Icon name="edit" /> Badlo</button>
        </div>
        {voiceMessage && <Notice>{voiceMessage}</Notice>}
        {listening && <p className="live-transcript" lang="hi" aria-live="polite">{partial || "Sun rahe hain…"}</p>}
        <button className="button button--outline answer-mic" aria-pressed={listening} disabled={busy || !online} onClick={() => {
          if (listening) stopListening();
          else void capture((text) => handleAnswer(sheet.draft, text));
        }}>
          {listening ? <><Waveform /> Sun liya</> : <><Icon name="mic" /> Bolkar jawab dein</>}
        </button>
        {correctionOpen && <TranscriptForm correction onSubmit={(text) => handleAnswer(sheet.draft, text)} disabled={busy} />}
      </div>}
      {sheet.kind === "duplicate" && <div className="stack">
        <Notice><Icon name="calendar" /> Aaj {sheet.draft.fields.beneficiary_name ?? "is ghar"} ki visit pehle se hai. Phir bhi jodna hai?</Notice>
        <button className="button button--gold" onClick={() => confirm(sheet.draft, true)} disabled={busy}><Icon name="check" /> Haan, jod dein</button>
        <button className="button button--outline" onClick={closeSheet} disabled={busy}>Nahi</button>
      </div>}
      {sheet.kind === "result" && <Result result={sheet.result} onDone={closeSheet} />}
    </Sheet>}
  </div>;
}

createRoot(document.getElementById("root")!).render(<App />);
