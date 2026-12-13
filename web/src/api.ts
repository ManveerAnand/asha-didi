export type VisitType = "ANC" | "HBNC" | "IMMUNISATION" | "FP_REFERRAL" | "OTHER";
export type Category = "pregnant" | "newborn" | "child" | "eligible_couple";
export type Symptom =
  | "swelling" | "headache" | "blurred_vision" | "bleeding" | "fits" | "high_fever"
  | "severe_abdominal_pain" | "reduced_fetal_movement" | "high_bp" | "fever" | "not_feeding"
  | "fast_breathing" | "cold_body" | "jaundice" | "lethargy" | "umbilical_infection"
  | "excess_pads" | "foul_discharge" | "maternal_fever" | "low_feeding" | "low_urine" | "very_low_weight" | "chest_indrawing"
  | "low_bp" | "severe_anaemia" | "breathlessness" | "persistent_vomiting" | "water_leaking" | "heavy_bleeding"
  | "baby_fits" | "weak_cry" | "baby_bleeding" | "cord_bleeding" | "many_pustules" | "eye_pus";
export type Service = "ifa_tablets" | "tt_injection" | "bp_check" | "weight_check"
  | "vaccine_given" | "fp_counselling" | "fp_service_done" | "referral_slip";
export type ClaimCode = "JSY_ANC" | "JSY_DELIVERY" | "HRP_VISIT" | "HRP_OUTCOME" | "HBNC" | "HBYC"
  | "FULL_IMMUNISATION" | "COMPLETE_IMMUNISATION" | "FP_REFERRAL" | "FP_ANTARA" | "FP_NSV";
export type ClaimStatus = "condition_pending" | "ready" | "awaiting_anm" | "approved" | "queried" | "paid";

/** One sentence of a story about herself, and the card shown while she says it (`stat`: a big number over the title). */
export interface AboutBeat { say: SpokenText; icon: string; title: SpokenText; line: SpokenText; stat?: string }

export interface SpokenText {
  text: string;
  speech: string;
}

interface Candidate {
  id: number;
  name: string;
  name_hi: string;
  category: Category;
}

export interface Household extends Candidate {
  aliases: string[];
  pregnancy_month: number | null;
  child_dob: string | null;
  phone_last4: string;
  summary_text?: string;
}

export interface HouseholdCard extends Household {
  husband_name: string | null;
  father_name: string | null;
  tola: string | null;
  landmark: string | null;
  age: number | null;
  summary_text: string;
}

export type Urgency = "danger" | "today" | "overdue" | "this_week";

export interface TodayItem {
  household_id: number;
  visit_id?: number; // the danger visit, on urgent homes
  name: string;
  name_hi: string;
  reason_text: string;
  reason_speech: string;
  priority: "red" | "due";
  kind: VisitType;
  urgency?: Urgency;
  why_text?: string;
  why_speech?: string;
  action_text?: string;
  due_by?: string;
  rupees_at_stake?: number;
  already_claimed?: boolean;
  done_today?: boolean;
  last_visit_date?: string | null;
}

export interface Today extends SpokenText {
  date: string;
  items: TodayItem[];
  progress?: { done: number; total: number };
}

export interface DraftFields {
  beneficiary_id: number | null;
  beneficiary_name: string | null;
  visit_type: VisitType | null;
  pregnancy_month: number | null;
  child_age_days: number | null;
  symptoms: Symptom[];
  services_given: Service[];
  referral_made: boolean;
  readings?: Readings;
  other?: string[];
}

export interface Readings {
  temp_f?: number; bp_sys?: number; bp_dia?: number; weight_kg?: number; hb?: number;
  mother_temp_f?: number; pads_per_day?: number; feeds_per_day?: number; urine_per_day?: number; rr?: number;
}

export interface Draft {
  draft_id: string | number;
  transcript: string;
  fields: DraftFields;
  candidates: Candidate[];
  missing: string[];
  low_confidence: string[];
  question: SpokenText | null;
  readback: SpokenText;
  source: "rules" | "llm";
}

export interface Visit extends Omit<DraftFields, "beneficiary_id" | "beneficiary_name" | "visit_type"> {
  id: number;
  household_id: number;
  visit_type: VisitType;
  transcript: string | null;
  visit_date: string;
  client_id: string | null;
  summary_text?: string;
  summary_speech?: string;
}

