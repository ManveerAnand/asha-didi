import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { OfflineDraft } from "./nlu/speech.ts";
import { api, type ConfirmResult, type Draft, type Household, type QueuedVisit, type Readings, type RuleData, type Service, type SpokenText, type Symptom, type VisitType } from "./api";
import { localVisitTime, offlineAlerts, visitId } from "./offline";
import { Icon, money, Notice, RateSource, serviceLabels, symptomGroups, symptomLabels, visitTypeInfo } from "./ui";

export function Sheet({ title, subtitle, onClose, locked, short, children }: {
  title: string; subtitle?: string; onClose: () => void; locked?: boolean; short?: boolean; children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);
  useEffect(() => {
    dialog.current?.scrollTo(0, 0);
    heading.current?.focus({ preventScroll: true });
  }, [title]);
  useEffect(() => {
    const element = dialog.current;
    const viewport = window.visualViewport;
    if (!short || !element || !viewport) return;
    const adjust = () => {
      const offset = viewport.scale > 1.01 ? 0 : Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop);
      element.style.setProperty("--keyboard-offset", `${offset}px`);
    };
    viewport.addEventListener("resize", adjust);
    viewport.addEventListener("scroll", adjust);
    adjust();
    return () => {
      viewport.removeEventListener("resize", adjust);
      viewport.removeEventListener("scroll", adjust);
      element.style.removeProperty("--keyboard-offset");
    };
  }, [short]);

  return <dialog className={short ? "sheet sheet--short" : "sheet"} ref={dialog} aria-labelledby="sheet-title"
    onCancel={(event) => { event.preventDefault(); if (!locked) onClose(); }}>
    <div className="sheet-header">
      <div><h2 id="sheet-title" ref={heading} tabIndex={-1}>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>
      <button className="icon-button" type="button" onClick={onClose} disabled={locked} aria-label="Band karein">
        <Icon name="close" />
      </button>
    </div>
    <div className="sheet-body">{children}</div>
  </dialog>;
}

export function TranscriptForm({ onSubmit, disabled, correction = false }: {
  onSubmit: (transcript: string) => void; disabled: boolean; correction?: boolean;
}) {
  const [text, setText] = useState("");
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (text.trim()) onSubmit(text.trim());
  }

  return <form className="transcript-form" onSubmit={submit}>
    <label htmlFor="visit-text">{correction ? "Badlav likhein" : "Visit ya sawaal likhein"}</label>
    <small id="visit-example">{correction ? "Jaise, aath mahine" : "Jaise, Lalita, BP check kiya"}</small>
    <textarea id="visit-text" aria-describedby="visit-example" value={text} onChange={(event) => setText(event.target.value)} rows={2} maxLength={3000} />
    <button className="button button--ink" disabled={disabled || !text.trim()}>{correction ? "Badlav dekhein" : "Jankari dekhein"} <Icon name="arrow" /></button>
  </form>;
}

export function Readback({ draft, review }: { draft: Draft; review: boolean }) {
  const fields = draft.fields;
  const visitType = fields.visit_type ? visitTypeInfo[fields.visit_type] : null;
  const age = fields.visit_type === "ANC" ? fields.pregnancy_month : fields.child_age_days;
  const unit = fields.visit_type === "ANC" ? "mahine" : "din";
  const agePhrase = draft.readback.text.match(/(?:^|, )([^,]+?)(?= ka bachcha| pregnant)/)?.[1];

  return <article className="readback card">
    {review && <p className="draft-question">Visit ki jankari sahi hai?</p>}
    <div className="readback-top">
      <div className="tile-icon"><Icon name={visitType?.icon ?? "home"} size={29} /></div>
    </div>
    <h2 key={fields.beneficiary_name} className="changed-field">{fields.beneficiary_name ?? "Visit ki jankari"}</h2>
    {visitType && <p key={fields.visit_type} className="changed-field readback-type">{visitType.label}</p>}
    {age !== null && <p className="changed-field visit-age" key={`${unit}-${age}`}>
      <span>{agePhrase ?? `${age} ${unit}`}</span>
    </p>}
    {fields.symptoms.length > 0 && <div className="detail-block">
      <h4>Lakshan</h4>
      <div className="tags">{fields.symptoms.map((item) => <span key={item} className="tag tag--symptom changed-field">{symptomLabels[item]}</span>)}</div>
    </div>}
    {readingTags(fields.readings).length > 0 && <div className="detail-block">
      <h4>Jaanch</h4>
      <div className="tags">{readingTags(fields.readings).map((item) => <span key={item} className="tag changed-field">{item}</span>)}</div>
    </div>}
    {(fields.other?.length ?? 0) > 0 && <div className="detail-block">
      <h4>Aur</h4>
      <div className="tags">{fields.other!.map((item) => <span key={item} className="tag changed-field">{otherLabels[item] ?? item}</span>)}</div>
    </div>}
    {fields.services_given.length > 0 && <div className="detail-block">
      <h4>Di gayi seva</h4>
      <div className="tags">{fields.services_given.map((item) => <span key={item} className="tag changed-field">{serviceLabels[item]}</span>)}</div>
    </div>}
    <p className="draft-unsaved">Abhi save nahi hui</p>
  </article>;
}

