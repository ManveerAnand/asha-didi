export type VisitType = "ANC" | "HBNC" | "IMMUNISATION" | "FP_REFERRAL" | "OTHER";
export type Category = "pregnant" | "newborn" | "child" | "eligible_couple";
export type Intent = "log_visit" | "today_list" | "hisaab" | "yes" | "no" | "unknown";
export type Symptom =
  | "swelling" | "headache" | "blurred_vision" | "bleeding" | "fits" | "high_fever"
  | "severe_abdominal_pain" | "reduced_fetal_movement" | "fever" | "not_feeding"
  | "fast_breathing" | "cold_body" | "jaundice" | "lethargy" | "umbilical_infection";
export type Service = "ifa_tablets" | "tt_injection" | "bp_check" | "weight_check"
  | "vaccine_given" | "fp_counselling" | "fp_service_done" | "referral_slip";
export type ClaimCode = "ANC_VISIT" | "HBNC_VISIT" | "IMMUNISATION" | "FP_REFERRAL";
export type ClaimStatus = "pending_followup" | "awaiting_anm" | "approved" | "queried";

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
}

export interface TodayItem {
  household_id: number;
  name: string;
  name_hi: string;
  reason_text: string;
  reason_speech: string;
  priority: "red" | "due";
  kind: Exclude<VisitType, "OTHER">;
}

export interface Today extends SpokenText {
  date: string;
  items: TodayItem[];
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

interface Visit extends Omit<DraftFields, "beneficiary_id" | "beneficiary_name" | "visit_type"> {
  id: number;
  household_id: number;
  visit_type: VisitType;
  transcript: string | null;
  visit_date: string;
  client_id: string | null;
}

export interface Alert extends SpokenText {
  rule_id: string;
  household_id: number;
  created_at: string;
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
}

export interface ClaimWithVisit extends Line {
  visit: Visit;
  alerts: Alert[];
}

export interface DangerRule extends SpokenText {
  id: string;
  applies_to: "pregnancy" | "newborn";
  all_of: Symptom[];
  any_of: Symptom[];
  max_child_age_days: number | null;
}

export interface RuleData {
  danger_rules: DangerRule[];
  rates: Record<ClaimCode, number>;
  sample: true;
}

export interface QueuedVisit {
  client_id: string;
  household_id: number;
  visit_type: VisitType;
  symptoms: Symptom[];
  services_given: Service[];
  recorded_at: string;
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, body?: object): Promise<T> {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 15_000);
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      cache: "no-store",
      signal: controller.signal,
      ...(body === undefined ? {} : {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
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
  today: () => request<Today>("/today"),
  intent: (transcript: string) => request<{ intent: Intent }>("/intent", { transcript }),
  draft: (transcript: string) => request<Draft>("/visits/draft", { transcript }),
  correct: (id: Draft["draft_id"], utterance: string) => request<Draft>(`/visits/draft/${id}/correct`, { utterance }),
  confirm: (id: Draft["draft_id"], force = false) => request<ConfirmResult>(`/visits/draft/${id}/confirm`, { force }),
  sync: (visit: QueuedVisit) => request<ConfirmResult>("/visits/sync", visit),
  rules: () => request<RuleData>("/rules"),
  hisaab: () => request<HisaabData>("/hisaab"),
  claims: () => request<{ lines: ClaimWithVisit[] }>("/anm/claims"),
  approve: (id: number) => request<Line>(`/anm/claims/${id}/approve`, {}),
  query: (id: number, note: string) => request<Line>(`/anm/claims/${id}/query`, { note }),
  claimForm: (month?: string) => month ? `/api/claim-form?month=${encodeURIComponent(month)}` : "/api/claim-form",
};