export interface Alert extends SpokenText {
  rule_id: string;
  household_id: number;
  created_at: string;
}

/** One visit of the NHM schedule (HBNC day or ANC contact), with its status and sourced checklist. */
export interface ScheduleEntry {
  kind: "HBNC" | "ANC";
  label: string;
  label_hi: string;
  window?: string;
  window_hi?: string;
  due_date: string;
  status: "done" | "due_today" | "upcoming" | "missed";
  late: boolean;
  visit_id: number | null;
  checklist: SpokenText[];
  source: string | null;
  summary_text?: string;
  summary_speech?: string;
}

/** Her age or pregnancy month, moved on with the calendar; `estimated` when it is projected from an older statement. */
export interface AgeEstimate extends SpokenText {
  kind: "pregnancy" | "child";
  estimated: boolean;
  last_said_text: string | null;
  months: number | null;
  days: number | null;
}

export interface HouseholdDetail {
  household: HouseholdCard;
  recent_visits: Visit[];
  open_claims: Line[];
  open_alerts: (Alert & {
    id: number;
    date: string;
    symptom_labels: (SpokenText & { code: Symptom })[];
  })[];
  next_due: TodayItem | null;
  schedule?: ScheduleEntry[];
}

export interface Line {
  id: number;
  visit_id: number;
  household_id: number;
  name: string;
  code: ClaimCode;
  amount: number;
  status: ClaimStatus;
  note: string | null;
  reply?: string | null;
  condition?: string | null;
  due_date?: string | null;
  payable_on?: string | null;
  reason_text?: string;
  reason_speech?: string;
  created_at: string;
}

/** One line of the ASHA's inbox: the supervisor approved a visit's claims, or asked a question. */
export interface NoticeItem {
  id: number;
  kind: "approved" | "query";
  visit_id: number;
  household_id: number;
  name: string;
  name_hi: string;
  visit_type: VisitType;
  line_ids: number[];
  amount: number;
  note: string | null;
  reply: string | null;
  created_at: string;
  read: boolean;
}
export interface NoticeFeed { unread: number; items: NoticeItem[] }

export interface ConfirmResult extends SpokenText {
  visit: Visit;
  alerts: Alert[];
  claim_lines: Line[];
  earned_total: number;
}

export interface HisaabData extends SpokenText {
  month: string;
  earned: number;
  approved: number;
  awaiting_anm: number;
  pending_followup_total: number;
  pending_followup: Line[];
  lines: Line[];
  routine_monthly: number;
  rate_version: string;
  stuck_text: string;
  stuck_speech: string;
}

export type ConversationScreen = "home" | "draft" | "result" | "hisaab" | "household";
export type Brain = "gemini" | "sarvam" | "rules";
export type ConversationAction =
  | { type: "show_draft"; draft: Draft }
  | { type: "confirmed"; result: ConfirmResult }
  | { type: "duplicate"; draft: Draft; existing_visit: Pick<Visit, "id" | "visit_date" | "visit_type"> }
  | { type: "disambiguate"; candidates: HouseholdCard[]; question: SpokenText }
  | { type: "show_today"; today: Today }
  | { type: "show_hisaab"; hisaab: HisaabData; focus?: "approvals" }
  | ({ type: "show_household" } & HouseholdDetail)
  | { type: "navigate"; to: "settings" | "back" }
  | { type: "household_added"; household: HouseholdCard }
  | { type: "cancelled" }
  | { type: "show_about"; topic: string; card: string; points: string[]; beats?: AboutBeat[] }
  | { type: "sleep" }
  | { type: "nod" };

export interface ConversationReply {
  session_id: string;
  reply: SpokenText;
  actions: ConversationAction[];
  expect_reply: boolean;
  brain: Brain;
  silent?: boolean;
}

export interface ClaimWithVisit extends Line {
  visit: Visit;
  alerts: Alert[];
  summary_text?: string;
}

export interface DangerRule extends SpokenText {
  id: string;
  applies_to: "pregnancy" | "newborn" | "postpartum";
  all_of: Symptom[];
  any_of: Symptom[];
  max_child_age_days: number | null;
  min_child_age_days?: number;
  /** The official document and page the rule comes from. */
  source?: string;
}

export interface RuleData {
  danger_rules: DangerRule[];
  rates: Record<ClaimCode, number>;
  rate_version: string;
  routine_monthly: number;
}

