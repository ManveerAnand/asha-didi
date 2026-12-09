import { Capacitor } from "@capacitor/core";

const STORAGE_KEY = "asha-didi:api-base-url";
const DEFAULT_NATIVE_BASE_URL = "http://127.0.0.1:3700";
const CLOUDFLARE_TUNNEL_SUFFIX = ".trycloudflare.com";

export function isNativeApp(): boolean {
  try {
    return typeof window !== "undefined" && Capacitor.isNativePlatform();
  } catch {
    return false;
  }
}

/**
 * Normalizes a server address entered by the user into a canonical origin (`scheme://host[:port]`).
 * Accepts:
 * - Full URL: `https://my-tunnel.trycloudflare.com` or `http://127.0.0.1:3700`
 * - Bare Cloudflare tunnel slug (subdomain only): `my-tunnel` -> `https://my-tunnel.trycloudflare.com`
 * - Bare hostname/domain without scheme: `my-tunnel.trycloudflare.com` -> `https://my-tunnel.trycloudflare.com`
 * - Bare local host/IP with optional port: `127.0.0.1:3700` / `localhost:3700` -> `http://127.0.0.1:3700`
 */
export function normalizeBaseUrl(raw: string | null | undefined): string {
  const trimmed = (raw ?? "").trim();
  if (!trimmed || /\s/.test(trimmed)) return "";

  let candidate = trimmed;
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(candidate)) {
    if (!/^https?:\/\//i.test(candidate)) return "";
  } else if (/^(?:localhost|127(?:\.\d{1,3}){3}|10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2})(?::\d{1,5})?(?:\/.*)?$/i.test(candidate)) {
    candidate = `http://${candidate}`;
  } else if (/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(candidate)) {
    candidate = `https://${candidate.toLowerCase()}${CLOUDFLARE_TUNNEL_SUFFIX}`;
  } else if (/^[a-z0-9-]+(?:\.[a-z0-9-]+)+(?::\d{1,5})?(?:\/.*)?$/i.test(candidate)) {
    candidate = `https://${candidate}`;
  } else {
    return "";
  }

  try {
    const parsed = new URL(candidate);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return "";
    if (!parsed.hostname) return "";
    return parsed.origin;
  } catch {
    return "";
  }
}

export async function checkServerHealth(baseUrl: string, timeoutMs = 6000): Promise<{ ok: boolean; error?: string }> {
  const clean = normalizeBaseUrl(baseUrl);
  if (!clean) return { ok: false, error: "invalid" };
  const controller = new AbortController();
  const timer = typeof window !== "undefined" ? window.setTimeout(() => controller.abort(), timeoutMs) : undefined;
  try {
    const res = await fetch(`${clean}/api/health`, { cache: "no-store", signal: controller.signal });
    if (!res.ok) return { ok: false, error: `http_${res.status}` };
    const payload = await res.json().catch(() => null) as { ok?: boolean } | null;
    if (!payload || payload.ok !== true) return { ok: false, error: "invalid_health" };
    return { ok: true };
  } catch {
    return { ok: false, error: "network" };
  } finally {
    if (timer !== undefined) window.clearTimeout(timer);
  }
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
