// The ASHA's quiet inbox: a bell in the header, a sheet of tagged lines, and an answer screen for the supervisor's questions.
// New notices raise one slim banner only when nothing else is going on; the phone's Do Not Disturb and a busy screen keep them to the bell count.
import { registerPlugin, type PluginListenerHandle } from "@capacitor/core";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, workspaceId, type Line, type NoticeFeed, type NoticeItem } from "./api";
import { apiUrl, isNativeApp } from "./api-base";
import { displayName, formatDateTime, formatTime, t, visitTypeLabel } from "./i18n";
import { useLiveChanges } from "./live-sync";
import { readCache, writeCache } from "./offline";
import { Icon, money, Notice } from "./ui";
import { Sheet } from "./visit";
import { listenOnce, stopListening } from "./voice/duplex";
import "./notices.css";

type Permission = "granted" | "denied" | "prompt";
interface NoticePlugin {
  state(): Promise<{ dnd: boolean; permission: Permission }>;
  requestPermission(): Promise<{ permission: Permission }>;
  /** Tells the native side what to check while the app is in the background; see NoticePlugin.kt. */
  watch(options: { url: string; workspace: string; known: number; labels: Record<string, string> }): Promise<void>;
  addListener(event: "open", listener: (data: { id: number }) => void): Promise<PluginListenerHandle>;
}
const nativePlugin = isNativeApp() ? registerPlugin<NoticePlugin>("Notice") : null;
// QA seam: a page can stand in for the Android plugin (to test Do Not Disturb) by setting window.__noticeStub before load.
const plugin = (): NoticePlugin | null => (window as unknown as { __noticeStub?: NoticePlugin }).__noticeStub ?? nativePlugin;

const BANNER_MS = 6_000;
const GROUP_GAP_MS = 120_000; // approvals this close together read as one line
const CATCH_UP_MS = 4_000; // after coming back to the app, what arrived meanwhile is only counted

type Target = NoticeItem & { label: string };
type View = { view: "list" } | { view: "answer"; target: Target };
type Banner = { text: string; open: () => void };

const when = (iso: string) => {
  const date = new Date(iso);
  return date.toDateString() === new Date().toDateString() ? formatTime(date) : formatDateTime(iso);
};
const visitName = (item: NoticeItem) => displayName(item) || item.name;
const targetOf = (item: NoticeItem): Target => ({ ...item, label: visitTypeLabel(item.visit_type) });
const sum = (items: NoticeItem[]) => items.reduce((total, item) => total + item.amount, 0);

/** Newest first; a run of approvals within two minutes of each other is one row. */
function rowsOf(items: NoticeItem[]): NoticeItem[][] {
  const rows: NoticeItem[][] = [];
  for (const item of items) {
    const last = rows[rows.length - 1];
    const gap = last ? Math.abs(new Date(last[last.length - 1].created_at).getTime() - new Date(item.created_at).getTime()) : Infinity;
    if (last && item.kind === "approved" && last[0].kind === "approved" && gap <= GROUP_GAP_MS) last.push(item);
    else rows.push([item]);
  }
  return rows;
}

/** One-tap answers, only where the question reads like a yes or no. */
const yesNo = /\?\s*$|^\s*(kya|क्या|is|are|did|do|does|was|were|have|has|can)\b/i;

/** The bell goes into the header's own button row, so screens.tsx stays as it is. */
function useHeaderSlot(wanted: boolean) {
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  useEffect(() => { // every render: the desktop and phone headers are different elements
    const host = wanted ? document.querySelector<HTMLElement>(".app-header .header-actions") : null;
    if (!host) { if (slot) setSlot(null); return; }
    if (slot && host.contains(slot)) return;
    const element = document.createElement("span");
    element.className = "notice-slot";
    host.prepend(element);
    setSlot(element);
  });
  useEffect(() => () => slot?.remove(), [slot]);
  return slot;
}