export interface QueuedVisit {
  client_id: string;
  household_id: number;
  visit_type: VisitType;
  symptoms: Symptom[];
  services_given: Service[];
  recorded_at: string;
  // A voice turn also keeps what she said; `audio` is re-transcribed by the server on sync.
  pregnancy_month?: number | null;
  child_age_days?: number | null;
  readings?: Readings;
  other?: string[];
  referral_made?: boolean;
  transcript?: string;
  audio?: Blob;
  // false: only the household was chosen; the server reads the rest from the recording.
  confirmed?: boolean;
  // Tagged when a per-item sync error (404/422/503) occurs so the visit stays preserved without blocking others.
  sync_error?: { status: number; message: string; at: string };
}

import type { KnownFace } from "./face-match";
import { apiUrl, isNativeApp } from "./api-base";
import { getEngineMode, isLocalOnlyMode } from "./engine";
import { clearLocalData, syncQueuedVisits, visitQueue } from "./offline";

async function base64(blob: Blob) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}

async function sendOfflineVisit(visit: QueuedVisit) {
  const { client_id, recorded_at, household_id, transcript = "", confirmed = true, audio, sync_error: _ignored, ...fields } = visit;
  const timeoutMs = audio?.size ? 25_000 : 15_000;
  return request<ConfirmResult>("/visits/offline", {
    client_id, recorded_at, confirmed, transcript, engine_mode: getEngineMode(),
    fields: { ...fields, beneficiary_id: household_id },
    ...(audio?.size ? { audio: await base64(audio), audio_type: audio.type || "audio/webm" } : {}),
  }, { timeoutMs });
}

let flushingRemaining = false;

async function syncVisit(visit: QueuedVisit) {
  try {
    return await sendOfflineVisit(visit);
  } catch (error) {
    const isPerItemFailure = error instanceof ApiError
      && (error.status === 400 || error.status === 404 || error.status === 422 || error.status === 503);
    if (isPerItemFailure) {
      await visitQueue.markError(visit.client_id, error.status, error.message);
      // One poison-pill visit (e.g. 404/422/503 pending transcription) must never block later healthy visits
      // (such as a danger alert) in the same offline queue.
      if (!flushingRemaining) {
        flushingRemaining = true;
        try {
          await syncQueuedVisits(sendOfflineVisit, {
            skipIds: new Set([visit.client_id]),
            onlyHealthy: true,
          });
        } finally {
          flushingRemaining = false;
        }
      }
    }
    throw error;
  }
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

const NATIVE_WS_KEY = "asha-didi:native-ws";
// Private demo village: `?demo=<name>` shares one village; otherwise a random id kept for a day in a cookie.
function demoWorkspace(): string {
  const clean = (value: string | null | undefined) => {
    const id = (value ?? "").trim().toLowerCase();
    return /^[a-z0-9-]{1,32}$/.test(id) ? id : null;
  };
  const named = clean(new URLSearchParams(location.search).get("demo"));
  // Remembered, so the bare address later opens the same village instead of a fresh private one.
  if (named) { document.cookie = `asha_ws=${named}; Max-Age=2592000; Path=/; SameSite=Lax`; return named; }
  const id = () => Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("");
  if (isNativeApp()) {
    // The demo phone is built with VITE_NATIVE_WS=finale so it shares the PC's village (?demo=finale), even after
    // its data is cleared. The public APK leaves it unset: each install keeps its own private village.
    const pinned = clean((import.meta as ImportMeta & { env?: Record<string, string | undefined> }).env?.VITE_NATIVE_WS);
    if (pinned) return pinned;
    try {
      const kept = clean(localStorage.getItem(NATIVE_WS_KEY)) ?? id();
      localStorage.setItem(NATIVE_WS_KEY, kept);
      return kept;
    } catch {
      return id();
    }
  }
  const saved = clean(document.cookie.match(/(?:^|;\s*)asha_ws=([^;]*)/)?.[1]);
  if (saved) return saved;
  const fresh = id();
  document.cookie = `asha_ws=${fresh}; Max-Age=86400; Path=/; SameSite=Lax`;
  return fresh;
}

export const workspaceId = demoWorkspace();

let serverAwake = false;
const WARM_TIMEOUT_MS = 15_000;
const COLD_START_TIMEOUT_MS = 28_000;
const COLD_RETRY_DELAY_MS = 1_000;

export function resetServerAwake(): void {
  serverAwake = false;
}

async function fetchOnce(path: string, body: object | undefined, timeoutMs: number, method?: string): Promise<Response> {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(apiUrl(`/api${path}`), {
      cache: "no-store",
      signal: controller.signal,
      headers: { "X-Demo-Workspace": workspaceId, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
      ...(method ? { method } : body === undefined ? {} : { method: "POST", body: JSON.stringify(body) }),
    });
  } catch {
    throw new ApiError(0, "network");
  } finally {
    window.clearTimeout(timeout);
  }
}

async function request<T>(path: string, body?: object, options: { timeoutMs?: number; method?: string } = {}): Promise<T> {
  // Always invoke fetch() even when navigator.onLine === false so the Service Worker can serve cached GET responses.
  const isOffline = typeof navigator !== "undefined" && navigator.onLine === false;
  const isColdGet = !serverAwake && !isOffline && body === undefined && !options.method;
  const timeoutMs = options.timeoutMs ?? (isColdGet ? COLD_START_TIMEOUT_MS : WARM_TIMEOUT_MS);
  const maxAttempts = isColdGet ? 2 : 1;
  let response: Response | undefined;
  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    try {
      response = await fetchOnce(path, body, timeoutMs, options.method);
      break;
    } catch (error) {
      if (attempt >= maxAttempts || (typeof navigator !== "undefined" && navigator.onLine === false)) throw error;
      await new Promise((resolve) => window.setTimeout(resolve, COLD_RETRY_DELAY_MS));
    }
  }
  if (!response) throw new ApiError(0, "network");
  serverAwake = true;
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new ApiError(response.status, payload.error ?? payload.detail?.error ?? "server");
  }
  return response.json();
}

