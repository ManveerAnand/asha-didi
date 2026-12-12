import { registerPlugin, type PluginListenerHandle } from "@capacitor/core";
import { isNativeApp } from "../api-base.ts";
import { diag } from "./debug.ts";

export type NativeMicPermission = "granted" | "denied" | "prompt" | "prompt-with-rationale";

export interface OfflineSpeechAvailability {
  available: boolean;
  onDevice: boolean;
  hindiInstalled?: boolean;
  hindiSupported: boolean;
  permission: NativeMicPermission;
  sdkInt: number;
}

interface OfflineSpeechPlugin {
  isAvailable(options?: { lang?: string }): Promise<OfflineSpeechAvailability>;
  checkPermissions(): Promise<{ microphone: NativeMicPermission }>;
  requestMicPermission(options?: { showRationale?: boolean; skipNativeRationale?: boolean }): Promise<{
    granted: boolean;
    permission: NativeMicPermission;
  }>;
  start(options?: { lang?: string; preferOffline?: boolean; skipNativeRationale?: boolean; quiet?: boolean }): Promise<{
    started: boolean;
    onDevice: boolean;
  }>;
  stop(options?: { cancel?: boolean }): Promise<void>;
  whenUnmuted(): Promise<void>;
  openOfflinePackSettings(options?: { lang?: string; triggerDownload?: boolean }): Promise<{
    opened: boolean;
    triggeredDownload: boolean;
    target: string;
  }>;
  addListener(eventName: "partial", listener: (data: { text: string }) => void): Promise<PluginListenerHandle>;
  addListener(eventName: "final", listener: (data: { text: string; alternatives?: string[] }) => void): Promise<PluginListenerHandle>;
  addListener(eventName: "error", listener: (data: { code: string; nativeCode?: number; message?: string }) => void): Promise<PluginListenerHandle>;
  addListener(eventName: "end", listener: (data: { reason?: string }) => void): Promise<PluginListenerHandle>;
}

const OfflineSpeech = registerPlugin<OfflineSpeechPlugin>("OfflineSpeech");

const NATIVE_LISTEN_LIMIT_MS = 25_000;

export function isNativeSpeechSupported(): boolean {
  return isNativeApp();
}

/** Native only: resolves once the recogniser's beep mute is lifted, so Didi's first sound is not clipped. Capped, never hangs. */
export async function whenUnmuted(): Promise<void> {
  if (!isNativeApp()) return;
  await Promise.race([OfflineSpeech.whenUnmuted().catch(() => {}), new Promise((done) => setTimeout(done, 600))]);
}

export async function checkNativeSpeech(lang = "hi-IN"): Promise<OfflineSpeechAvailability | null> {
  if (!isNativeApp()) return null;
  try {
    return await OfflineSpeech.isAvailable({ lang });
  } catch {
    return null;
  }
}

export async function checkNativeMicPermission(): Promise<NativeMicPermission> {
  if (!isNativeApp()) return "granted";
  try {
    const res = await OfflineSpeech.checkPermissions();
    return res.microphone ?? "prompt";
  } catch {
    return "prompt";
  }
}

export async function requestNativeMicPermission(
  options: { showRationale?: boolean; skipNativeRationale?: boolean } = {},
): Promise<{ granted: boolean; permission: NativeMicPermission }> {
  if (!isNativeApp()) return { granted: true, permission: "granted" };
  try {
    return await OfflineSpeech.requestMicPermission(options);
  } catch {
    return { granted: false, permission: "denied" };
  }
}

export async function openOfflineHindiPackSettings(
  options: { lang?: string; triggerDownload?: boolean } = {},
): Promise<{ opened: boolean; triggeredDownload: boolean; target: string }> {
  if (!isNativeApp()) return { opened: false, triggeredDownload: false, target: "" };
  try {
    return await OfflineSpeech.openOfflinePackSettings({
      lang: options.lang ?? "hi-IN",
      triggerDownload: options.triggerDownload ?? true,
    });
  } catch {
    return { opened: false, triggeredDownload: false, target: "" };
  }
}