const otherLabels: Record<string, string> = {
  dizziness: "Chakkar", vomiting: "Ulti", diarrhoea: "Dast", cough: "Khansi", cold: "Sardi-zukaam",
  weakness: "Kamzori", anaemia: "Khoon ki kami", rash: "Daane", ors_given: "ORS diya", zinc_given: "Zinc di",
  delivered: "Delivery ho gayi", home_delivery: "Ghar par delivery", csection: "Operation se delivery",
};

function readingTags(r: Readings = {}): string[] {
  return [
    r.temp_f !== undefined && `Taapmaan ${r.temp_f}°F`,
    r.bp_sys !== undefined && `BP ${r.bp_sys}${r.bp_dia !== undefined ? `/${r.bp_dia}` : ""}`,
    r.weight_kg !== undefined && `Wajan ${r.weight_kg} kg`,
    r.hb !== undefined && `Hb ${r.hb}`,
    r.mother_temp_f !== undefined && `Maa ka taapmaan ${r.mother_temp_f}°F`,
    r.pads_per_day !== undefined && `Din mein ${r.pads_per_day} pad`,
    r.feeds_per_day !== undefined && `${r.feeds_per_day} baar doodh`,
    r.urine_per_day !== undefined && `${r.urine_per_day} baar peshab`,
    r.rr !== undefined && `Saans ${r.rr}/min`,
  ].filter((tag): tag is string => !!tag);
}

export function AlertCard({ alerts, action, title = "Khatre ka sanket" }: { alerts: SpokenText[]; action?: ReactNode; title?: string }) {
  return <section className="alert-card" role="alert">
    <div className="alert-heading"><Icon name="warning" size={32} /><h3>{title}</h3></div>
    <ul>{alerts.map((alert) => <li key={alert.text}>{alert.text}</li>)}</ul>
    {action}
  </section>;
}