export function Notices({ online, quiet, hidden, lines, onChanged }: {
  online: boolean;
  /** The hisaab's lines: where an answer already sent shows, since the notice itself never carries it. */
  lines: Line[] | undefined;
  /** She is mid-visit: listening, speaking, orb mode, a draft open, the tour, an example playing. */
  quiet: boolean;
  /** The supervisor screen has no inbox. */
  hidden: boolean;
  /** Claims or notices changed on the server: the hisaab reloads. */
  onChanged: () => void;
}) {
  const [feed, setFeed] = useState<NoticeFeed>(() => readCache<NoticeFeed>("notices") ?? { unread: 0, items: [] });
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<View | null>(null);
  const [banner, setBanner] = useState<Banner | null>(null);
  const [readHere, setReadHere] = useState<Set<number>>(new Set());
  const [newIds, setNewIds] = useState<Set<number>>(new Set());
  const [answered, setAnswered] = useState<Record<number, string>>({});
  const [permission, setPermission] = useState<Permission>("granted");
  const seen = useRef(new Set(feed.items.map((item) => item.id))); // what this screen already knew: never a banner
  const loaded = useRef(false);
  const catchUpUntil = useRef(0);
  const unsentReads = useRef(new Set<number>());
  const wanted = useRef<number | null>(null); // a tapped Android notification that arrived before its notice was loaded
  const quietNow = quiet || hidden || open !== null;
  const quietRef = useRef(quietNow);
  quietRef.current = quietNow;
  const feedRef = useRef(feed);
  feedRef.current = feed;
  const changed = useRef(onChanged);
  changed.current = onChanged;
  const slot = useHeaderSlot(!hidden);

  const unread = feed.items.filter((item) => !item.read && !readHere.has(item.id)).length;

  const tell = useCallback((fresh: NoticeItem[]) => {
    const queries = fresh.filter((item) => item.kind === "query");
    const approvals = fresh.filter((item) => item.kind === "approved");
    if (fresh.length === 1 && queries.length === 1) {
      return { text: t("noticeBannerQuery", { name: visitName(queries[0]) }), open: () => setOpen({ view: "answer", target: targetOf(queries[0]) }) };
    }
    const text = fresh.length === 1 ? t("noticeBannerApproved", { name: visitName(approvals[0]), amount: money(approvals[0].amount) })
      : approvals.length === fresh.length ? t("noticeGroupApproved", { count: fresh.length, amount: money(sum(fresh)) })
        : t("noticeBannerMany", { count: fresh.length });
    return { text, open: () => setOpen({ view: "list" }) };
  }, []);

  const announce = useCallback(async (fresh: NoticeItem[]) => {
    if (quietRef.current) return;
    try {
      if ((await plugin()?.state())?.dnd) return; // Do Not Disturb: the bell count is all she gets
    } catch { /* no plugin answer: treat as not silenced */ }
    if (!quietRef.current) setBanner(tell(fresh)); // she may have started a visit while we asked
  }, [tell]);

  const flushReads = useCallback(async () => {
    const ids = [...unsentReads.current];
    try {
      if (ids.length && navigator.onLine) { await api.readNotices(ids); ids.forEach((id) => unsentReads.current.delete(id)); }
    } catch { /* the next pull tries again */ }
  }, []);

  const pull = useCallback(async (raise: boolean) => {
    if (!navigator.onLine) return;
    await flushReads();
    try {
      const next = await api.notices();
      setFailed(false);
      writeCache("notices", next);
      const fresh = next.items.filter((item) => !item.read && !seen.current.has(item.id));
      next.items.forEach((item) => seen.current.add(item.id));
      const first = !loaded.current;
      loaded.current = true;
      setFeed(next);
      if (raise && !first && fresh.length && Date.now() > catchUpUntil.current) void announce(fresh);
      const tapped = wanted.current !== null ? next.items.find((item) => item.id === wanted.current) : undefined;
      if (tapped) { wanted.current = null; showItem(tapped); }
      try {
        const known = Math.max(0, ...next.items.map((item) => item.id));
        void plugin()?.watch({ url: apiUrl("/api/notices"), workspace: workspaceId, known, labels: nativeLabels() })?.catch(() => {});
      } catch { /* a plugin that cannot watch just does not */ }
    } catch {
      setFailed(true);
    }
  }, [announce]);

  function showItem(item: NoticeItem) {
    setBanner(null);
    setOpen(item.kind === "query" ? { view: "answer", target: targetOf(item) } : { view: "list" });
  }

  useEffect(() => { void pull(false); }, [pull]);
  useLiveChanges((changes) => {
    if (changes.some((change) => change.type === "notice")) void pull(true);
    if (changes.some((change) => change.type === "notice" || change.type === "claim" || change.type === "reset")) changed.current();
  });
  useEffect(() => {
    // Back from the background, or from no signal: one catch-up, counted only.
    const back = () => {
      if (document.visibilityState !== "visible" || !navigator.onLine) return;
      catchUpUntil.current = Date.now() + CATCH_UP_MS;
      void pull(false);
      changed.current();
    };
    document.addEventListener("visibilitychange", back);
    window.addEventListener("online", back);
    return () => { document.removeEventListener("visibilitychange", back); window.removeEventListener("online", back); };
  }, [pull]);
  useEffect(() => { // the hisaab's "answer" button, and a tapped Android notification
    const answer = (event: Event) => {
      const line = (event as CustomEvent<{ id: number; name: string; amount: number; note: string | null; label: string }>).detail;
      const match = feedRef.current.items.find((item) => item.kind === "query" && item.line_ids.includes(line.id));
      const target: Target = match ? targetOf(match) : {
        id: -line.id, kind: "query", visit_id: 0, household_id: 0, name: line.name, name_hi: line.name, visit_type: "OTHER",
        line_ids: [line.id], amount: line.amount, note: line.note, reply: null, created_at: "", read: true, label: line.label,
      };
      setOpen({ view: "answer", target });
    };
    window.addEventListener("asha:answer", answer);
    const listener = plugin()?.addListener("open", ({ id }) => {
      const item = feedRef.current.items.find((entry) => entry.id === id);
      if (item) showItem(item);
      else { wanted.current = id; void pull(false); }
    });
    return () => { window.removeEventListener("asha:answer", answer); void listener?.then((handle) => handle.remove()); };
  }, [pull]);
  useEffect(() => {
    if (!banner) return;
    const timer = window.setTimeout(() => setBanner(null), BANNER_MS);
    return () => window.clearTimeout(timer);
  }, [banner]);
  useEffect(() => { if (quietNow) setBanner(null); }, [quietNow]); // a visit starting takes the banner away at once
  // Opening the list reads what is in it, but the new lines keep their dot while it stays open.
  useEffect(() => {
    if (open?.view !== "list") { if (!open) setNewIds(new Set()); return; }
    const ids = feed.items.filter((item) => !item.read && !readHere.has(item.id)).map((item) => item.id);
    if (!ids.length) return;
    setNewIds((now) => new Set([...now, ...ids]));
    setReadHere((now) => new Set([...now, ...ids]));
    ids.forEach((id) => unsentReads.current.add(id));
    void flushReads();
  }, [open, feed]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (open?.view === "list") void plugin()?.state().then((state) => setPermission(state.permission)).catch(() => {});
  }, [open?.view]);

  function sent(item: Target, text: string) {
    setAnswered((now) => ({ ...now, [item.id]: text }));
    changed.current();
    void pull(false);
  }

  const answerOf = (item: NoticeItem) => answered[item.id] ?? item.reply
    ?? item.line_ids.map((id) => lines?.find((line) => line.id === id)).find((line) => line && line.status !== "queried" && line.reply)?.reply ?? null;
  const rows = rowsOf(feed.items);
  const bell = <button type="button" className="header-icon-btn notice-bell" aria-haspopup="dialog"
    aria-label={unread ? t("noticeBellAriaNew", { count: unread }) : t("noticeBellAria")} onClick={() => setOpen({ view: "list" })}>
    <Icon name="bell" size={22} />
    {unread > 0 && <span className="notice-count num" aria-hidden="true">{unread > 9 ? "9+" : unread}</span>}
  </button>;

  return <>
    {slot && createPortal(bell, slot)}
    <div className="notice-banner-zone" role="status" aria-live="polite">
      {banner && !quietNow && <button type="button" className="notice-banner" aria-label={t("noticeBannerAria", { text: banner.text })}
        onClick={() => { const go = banner.open; setBanner(null); go(); }}>
        <Icon name="bell" size={18} /><span>{banner.text}</span>
      </button>}
    </div>
    {open && !hidden && <Sheet short title={open.view === "answer" ? t("noticeAnswerTitle") : t("noticeTitle")} onClose={() => setOpen(null)}>
      {open.view === "list" ? <>
        {!online && <p className="notice-note" role="status">{t("noticeOffline")}</p>}
        {failed && online && <Notice onRetry={() => void pull(false)}>{t("noticeLoadFailed")}</Notice>}
        {rows.length ? <ul className="notice-list">
          {rows.map((row) => <Row key={row[0].id} items={row} answerOf={answerOf} fresh={(item) => newIds.has(item.id)}
            onAnswer={(item) => setOpen({ view: "answer", target: targetOf(item) })} />)}
        </ul> : <p className="notice-empty">{t("noticeEmpty")}</p>}
        {permission === "prompt" && <button type="button" className="button button--outline notice-phone"
          onClick={() => void plugin()?.requestPermission().then((state) => setPermission(state.permission)).catch(() => {})}>
          <Icon name="bell" size={20} /> {t("noticePhoneAsk")}
        </button>}
      </> : <Answer key={open.target.id} target={open.target} online={online}
        done={answerOf(open.target)} onSent={sent} onBack={() => setOpen({ view: "list" })} />}
    </Sheet>}
  </>;
}

