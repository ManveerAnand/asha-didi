import { Capacitor } from "@capacitor/core";

const STORAGE_KEY = "asha-didi:api-base-url";
const DEFAULT_NATIVE_BASE_URL = "http://127.0.0.1:3700";

export function isNativeApp(): boolean {
  try {
    return typeof window !== "undefined" && Capacitor.isNativePlatform();
  } catch {
    return false;
  }
}

export function normalizeBaseUrl(raw: string | null | undefined): string {
  const trimmed = (raw ?? "").trim().replace(/\/+$/, "");
  if (!trimmed) return "";
  if (!/^https?:\/\/[^\s/]+/i.test(trimmed)) return "";
  return trimmed;
}

export function getBuildApiBaseUrl(): string {
  const fromEnv = typeof import.meta !== "undefined"
    ? (import.meta as ImportMeta & { env?: Record<string, string | undefined> }).env?.VITE_API_BASE_URL
    : undefined;
  return normalizeBaseUrl(fromEnv);
}

/**
 * Returns the configured API origin (without trailing slash) on native Capacitor builds,
 * or "" in normal web browsers so relative `/api/*` requests continue working identically.
 */
export function getApiBaseUrl(): string {
  if (!isNativeApp()) return "";
  try {
    if (typeof localStorage !== "undefined") {
      const saved = normalizeBaseUrl(localStorage.getItem(STORAGE_KEY));
      if (saved) return saved;
    }
  } catch { /* ignore */ }
  return getBuildApiBaseUrl() || DEFAULT_NATIVE_BASE_URL;
}

export function setCustomApiBaseUrl(url: string): string {
  const clean = normalizeBaseUrl(url);
  try {
    if (typeof localStorage !== "undefined") {
      if (clean) localStorage.setItem(STORAGE_KEY, clean);
      else localStorage.removeItem(STORAGE_KEY);
    }
  } catch { /* ignore */ }
  return getApiBaseUrl();
}

export function hasCustomApiBaseUrl(): boolean {
  try {
    return typeof localStorage !== "undefined" && Boolean(normalizeBaseUrl(localStorage.getItem(STORAGE_KEY)));
  } catch {
    return false;
  }
}

export function apiUrl(path: string): string {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const base = getApiBaseUrl();
  return base ? `${base}${normalizedPath}` : normalizedPath;
}

export function wsApiUrl(path: string): string {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const base = getApiBaseUrl();
  if (base) {
    const wsOrigin = base.replace(/^https:/i, "wss:").replace(/^http:/i, "ws:");
    return `${wsOrigin}${normalizedPath}`;
  }
  const proto = typeof location !== "undefined" && location.protocol === "https:" ? "wss" : "ws";
  const host = typeof location !== "undefined" ? location.host : "localhost";
  return `${proto}://${host}${normalizedPath}`;
}