export function Result({ result, onDone, showDone = true }: { result: ConfirmResult; onDone: () => void; showDone?: boolean }) {
  const [referred, setReferred] = useState(result.visit.referral_made);
  const [saving, setSaving] = useState(false);
  const [referralError, setReferralError] = useState(false);
  async function recordReferral() {
    setSaving(true);
    setReferralError(false);
    try {
      const visit = await api.referral(result.visit.id);
      if (!visit.referral_made) throw new Error("Referral was not recorded");
      setReferred(true);
    } catch {
      setReferralError(true);
    } finally {
      setSaving(false);
    }
  }
  const earned = result.claim_lines.filter((line) => line.status === "awaiting_anm" || line.status === "approved");
  const pending = result.claim_lines.filter((line) => line.status === "condition_pending" || line.status === "ready");
  const total = [...earned, ...pending].reduce((sum, line) => sum + line.amount, 0);
  return <div className="stack">
    {result.alerts.length > 0 && <AlertCard title="Referral darj karein" alerts={result.alerts} action={
      referred ? <p className="referral-status" role="status"><Icon name="check" /> Referral darj ho gaya</p> : <>
        <button className="button button--danger" onClick={() => void recordReferral()} disabled={saving}>
          {saving ? "Darj kar rahe hain…" : "Maine refer kar diya"}
        </button>
        {referralError && <p className="referral-status" role="status">Referral darj nahi hui. Dobara koshish karein.</p>}
      </>
    } />}
    <article className="result-card card" data-tour="claim">
      <div className="tile-icon tile-icon--ok"><Icon name="check" size={30} /></div>
      <h3>{earned.length ? "Claim jud gaya" : pending.length ? "Shart baaki" : "Visit jud gayi"}</h3>
      {total > 0 && <strong className="result-amount">{money(total)}</strong>}
      <RateSource />
      {earned.some((line) => line.status === "awaiting_anm") && <p>ANM ki manzoori baaki</p>}
      {earned.length > 0 && <p>Is mahine ke claims <strong>{money(result.earned_total)}</strong> <RateSource /></p>}
      {pending.length > 0 && <p>Shart poori hone par yeh rakam judegi.</p>}
    </article>
    {showDone && <button className="button button--ink" onClick={onDone}><Icon name="home" /> Aaj par lautein</button>}
  </div>;
}

const categoryTypes: Record<Household["category"], VisitType> = {
  pregnant: "ANC", newborn: "HBNC", child: "IMMUNISATION", eligible_couple: "FP_REFERRAL",
};

export function OfflineChecklist({ households, cachedAt, rules, onSave, onSaveAudio, onRetry, onHouseholdChange, busy, initial }: {
  households: Household[]; cachedAt: string | null; rules: RuleData | null; onSave: (visit: QueuedVisit) => void;
  onRetry: () => void; onHouseholdChange: (name: string) => void; busy: boolean;
  /** Prefill from an offline voice turn. */
  initial?: Pick<QueuedVisit, "household_id" | "visit_type" | "symptoms" | "services_given">;
  /** Shown when a recording is waiting: save with only the household, the server reads the rest. */
  onSaveAudio?: (household: Household) => void;
}) {
  const [householdId, setHouseholdId] = useState(initial ? String(initial.household_id) : "");
  const [visitType, setVisitType] = useState<VisitType>(initial?.visit_type ?? "ANC");
  const [symptoms, setSymptoms] = useState<Symptom[]>(initial?.symptoms ?? []);
  const [fpDone, setFpDone] = useState(initial?.services_given.includes("fp_service_done") ?? false);
  // Services heard by voice that this form has no box for are kept as said.
  const keptServices = initial && String(initial.household_id) === householdId && initial.visit_type === visitType
    ? initial.services_given.filter((service) => service !== "fp_service_done") : [];
  const [deviceError, setDeviceError] = useState(false);
  const offlineAlert = useRef<HTMLDivElement>(null);
  const household = households.find((item) => String(item.id) === householdId);
  const matching = rules && household ? offlineAlerts(rules.danger_rules, household, visitType, symptoms) : [];
  const types = Object.entries(visitTypeInfo) as [VisitType, (typeof visitTypeInfo)[VisitType]][];

  useEffect(() => {
    if (matching.length) offlineAlert.current?.scrollIntoView({ block: "nearest" });
  }, [matching.length]);

  function chooseType(type: VisitType) {
    if (type === visitType) return;
    setVisitType(type);
    setSymptoms([]);
    setFpDone(false);
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!household) return;
    const services: Service[] = [...keptServices, ...(fpDone ? ["fp_service_done" as const] : [])];
    try {
      setDeviceError(false);
      onSave({
        client_id: visitId(), household_id: household.id, visit_type: visitType,
        symptoms, services_given: services, recorded_at: localVisitTime(new Date()),
      });
    } catch {
      setDeviceError(true);
    }
  }

  return <form className="stack offline-checklist" onSubmit={save}>
    {!households.length ? <Notice onRetry={onRetry}>Gharon ki list ke liye ek baar internet chahiye.</Notice> : <>
      <div className="offline-section">
        <label htmlFor="household">Pichhli list</label>
        {cachedAt && <p>Aakhri update {new Date(cachedAt).toLocaleString("en-IN")}</p>}
        <select id="household" required value={householdId} onChange={(event) => {
          const id = event.target.value;
          setHouseholdId(id);
          setSymptoms([]);
          setFpDone(false);
          const selected = households.find((item) => String(item.id) === id);
          onHouseholdChange(selected?.name ?? "");
          if (selected) chooseType(categoryTypes[selected.category]);
        }}>
          <option value="">Naam chunein</option>
          {households.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </div>
      <fieldset className="offline-section">
        <legend>Kis tarah ki visit?</legend>
        <div className="pick-grid">{types.map(([type, info]) => <button key={type} type="button"
          className="pick" aria-pressed={type === visitType} onClick={() => chooseType(type)}>
          <Icon name={info.icon} size={28} /> {info.label}
        </button>)}</div>
      </fieldset>
      {symptomGroups[visitType] && <fieldset className="offline-section">
        <legend>Kya lakshan dikhe?</legend>
        <div className="symptom-options">{symptomGroups[visitType].map((item) => <label key={item} className="pick symptom-pick">
          <input type="checkbox" checked={symptoms.includes(item)} onChange={() =>
            setSymptoms((current) => current.includes(item) ? current.filter((symptom) => symptom !== item) : [...current, item])} />
          {symptomLabels[item]}
        </label>)}</div>
      </fieldset>}
      {visitType === "FP_REFERRAL" && <label className="pick select-service">
        <input type="checkbox" checked={fpDone} onChange={(event) => setFpDone(event.target.checked)} /> Parivar niyojan ki seva ho gayi
      </label>}
      {!rules && <Notice onRetry={onRetry}>Khatre ke sanket jaanchne ke liye ek baar internet chahiye.</Notice>}
      {matching.length > 0 && <div ref={offlineAlert}><AlertCard alerts={matching} /></div>}
      {deviceError && <Notice>Is phone mein visit save nahi ho pa rahi. Phir koshish karein.</Notice>}
      <div className="offline-save">
        <button className="button button--gold" disabled={busy || !household}><Icon name="check" /> Phone mein save karein</button>
        {onSaveAudio && <button className="button button--outline" type="button" disabled={busy || !household}
          onClick={() => household && onSaveAudio(household)}>Sirf ghar chuna · baaki awaaz se net aane par</button>}
      </div>
    </>}
  </form>;
}