export function nativeListen(
  capture: { signal: AbortSignal; setStop: (stop: () => void) => void; onReady: () => void },
  onPartial?: (text: string) => void,
  options: { lang?: string; preferOffline?: boolean; skipNativeRationale?: boolean; quiet?: boolean } = {},
): Promise<string> {
  if (!isNativeApp()) return Promise.reject(new Error("unsupported"));

  return new Promise<string>((resolve, reject) => {
    let settled = false;
    let latestPartial = "";
    const handles: PluginListenerHandle[] = [];
    let limitTimer: ReturnType<typeof setTimeout> | undefined;

    function removeHandles() {
      while (handles.length) {
        const handle = handles.pop();
        void handle?.remove().catch(() => {});
      }
    }

    function finish(result?: string, error?: Error) {
      if (settled) return;
      settled = true;
      if (limitTimer !== undefined) clearTimeout(limitTimer);
      capture.signal.removeEventListener("abort", onAbort);
      removeHandles();
      if (error) reject(error);
      else if (result && result.trim()) resolve(result.trim());
      else reject(new Error("no-speech"));
    }

    function onAbort() {
      void OfflineSpeech.stop({ cancel: true }).catch(() => {});
      finish(undefined, new Error("no-speech"));
    }

    if (capture.signal.aborted) {
      finish(undefined, new Error("no-speech"));
      return;
    }

    capture.signal.addEventListener("abort", onAbort, { once: true });
    capture.setStop(() => {
      void OfflineSpeech.stop({ cancel: false }).catch(() => {});
    });

    void (async () => {
      try {
        const partialHandle = await OfflineSpeech.addListener("partial", ({ text }) => {
          if (settled) return;
          const clean = (text ?? "").trim();
          if (clean) {
            latestPartial = clean;
            onPartial?.(clean);
          }
        });
        handles.push(partialHandle);

        const finalHandle = await OfflineSpeech.addListener("final", ({ text }) => {
          if (settled) return;
          const transcript = (text ?? "").trim() || latestPartial;
          diag("native:final", { hasTranscript: Boolean(transcript) });
          finish(transcript);
        });
        handles.push(finalHandle);

        const errorHandle = await OfflineSpeech.addListener("error", ({ code, nativeCode }) => {
          if (settled) return;
          diag("native:error", { code, nativeCode });
          if (code === "not-allowed") {
            finish(undefined, new Error("not-allowed"));
            return;
          }
          if (code === "language-not-supported") {
            finish(undefined, new Error("language-not-supported"));
            return;
          }
          if (code === "network") {
            finish(undefined, new Error("network"));
            return;
          }
          if (code === "no-speech") {
            if (latestPartial) finish(latestPartial);
            else finish(undefined, new Error("no-speech"));
            return;
          }
          if (latestPartial) finish(latestPartial);
          else finish(undefined, new Error(code === "audio" || code === "client" ? "unsupported" : "no-speech"));
        });
        handles.push(errorHandle);

        const endHandle = await OfflineSpeech.addListener("end", ({ reason }) => {
          if (settled) return;
          diag("native:end", { reason: reason ?? "end", hasPartial: Boolean(latestPartial) });
          if (latestPartial) finish(latestPartial);
          else finish(undefined, new Error("no-speech"));
        });
        handles.push(endHandle);

        if (settled || capture.signal.aborted) {
          removeHandles();
          return;
        }

        const started = await OfflineSpeech.start({
          lang: options.lang ?? "hi-IN",
          preferOffline: options.preferOffline ?? true,
          skipNativeRationale: options.skipNativeRationale ?? true,
          quiet: options.quiet ?? false, // the wake word restarts often: no start and stop beeps
        });
        if (settled || capture.signal.aborted) {
          void OfflineSpeech.stop({ cancel: true }).catch(() => {});
          return;
        }
        diag("native:start", { onDevice: started.onDevice });
        capture.onReady();
        limitTimer = setTimeout(() => {
          void OfflineSpeech.stop({ cancel: false }).catch(() => {});
        }, NATIVE_LISTEN_LIMIT_MS);
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err ?? "");
        const normalized = message.includes("not-allowed")
          ? "not-allowed"
          : message.includes("language-not-supported")
            ? "language-not-supported"
            : "unsupported";
        diag("native:start-error", { code: normalized });
        finish(undefined, new Error(normalized));
      }
    })();
  });
}
