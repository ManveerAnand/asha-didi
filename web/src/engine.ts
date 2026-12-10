// Engine mode for testing & local-first control:
// - "auto" (default): local-first (deterministic rules, baked/cached audio), APIs only when needed.
// - "online": always exercise online APIs (LLM + Sarvam STT/TTS) to test online quality.
// - "local": zero API calls (/api/stt, /api/tts, /api/converse), identical to airplane mode with network up.
//   One exception: if the server lists the local IndicF5 voice and it is up, speech comes from it via /api/tts.
// - "gemini": voice testing without Sarvam credits: Gemini transcribes and speaks, baked clips if it fails.

export type EngineMode = "auto" | "online" | "local" | "gemini";

const STORAGE_KEY = "asha-didi:engine-mode";

export function isValidEngineMode(value: string | null | undefined): value is EngineMode {
  return value === "auto" || value === "online" || value === "local" || value === "gemini";
}

function readInitialMode(): EngineMode {
  try {
    if (typeof window !== "undefined") {
      const fromQuery = new URLSearchParams(window.location.search).get("engine")?.trim().toLowerCase();
      if (isValidEngineMode(fromQuery)) return fromQuery;
    }
  } catch { /* ignore */ }
  try {
    if (typeof localStorage !== "undefined") {
      const stored = localStorage.getItem(STORAGE_KEY)?.trim().toLowerCase();
      if (isValidEngineMode(stored)) return stored;
    }
  } catch { /* ignore */ }
  return "auto";
}

let activeMode: EngineMode = readInitialMode();
const listeners = new Set<(mode: EngineMode) => void>();

export function getEngineMode(): EngineMode {
  return activeMode;
}

export function isLocalOnlyMode(): boolean {
  return activeMode === "local";
}

export function isOnlineForcedMode(): boolean {
  return activeMode === "online";
}

export function isGeminiMode(): boolean {
  return activeMode === "gemini";
}

export function setEngineMode(next: EngineMode): void {
  if (!isValidEngineMode(next)) return;
  activeMode = next;
  try {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(STORAGE_KEY, next);
    }
  } catch { /* ignore */ }
  for (const listener of listeners) {
    try { listener(next); } catch { /* ignore */ }
  }
}

export function subscribeEngineMode(listener: (mode: EngineMode) => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}
