// Live phone-to-PC sync: follows the workspace change feed, over SSE or by polling when a proxy buffers streams.
import { useEffect, useRef } from "react";
import { workspaceId } from "./api";
import { apiUrl } from "./api-base";

export type Change = { type: "visit" | "alert" | "claim" | "household" | "notice" | "reset"; id: number | null; at: string };

const HELLO_MS = 2_500;
const POLL_MS = 1_000;

/** Calls onChanges for every batch of writes in this workspace; returns a stop function. */
function watchChanges(onChanges: (changes: Change[]) => void): () => void {
  let cursor: number | null = null;
  let abort: AbortController | undefined; // one per connected spell; aborting it stops everything
  let batch: Change[] = [];

  function emit(change: Change) {
    // One save writes several rows: hand them over together so the screen reloads once.
    if (batch.push(change) === 1) window.setTimeout(() => { const out = batch; batch = []; onChanges(out); }, 100);
  }

  const url = (path: string) => apiUrl(`/api/${path}?ws=${workspaceId}${cursor === null ? "" : `&since=${cursor}`}`);

  async function poll(signal: AbortSignal) {
    try {
      const response = await fetch(url("changes"), { cache: "no-store", signal });
      if (!response.ok) return;
      const body = await response.json() as { cursor: number; events: Change[] };
      if (signal.aborted) return;
      cursor = body.cursor;
      body.events.forEach(emit);
    } catch { /* offline or server restarting: the next round retries */ }
  }

  async function pollLoop(signal: AbortSignal) {
    while (!signal.aborted) {
      await poll(signal);
      await new Promise((resolve) => window.setTimeout(resolve, POLL_MS));
    }
  }

  async function connect(signal: AbortSignal) {
    await poll(signal); // fixes the starting point, and catches up at once after a hidden or offline spell
    if (signal.aborted) return;
    const source = new EventSource(url("events"));
    let helloTimer = 0;
    const close = () => { window.clearTimeout(helloTimer); source.close(); };
    const fallBack = () => { close(); void pollLoop(signal); };
    const expectHello = () => { helloTimer ||= window.setTimeout(fallBack, HELLO_MS); };
    const received = (event: MessageEvent) => { if (event.lastEventId) cursor = Number(event.lastEventId); };
    source.addEventListener("hello", (event) => {
      window.clearTimeout(helloTimer);
      helloTimer = 0;
      received(event as MessageEvent);
    });
    source.onmessage = (event) => { received(event); emit(JSON.parse(event.data) as Change); };
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) fallBack(); // refused outright: no auto-reconnect
      else expectHello();
    };
    signal.addEventListener("abort", close);
    expectHello();
  }

  function stop() {
    abort?.abort();
    abort = undefined;
  }

  function sync() {
    const wanted = navigator.onLine && document.visibilityState === "visible";
    if (!wanted) stop();
    else if (!abort) {
      abort = new AbortController();
      void connect(abort.signal);
    }
  }

  document.addEventListener("visibilitychange", sync);
  window.addEventListener("online", sync);
  window.addEventListener("offline", sync);
  sync();
  return () => {
    stop();
    document.removeEventListener("visibilitychange", sync);
    window.removeEventListener("online", sync);
    window.removeEventListener("offline", sync);
  };
}

// Gently tints elements marked data-live="claim-5 visit-9" as the reload brings them in.
function highlight(changes: Change[]) {
  const wanted = changes.filter((c) => c.id !== null).map((c) => `[data-live~="${c.type}-${c.id}"]`).join();
  if (!wanted) return;
  const done = new WeakSet<Element>();
  let tries = 30;
  const timer = window.setInterval(() => {
    document.querySelectorAll(wanted).forEach((element) => {
      if (done.has(element)) return;
      done.add(element);
      element.animate([{ backgroundColor: "rgba(60, 160, 90, 0.28)", offset: 0 }], { duration: 2_500, easing: "ease-in" });
    });
    if (--tries === 0) window.clearInterval(timer);
  }, 100);
}

export function useLiveChanges(onChange: (changes: Change[]) => void) {
  const latest = useRef(onChange);
  latest.current = onChange;
  useEffect(() => watchChanges((changes) => { latest.current(changes); highlight(changes); }), []);
}