function nativeLabels(): Record<string, string> {
  return {
    title: t("appName"), channel: t("noticeChannelName"), hidden: t("noticeNativeHidden"),
    approved: t("noticeNativeApproved", { count: "{count}", amount: "{amount}" }),
    query: t("noticeNativeQuery"), queries: t("noticeNativeQueries", { count: "{count}" }), many: t("noticeNativeMany", { count: "{count}" }),
  };
}

function Row({ items, answerOf, fresh, onAnswer }: {
  items: NoticeItem[]; answerOf: (item: NoticeItem) => string | null; fresh: (item: NoticeItem) => boolean; onAnswer: (item: NoticeItem) => void;
}) {
  const [shown, setShown] = useState(false);
  const first = items[0];
  const isNew = items.some(fresh);
  const when_ = <time dateTime={first.created_at}>{when(first.created_at)}</time>;
  const tag = (kind: "approved" | "query" | "answered") =>
    <span className={`notice-tag notice-tag--${kind}`}>{t(kind === "approved" ? "noticeTagApproved" : kind === "query" ? "noticeTagQuery" : "noticeTagAnswered")}</span>;
  const dot = isNew && <span className="notice-new" role="img" aria-label={t("noticeNew")} />;

  if (first.kind === "approved" && items.length > 1) {
    return <li className="notice-row" data-live={`notice-${first.id}`}>
      <button type="button" className="notice-row-main" aria-expanded={shown} onClick={() => setShown(!shown)}>
        <span className="notice-row-head">{tag("approved")}{dot}{when_}</span>
        <strong>{t("noticeGroupApproved", { count: items.length, amount: money(sum(items)) })}</strong>
        <span className="notice-more">{shown ? t("noticeGroupHide") : t("noticeGroupShow")}</span>
      </button>
      {shown && <ul className="notice-names">
        {items.map((item) => <li key={item.id}><span>{visitName(item)}, {visitTypeLabel(item.visit_type)}</span><span className="num">{money(item.amount)}</span></li>)}
      </ul>}
    </li>;
  }
  const body = <>
    <span className="notice-row-head">{tag(first.kind === "approved" ? "approved" : answerOf(first) ? "answered" : "query")}{dot}{when_}</span>
    <strong>{visitName(first)}<span className="notice-visit">{visitTypeLabel(first.visit_type)}</span></strong>
    {first.kind === "approved"
      ? <span className="num">{t("noticeApprovedLine", { amount: money(first.amount) })}</span>
      : <span className="notice-question">{first.note}</span>}
    {first.kind === "query" && answerOf(first) && <span className="notice-reply">{t("noticeRepliedLabel", { text: answerOf(first) ?? "" })}</span>}
  </>;
  return <li className="notice-row" data-live={`notice-${first.id}`}>
    {first.kind === "query"
      ? <button type="button" className="notice-row-main" onClick={() => onAnswer(first)}>{body}</button>
      : <div className="notice-row-main">{body}</div>}
  </li>;
}