export const api = {
  households: () => request<Household[]>("/households"),
  household: (id: number) => request<HouseholdDetail>(`/households/${id}`),
  /** The spoken line for an opened house, and a session in which her next words are about that house. */
  recap: (id: number) => request<{ session_id: string; reply: SpokenText }>(`/households/${id}/recap`, {}),
  today: () => request<Today>("/today"),
  /** True when the server answers within 2 s: the phone's own offline signal can stay stale after the screen sleeps. */
  reachable: () => request<{ ok: boolean }>(`/health?probe=${Date.now()}`, undefined, { timeoutMs: 2_000 })
    .then((health) => !!health.ok, () => false),
  converse: (session_id: string | null, transcript: string, screen: ConversationScreen, household_id?: number, guided?: boolean,
    turn_id?: string) => {
    if (isLocalOnlyMode()) return Promise.reject(new ApiError(0, "local-only"));
    return request<ConversationReply>("/converse", {
      session_id, transcript, screen, household_id, guided, engine_mode: getEngineMode(), turn_id,
    });
  },
  referral: (visitId: number) => request<Visit>(`/visits/${visitId}/referral`, {}),
  sync: syncVisit,
  rules: () => request<RuleData>("/rules"),
  hisaab: () => request<HisaabData>("/hisaab"),
  notices: () => request<NoticeFeed>("/notices"),
  readNotices: (ids: number[]) => request<{ unread: number }>("/notices/read", { ids }),
  replyClaim: (id: number, text: string) => request<Line>(`/claims/${id}/reply`, { text }),
  claims: () => request<{ lines: ClaimWithVisit[] }>("/anm/claims"),
  approve: (id: number) => request<Line>(`/anm/claims/${id}/approve`, {}),
  query: (id: number, note: string) => request<Line>(`/anm/claims/${id}/query`, { note }),
  faces: () => request<KnownFace[]>("/faces", undefined, { timeoutMs: 2_500 }),
  addFace: (face: KnownFace) => request<{ ok: boolean }>("/faces", face),
  renameFace: (role: string, old: string, name: string) => request<{ ok: boolean }>("/faces/rename", { role, old, name }),
  forgetFaces: () => request<{ ok: boolean }>("/faces", undefined, { method: "DELETE" }),
  resetWorkspace: () => request<{ ok: boolean }>("/workspace/reset", {}),
  deleteWorkspace: async () => {
    const result = await request<{ ok: boolean; deleted: boolean }>("/workspace", undefined, { method: "DELETE" });
    await clearLocalData();
    return result;
  },
  claimForm: (month?: string) => apiUrl(`/api/claim-form?ws=${workspaceId}${month ? `&month=${encodeURIComponent(month)}` : ""}`),
};
