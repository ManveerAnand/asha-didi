import type { DangerRule, Household, QueuedVisit, SpokenText, VisitType, Symptom } from "./api";

export function readCache<T>(key: string): T | null {
  try {
    return JSON.parse(localStorage.getItem(`asha:${key}`) ?? "null");
  } catch {
    return null;
  }
}

export function writeCache(key: string, value: unknown) {
  try {
    localStorage.setItem(`asha:${key}`, JSON.stringify(value));
  } catch {
    // A visit can still be recorded while the browser is restricting this cache.
  }
}

export function localVisitTime(date: Date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, -1);
}

export function visitId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

export function offlineAlerts(
  rules: DangerRule[], household: Household, visitType: VisitType, symptoms: Symptom[], recordedAt = new Date(),
  spokenAgeDays: number | null = null,
): SpokenText[] {
  // Like confirm_visit: the age she said, else days since the recorded birth.
  const elapsed = household.child_dob
    ? (Date.parse(localVisitTime(recordedAt).slice(0, 10)) - Date.parse(household.child_dob)) / 86_400_000
    : null;
  const ageDays = spokenAgeDays ?? (elapsed !== null && elapsed >= 0 ? elapsed : null);

  return rules.filter((rule) => {
    // Same as APPLIES_TO in backend/app/danger.py: postpartum rules are for the mother at HBNC visits only.
    const matchesType = rule.applies_to === "pregnancy" ? visitType === "ANC"
      : rule.applies_to === "postpartum" ? visitType === "HBNC"
      : visitType === "HBNC" || visitType === "IMMUNISATION";
    return matchesType
      && (rule.max_child_age_days === null || (ageDays !== null && ageDays >= 0 && ageDays <= rule.max_child_age_days))
      && (rule.min_child_age_days == null || (ageDays !== null && ageDays >= rule.min_child_age_days))
      && rule.all_of.every((symptom) => symptoms.includes(symptom))
      && (!rule.any_of.length || rule.any_of.some((symptom) => symptoms.includes(symptom)));
  }).map((rule) => ({
    text: rule.text.replaceAll("{name}", household.name),
    speech: rule.speech.replaceAll("{name}", household.name_hi),
  }));
}

async function queueRequest<T>(mode: IDBTransactionMode, run: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const open = indexedDB.open("asha-didi", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("visits", { keyPath: "client_id" });
    open.onerror = () => reject(open.error);
    open.onsuccess = () => resolve(open.result);
  });
  try {
    return await new Promise<T>((resolve, reject) => {
      const transaction = db.transaction("visits", mode);
      const request = run(transaction.objectStore("visits"));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onabort = () => reject(transaction.error);
    });
  } finally {
    db.close();
  }
}

export const visitQueue = {
  add: (visit: QueuedVisit) => queueRequest("readwrite", (store) => store.add(visit)),
  list: async (): Promise<QueuedVisit[]> => {
    const items = await queueRequest<QueuedVisit[]>("readonly", (store) => store.getAll());
    // Always prioritize untried/healthy visits ahead of previously errored items so one poison pill never blocks others.
    return items.sort((a, b) => Number(Boolean(a.sync_error)) - Number(Boolean(b.sync_error)));
  },
  remove: (clientId: string) => queueRequest("readwrite", (store) => store.delete(clientId)),
  markError: async (clientId: string, status: number, message: string): Promise<void> => {
    try {
      const existing = await queueRequest<QueuedVisit | undefined>("readonly", (store) => store.get(clientId));
      if (!existing) return;
      const updated: QueuedVisit = {
        ...existing,
        sync_error: { status, message, at: new Date().toISOString() },
      };
      await queueRequest("readwrite", (store) => store.put(updated));
    } catch {
      // Never lose the queued visit if metadata tagging fails.
    }
  },
};

export interface QueueFlushSummary {
  synced: number;
  failed: number;
  conflicts: number;
}

/** Flush queued visits with per-item error isolation so one 404/422/503 never blocks later visits. */
export async function syncQueuedVisits(
  sendVisit: (visit: QueuedVisit) => Promise<unknown>,
  options: { skipIds?: Set<string>; onlyHealthy?: boolean } = {},
): Promise<QueueFlushSummary> {
  const summary: QueueFlushSummary = { synced: 0, failed: 0, conflicts: 0 };
  const items = await visitQueue.list();
  for (const visit of items) {
    if (options.skipIds?.has(visit.client_id)) continue;
    if (options.onlyHealthy && visit.sync_error) continue;
    try {
      await sendVisit(visit);
      await visitQueue.remove(visit.client_id);
      summary.synced += 1;
    } catch (error) {
      const status = typeof (error as { status?: unknown })?.status === "number"
        ? (error as { status: number }).status
        : 0;
      const message = error instanceof Error ? error.message : "sync_error";
      if (status === 0) break; // Network offline: stop retrying until signal returns.
      if (status === 409 && message === "duplicate") {
        summary.conflicts += 1;
        continue;
      }
      await visitQueue.markError(visit.client_id, status, message);
      summary.failed += 1;
    }
  }
  return summary;
}

/** Erase all local PHI, queued visits, audio blobs, and cached API/name clips on this device (DPDP erasure). */
export async function clearLocalData(): Promise<void> {
  try { localStorage.clear(); } catch { /* ignore */ }
  try { sessionStorage.clear(); } catch { /* ignore */ }
  if (typeof caches !== "undefined") {
    await Promise.allSettled([caches.delete("asha-data"), caches.delete("asha-names")]);
  }
  if (typeof indexedDB !== "undefined") {
    await Promise.all(["asha-didi", "asha-didi-faces"].map((name) => new Promise<void>((resolve) => {
      try {
        const req = indexedDB.deleteDatabase(name);
        req.onsuccess = () => resolve();
        req.onerror = () => resolve();
        req.onblocked = () => resolve();
      } catch {
        resolve();
      }
    })));
  }
}