const draftKey = (id: number) => `answer-${id}`;

function Answer({ target, online, done, onSent, onBack }: {
  target: Target; online: boolean; done: string | null; onSent: (target: Target, text: string) => void; onBack: () => void;
}) {
  const [text, setText] = useState(() => readCache<string>(draftKey(target.id)) ?? ""); // survives a failed send and a closed app
  const [state, setState] = useState<"idle" | "sending" | "failed" | "already" | "sent">("idle");
  const [listening, setListening] = useState(false);
  const [heard, setHeard] = useState("");
  const [micFailed, setMicFailed] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => () => stopListening(), []);

  function edit(next: string) {
    setText(next);
    writeCache(draftKey(target.id), next);
    if (state === "failed") setState("idle");
  }

  async function dictate() {
    if (listening) { stopListening(); return; }
    setListening(true);
    setMicFailed(false);
    setHeard("");
    try {
      const said = (await listenOnce({ onPartial: setHeard })).trim();
      if (said) edit(`${text.trim()}${text.trim() ? " " : ""}${said}`.slice(0, 500));
      else setMicFailed(true);
    } catch {
      setMicFailed(true);
    } finally {
      setListening(false);
      setHeard("");
      box.current?.focus();
    }
  }

  async function send() {
    const answer = text.trim();
    if (!answer || state === "sending") return;
    setState("sending");
    const results = await Promise.allSettled(target.line_ids.map((id) => api.replyClaim(id, answer)));
    const taken = results.some((result) => result.status === "rejected" && result.reason instanceof ApiError && result.reason.status === 409);
    const broken = results.some((result) => result.status === "rejected" && !(result.reason instanceof ApiError && result.reason.status === 409));
    if (broken) { setState("failed"); return; } // the text stays in the box and in storage
    try { localStorage.removeItem(`asha:${draftKey(target.id)}`); } catch { /* ignore */ }
    setState(taken && results.every((result) => result.status === "rejected") ? "already" : "sent");
    onSent(target, answer);
  }

  const quick = [...(yesNo.test(target.note ?? "") ? [t("noticeQuickYes"), t("noticeQuickNo")] : []), t("noticeQuickLater")];
  return <div className="notice-answer stack">
    <button type="button" className="text-button notice-back" onClick={onBack}><Icon name="back" size={18} /> {t("noticeBack")}</button>
    <section className="card notice-visit-card">
      <span>{t("noticeVisitLabel")}</span>
      <strong>{visitName(target)}</strong>
      <span>{target.label}{target.amount ? <>, <span className="num">{money(target.amount)}</span></> : null}</span>
    </section>
    <blockquote className="notice-quote">
      <span>{t("noticeQuestionLabel")}</span>
      <p>{target.note}</p>
    </blockquote>
    {done || state === "sent" || state === "already" ? <div className="notice-sent" role="status">
      <p><Icon name="check" size={20} /> {state === "already" ? t("noticeAlreadyAnswered") : state === "sent" ? t("noticeSent") : t("noticeTagAnswered")}</p>
      {done && <p className="notice-reply">{t("noticeRepliedLabel", { text: done })}</p>}
    </div> : <form className="transcript-form" onSubmit={(event) => { event.preventDefault(); void send(); }}>
      <label htmlFor="notice-answer">{t("noticeYourAnswer")}</label>
      <div className="notice-quick">
        {quick.map((answer) => <button key={answer} type="button" className="chip-button" onClick={() => { edit(answer); box.current?.focus(); }}>{answer}</button>)}
      </div>
      <textarea id="notice-answer" ref={box} rows={3} maxLength={500} value={text} onChange={(event) => edit(event.target.value)} />
      <div className="notice-mic">
        <button type="button" className={`button button--outline${listening ? " is-listening" : ""}`} aria-pressed={listening} onClick={() => void dictate()}>
          <Icon name={listening ? "stop" : "mic"} size={20} /> {listening ? t("noticeMicStop") : t("noticeMicStart")}
        </button>
        <span className="notice-heard" aria-live="polite">{listening ? heard || t("voiceListening") : micFailed ? t("noticeMicFailed") : ""}</span>
      </div>
      {state === "failed" && <p className="notice-error" role="alert">{t("noticeSendFailed")}</p>}
      {!online && state !== "failed" && <p className="notice-note" role="status">{t("noticeOffline")}</p>}
      <button type="submit" className="button button--ink" disabled={!text.trim() || state === "sending" || listening}>
        {state === "sending" ? t("noticeSending") : t("noticeSend")} <Icon name="arrow" />
      </button>
    </form>}
  </div>;
}
