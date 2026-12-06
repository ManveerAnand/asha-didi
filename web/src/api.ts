export type VisitType = "ANC" | "HBNC" | "IMMUNISATION" | "FP_REFERRAL" | "OTHER";
export type Category = "pregnant" | "newborn" | "child" | "eligible_couple";
export type Symptom =
  | "swelling" | "headache" | "blurred_vision" | "bleeding" | "fits" | "high_fever"
  | "severe_abdominal_pain" | "reduced_fetal_movement" | "high_bp" | "fever" | "not_feeding"
  | "fast_breathing" | "cold_body" | "jaundice" | "lethargy" | "umbilical_infection"
  | "excess_pads" | "foul_discharge" | "maternal_fever" | "low_feeding" | "low_urine" | "very_low_weight" | "chest_indrawing";
export type Service = "ifa_tablets" | "tt_injection" | "bp_check" | "weight_check"
  | "vaccine_given" | "fp_counselling" | "fp_service_done" | "referral_slip";
export type ClaimCode = "JSY_ANC" | "JSY_DELIVERY" | "HRP_VISIT" | "HRP_OUTCOME" | "HBNC" | "HBYC"
  | "FULL_IMMUNISATION" | "COMPLETE_IMMUNISATION" | "FP_REFERRAL" | "FP_ANTARA" | "FP_NSV";
export type ClaimStatus = "condition_pending" | "ready" | "awaiting_anm" | "approved" | "queried" | "paid";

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
}

export interface Alert extends SpokenText {
  rule_id: string;
  household_id: number;
  created_at: string;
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
  condition?: string | null;
  due_date?: string | null;
  payable_on?: string | null;
  reason_text?: string;
  reason_speech?: string;
  created_at: string;
}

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
  | { type: "show_hisaab"; hisaab: HisaabData }
  | { type: "show_household"; household: HouseholdCard; recent_visits: Visit[]; open_claims: Line[] }
  | { type: "household_added"; household: HouseholdCard }
  | { type: "cancelled" };

export interface ConversationReply {
  session_id: string;
  reply: SpokenText;
  actions: ConversationAction[];
  expect_reply: boolean;
  brain: Brain;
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
}

async function base64(blob: Blob) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}

async function syncVisit(visit: QueuedVisit) {
  const { client_id, recorded_at, household_id, transcript = "", confirmed = true, audio, ...fields } = visit;
  return request<ConfirmResult>("/visits/offline", {
    client_id, recorded_at, confirmed, transcript,
    fields: { ...fields, beneficiary_id: household_id },
    ...(audio?.size ? { audio: await base64(audio), audio_type: audio.type || "audio/webm" } : {}),
  });
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

// Private demo village: `?demo=<name>` shares one village; otherwise a random id kept for a day in a cookie.
function demoWorkspace(): string {
  const clean = (value: string | null | undefined) => {
    const id = (value ?? "").trim().toLowerCase();
    return /^[a-z0-9-]{1,32}$/.test(id) ? id : null;
  };
  const named = clean(new URLSearchParams(location.search).get("demo"));
  if (named) return named;
  const saved = clean(document.cookie.match(/(?:^|;\s*)asha_ws=([^;]*)/)?.[1]);
  if (saved) return saved;
  const id = Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("");
  document.cookie = `asha_ws=${id}; Max-Age=86400; Path=/; SameSite=Lax`;
  return id;
}

export const workspaceId = demoWorkspace();

async function request<T>(path: string, body?: object): Promise<T> {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 15_000);
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      cache: "no-store",
      signal: controller.signal,
      headers: { "X-Demo-Workspace": workspaceId, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
      ...(body === undefined ? {} : { method: "POST", body: JSON.stringify(body) }),
    });
  } catch {
    throw new ApiError(0, "network");
  } finally {
    window.clearTimeout(timeout);
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new ApiError(response.status, payload.error ?? payload.detail?.error ?? "server");
  }
  return response.json();
}

export const api = {
  households: () => request<Household[]>("/households"),
  household: (id: number) => request<HouseholdDetail>(`/households/${id}`),
  today: () => request<Today>("/today"),
  converse: (session_id: string | null, transcript: string, screen: ConversationScreen, household_id?: number, guided?: boolean) =>
    request<ConversationReply>("/converse", { session_id, transcript, screen, household_id, guided }),
  referral: (visitId: number) => request<Visit>(`/visits/${visitId}/referral`, {}),
  sync: syncVisit,
  rules: () => request<RuleData>("/rules"),
  hisaab: () => request<HisaabData>("/hisaab"),
  claims: () => request<{ lines: ClaimWithVisit[] }>("/anm/claims"),
  approve: (id: number) => request<Line>(`/anm/claims/${id}/approve`, {}),
  query: (id: number, note: string) => request<Line>(`/anm/claims/${id}/query`, { note }),
  resetWorkspace: () => request<{ ok: boolean }>("/workspace/reset", {}),
  claimForm: (month?: string) => `/api/claim-form?ws=${workspaceId}${month ? `&month=${encodeURIComponent(month)}` : ""}`,
};