/** An offline voice turn: what Didi understood, read back, and confirmed by voice or tap before it is queued. */
export function OfflineReview({ draft, transcript, listening, partial, busy, onYes, onChange, onMic }: {
  draft: OfflineDraft; transcript: string; listening: boolean; partial: string; busy: boolean;
  onYes: () => void; onChange: () => void; onMic: () => void;
}) {
  const shown = { draft_id: "offline", transcript, source: "rules", ...draft } as unknown as Draft;
  const ready = !draft.missing.length;
  return <div className="stack offline-review">
    <p className="offline-note" role="status"><Icon name="offline" size={19} /> Net nahi hai · phone mein likhungi, net aate hi bhejungi</p>
    {ready ? <Readback draft={shown} review /> : <div className="card stack">
      <p className="draft-question">{draft.question?.text ?? "Thoda aur bataiye"}</p>
      {draft.fields.beneficiary_name && <p>{draft.readback.text}</p>}
    </div>}
    <p className="offline-heard" role="status">{listening ? `Sun rahi hoon… ${partial}` : `Aapne kaha: ${transcript}`}</p>
    <div className="answer-actions">
      {ready && <button className="button button--gold" disabled={busy} onClick={onYes}><Icon name="check" /> Haan, likh do</button>}
      <button className="button button--outline" disabled={busy} onClick={onChange}>{ready ? "Badlo" : "Haath se bharein"}</button>
    </div>
    <button className={`button button--ink${listening ? " button--listening" : ""}`} disabled={busy} aria-pressed={listening} onClick={onMic}>
      <Icon name="mic" /> {listening ? "Rokein" : ready ? "Boliye: haan likh do" : "Jawab boliye"}
    </button>
  </div>;
}
