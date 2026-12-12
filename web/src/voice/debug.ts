// On-screen phone diagnostics enabled only with `?debug=1`.
// Strict privacy rule: never log transcript text, spoken words, or household names (levels/codes/bytes only).
import { getEngineMode, subscribeEngineMode } from "../engine.ts";

export interface DiagEntry {
  at: string;
  event: string;
  data?: Record<string, string | number | boolean | null | undefined>;
}

declare global {
  interface Window {
    __ashaDebugLog?: DiagEntry[];
    __ashaClipPlays?: number;
  }
}

const MAX_ENTRIES = 120;
const entries: DiagEntry[] = [];
let state = {
  online: typeof navigator !== "undefined" ? navigator.onLine : true,
  engine: getEngineMode(),
  sarvam: "unknown",
  stt: "unknown",
  voice: "none", // who made the last clip she heard
};

let panel: HTMLDivElement | null = null;
let statusEl: HTMLDivElement | null = null;
let listEl: HTMLPreElement | null = null;
let collapsed = false;

export function isDebugEnabled(): boolean {
  if (typeof location === "undefined") return false;
  try {
    return new URLSearchParams(location.search).get("debug") === "1";
  } catch {
    return false;
  }
}

function nowStamp(): string {
  const d = new Date();
  return d.toISOString().slice(11, 23);
}

function formatEntry(entry: DiagEntry): string {
  const kv = entry.data
    ? " " + Object.entries(entry.data)
      .filter(([, v]) => v !== undefined)
      .map(([k, v]) => `${k}=${String(v)}`)
      .join(" ")
    : "";
  return `${entry.at} ${entry.event}${kv}`;
}

function renderPanel() {
  if (!panel || !statusEl || !listEl) return;
  statusEl.textContent = `online=${state.online} | engine=${state.engine} | sarvam=${state.sarvam} | stt=${state.stt} | voice=${state.voice}`;
  listEl.textContent = entries.map(formatEntry).join("\n");
  listEl.scrollTop = listEl.scrollHeight;
}

function copyText(text: string): Promise<boolean> {
  if (navigator.clipboard?.writeText) {
    return navigator.clipboard.writeText(text).then(() => true).catch(() => fallbackCopy(text));
  }
  return Promise.resolve(fallbackCopy(text));
}

function fallbackCopy(text: string): boolean {
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.cssText = "position:fixed;left:-9999px;top:0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(area);
    return ok;
  } catch {
    return false;
  }
}

export function mountDebugPanel() {
  if (!isDebugEnabled() || typeof document === "undefined" || panel) return;
  const attach = () => {
    if (panel || !document.body) return;
    panel = document.createElement("div");
    panel.id = "asha-voice-debug";
    panel.setAttribute("role", "region");
    panel.setAttribute("aria-label", "Voice diagnostics");
    panel.style.cssText = [
      "position:fixed", "top:60px", "right:8px", "z-index:99999",
      "width:min(360px,92vw)", "background:rgba(17,24,39,0.94)", "color:#f3f4f6",
      "font:11px/1.35 ui-monospace,SFMono-Regular,Menlo,monospace",
      "border:1px solid #374151", "border-radius:10px", "padding:8px",
      "box-shadow:0 8px 24px rgba(0,0,0,0.35)",
    ].join(";");

    const header = document.createElement("div");
    header.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:6px;flex-wrap:wrap;";

    const title = document.createElement("strong");
    title.textContent = "ASHA Voice Debug";
    title.style.cssText = "font-size:12px;color:#93c5fd;";

    const controls = document.createElement("div");
    controls.style.cssText = "display:flex;gap:4px;";

    const btnStyle = "background:#1f2937;color:#f9fafb;border:1px solid #4b5563;border-radius:6px;padding:3px 7px;font-size:11px;cursor:pointer;";

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.textContent = "Copy log";
    copyBtn.style.cssText = btnStyle;
    copyBtn.onclick = () => {
      const payload = [
        `# ASHA Didi Voice Diagnostics (${new Date().toISOString()})`,
        `online=${state.online} engine=${state.engine} sarvam=${state.sarvam} stt=${state.stt} voice=${state.voice}`,
        `ua=${navigator.userAgent}`,
        ...entries.map(formatEntry),
      ].join("\n");
      void copyText(payload).then((ok) => {
        copyBtn.textContent = ok ? "Copied!" : "Copy failed";
        setTimeout(() => { copyBtn.textContent = "Copy log"; }, 1800);
      });
    };

    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.textContent = "Clear";
    clearBtn.style.cssText = btnStyle;
    clearBtn.onclick = () => {
      entries.length = 0;
      renderPanel();
    };

    const hideBtn = document.createElement("button");
    hideBtn.type = "button";
    hideBtn.textContent = "Hide";
    hideBtn.style.cssText = btnStyle;
    hideBtn.onclick = () => {
      collapsed = !collapsed;
      if (listEl) listEl.style.display = collapsed ? "none" : "block";
      hideBtn.textContent = collapsed ? "Show" : "Hide";
    };

    controls.append(copyBtn, clearBtn, hideBtn);
    header.append(title, controls);

    statusEl = document.createElement("div");
    statusEl.style.cssText = "padding:4px 6px;background:#111827;border-radius:6px;margin-bottom:6px;color:#fcd34d;word-break:break-word;";

    listEl = document.createElement("pre");
    listEl.style.cssText = "margin:0;max-height:210px;overflow:auto;white-space:pre-wrap;word-break:break-word;font-size:10.5px;color:#e5e7eb;";

    panel.append(header, statusEl, listEl);
    document.body.appendChild(panel);
    renderPanel();
  };

  if (document.body) attach();
  else document.addEventListener("DOMContentLoaded", attach, { once: true });
}

export function updateDiagState(patch: Partial<typeof state>) {
  state = { ...state, ...patch };
  if (typeof navigator !== "undefined") state.online = navigator.onLine;
  renderPanel();
}

export function diag(event: string, data?: DiagEntry["data"]) {
  const entry: DiagEntry = { at: nowStamp(), event, ...(data ? { data } : {}) };
  if (entries.length >= MAX_ENTRIES) entries.shift();
  entries.push(entry);
  console.info(`[asha] ${formatEntry(entry)}`); // lands in adb logcat (Capacitor/Console) for field debugging
  if (typeof window !== "undefined") {
    window.__ashaDebugLog = entries;
  }
  mountDebugPanel();
  renderPanel();
}

if (typeof window !== "undefined") {
  window.__ashaDebugLog = entries;
  window.addEventListener("error", (event) => diag("js:error", { msg: String(event.message).slice(0, 160), at: `${event.filename?.split("/").pop()}:${event.lineno}` }));
  window.addEventListener("unhandledrejection", (event) => diag("js:rejection", { msg: String(event.reason?.message ?? event.reason).slice(0, 160) }));
  window.addEventListener("online", () => {
    updateDiagState({ online: true });
    diag("net:online");
  });
  window.addEventListener("offline", () => {
    updateDiagState({ online: false });
    diag("net:offline");
  });
  subscribeEngineMode((mode) => {
    updateDiagState({ engine: mode });
    diag("engine:mode", { mode });
  });
  mountDebugPanel();
}
