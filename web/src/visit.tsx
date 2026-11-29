import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { ConfirmResult, Draft, Household, QueuedVisit, RuleData, Service, SpokenText, Symptom, VisitType } from "./api";
import { localVisitTime, offlineAlerts, visitId } from "./offline";
import { Icon, money, Notice, SampleRate, serviceLabels, symptomGroups, symptomLabels, visitTypeInfo } from "./ui";

export function Sheet({ title, onClose, locked, short, children }: {
  title: string; onClose: () => void; locked?: boolean; short?: boolean; children: ReactNode;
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

  return <dialog className={short ? "sheet sheet--short" : "sheet"} ref={dialog} aria-labelledby="sheet-title"
    onCancel={(event) => { event.preventDefault(); if (!locked) onClose(); }}>
    <div className="sheet-header">
      <h2 id="sheet-title" ref={heading} tabIndex={-1}>{title}</h2>
      <button className="icon-button" type="button" onClick={onClose} disabled={locked} aria-label="Band karein">
        <Icon name="close" />
      </button>
    </div>
    <div className="sheet-body">{children}</div>
  </dialog>;
}

export function Waveform() {
  return <span className="waveform" aria-hidden="true">
    {[12, 21, 31, 17, 26, 14, 22].map((height, index) =>
      <i key={index} style={{ height, animationDelay: `${index * -130}ms` }} />)}
  </span>;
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
    <label htmlFor="visit-text">{correction ? "Badlav likhein" : "Visit ke baare mein likhein"}</label>
    <textarea id="visit-text" value={text} onChange={(event) => setText(event.target.value)} rows={2}
      placeholder={correction ? "Aath mahine" : "Lalita, chaar mahine, BP check kiya"} />
    <button className="button button--ink" disabled={disabled || !text.trim()}>Aage badhein <Icon name="arrow" /></button>
  </form>;
}

export function Readback({ draft, onSpeak }: { draft: Draft; onSpeak: () => void }) {
  const fields = draft.fields;
  const visitType = fields.visit_type ? visitTypeInfo[fields.visit_type] : null;
  const age = fields.visit_type === "ANC" ? fields.pregnancy_month : fields.child_age_days;
  const unit = fields.visit_type === "ANC" ? "mahine" : "din";
  const agePhrase = draft.readback.text.match(/(?:^|, )([^,]+?\s+\(\d+\)\s+(?:mahine|din))\b/)?.[1];

  return <article className="readback card">
    <div className="readback-top">
      <div className="tile-icon"><Icon name={visitType?.icon ?? "home"} size={29} /></div>
      <button className="icon-button" onClick={onSpeak} aria-label="Visit dobara sunein"><Icon name="speaker" /></button>
    </div>
    <h3 key={fields.beneficiary_name} className="changed-field">{fields.beneficiary_name ?? "Kiski visit?"}</h3>
    {visitType && <p key={fields.visit_type} className="changed-field readback-type">{visitType.label}</p>}
    {age !== null && <p className="changed-field visit-age" key={`${unit}-${age}`}>
      <strong aria-hidden="true">{age}</strong><span>{agePhrase ?? `${age} ${unit}`}</span>
    </p>}
    {fields.symptoms.length > 0 && <div className="detail-block">
      <h4>Lakshan</h4>
      <div className="tags">{fields.symptoms.map((item) => <span key={item} className="tag tag--symptom changed-field">{symptomLabels[item]}</span>)}</div>
    </div>}
    {fields.services_given.length > 0 && <div className="detail-block">
      <h4>Di gayi seva</h4>
      <div className="tags">{fields.services_given.map((item) => <span key={item} className="tag changed-field">{serviceLabels[item]}</span>)}</div>
    </div>}
  </article>;
}

export function AlertCard({ alerts, action }: { alerts: SpokenText[]; action?: ReactNode }) {
  return <section className="alert-card" role="alert">
    <div className="alert-heading"><Icon name="warning" size={32} /><h3>Khatre ka sanket</h3></div>
    <ul>{alerts.map((alert) => <li key={alert.text}>{alert.text}</li>)}</ul>
    {action}
  </section>;
}

function CountUp({ amount }: { amount: number }) {
  const [shown, setShown] = useState(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches ? amount : 0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const started = performance.now();
    let frame = requestAnimationFrame(function tick(now) {
      const progress = Math.min((now - started) / 700, 1);
      setShown(Math.round(amount * (1 - (1 - progress) ** 3)));
      if (progress < 1) frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  }, [amount]);
  return <strong className="result-amount" aria-label={money(amount)}><span aria-hidden="true">{money(shown)}</span></strong>;
}

export function Result({ result, onDone }: { result: ConfirmResult; onDone: () => void }) {
  const [referred, setReferred] = useState(result.visit.referral_made);
  const earned = result.claim_lines.filter((line) => line.status === "awaiting_anm" || line.status === "approved");
  const pending = result.claim_lines.filter((line) => line.status === "pending_followup");
  const total = [...earned, ...pending].reduce((sum, line) => sum + line.amount, 0);
  return <div className="stack">
    {result.alerts.length > 0 && <AlertCard alerts={result.alerts} action={
      <button className="button button--danger" onClick={() => setReferred(true)} disabled={referred}>
        <Icon name="check" />{referred ? "Referral kiya" : "Refer kar diya"}
      </button>
    } />}
    <article className="result-card card">
      <div className="tile-icon tile-icon--ok"><Icon name="check" size={30} /></div>
      <h3>{earned.length ? "Claim jud gaya" : pending.length ? "Follow-up baaki" : "Visit jud gayi"}</h3>
      {total > 0 && <div><CountUp amount={total} /> <SampleRate /></div>}
      {earned.length > 0 && <p>Is mahine ab tak <strong>{money(result.earned_total)}</strong> <SampleRate /></p>}
      {pending.length > 0 && <p>Seva hone par yeh rakam judegi.</p>}
    </article>
    <button className="button button--ink" onClick={onDone}><Icon name="home" /> Aaj par lautein</button>
  </div>;
}

const categoryTypes: Record<Household["category"], VisitType> = {
  pregnant: "ANC", newborn: "HBNC", child: "IMMUNISATION", eligible_couple: "FP_REFERRAL",
};

export function OfflineChecklist({ households, rules, onSave, onRetry, busy }: {
  households: Household[]; rules: RuleData | null; onSave: (visit: QueuedVisit) => void;
  onRetry: () => void; busy: boolean;
}) {
  const [householdId, setHouseholdId] = useState("");
  const [visitType, setVisitType] = useState<VisitType>("ANC");
  const [symptoms, setSymptoms] = useState<Symptom[]>([]);
  const [fpDone, setFpDone] = useState(false);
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
    const services: Service[] = fpDone ? ["fp_service_done"] : [];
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

  return <form className="stack" onSubmit={save}>
    <Notice><Icon name="offline" /> Internet band hai. Yahan visit likh sakti hain.</Notice>
    {!households.length ? <Notice onRetry={onRetry}>Gharon ki list ke liye ek baar internet chahiye.</Notice> : <>
      <div className="offline-section">
        <label htmlFor="household">Kiske ghar gayi?</label>
        <select id="household" required value={householdId} onChange={(event) => {
          const id = event.target.value;
          setHouseholdId(id);
          setSymptoms([]);
          setFpDone(false);
          const selected = households.find((item) => String(item.id) === id);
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
        <div className="pick-grid">{symptomGroups[visitType].map((item) => <button key={item} type="button"
          className="pick" aria-pressed={symptoms.includes(item)} onClick={() =>
            setSymptoms((current) => current.includes(item) ? current.filter((symptom) => symptom !== item) : [...current, item])}>
          <Icon name={symptoms.includes(item) ? "check" : "warning"} /> {symptomLabels[item]}
        </button>)}</div>
      </fieldset>}
      {visitType === "FP_REFERRAL" && <label className="pick select-service">
        <input type="checkbox" checked={fpDone} onChange={(event) => setFpDone(event.target.checked)} /> Parivar niyojan ki seva ho gayi
      </label>}
      {!rules && <Notice onRetry={onRetry}>Khatre ke sanket jaanchne ke liye ek baar internet chahiye.</Notice>}
      {matching.length > 0 && <div ref={offlineAlert}><AlertCard alerts={matching} /></div>}
      {deviceError && <Notice>Is phone mein visit save nahi ho pa rahi. Phir koshish karein.</Notice>}
      <button className="button button--gold" disabled={busy || !household}><Icon name="check" /> Phone mein save karein</button>
    </>}
  </form>;
}
