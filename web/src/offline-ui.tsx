import { useEffect, useRef, useState, type FormEvent } from "react";
import type { OfflineDraft } from "./nlu/speech.ts";
import type { Draft, Household, QueuedVisit, RuleData, Service, Symptom, VisitType } from "./api";
import { displayName, displaySpoken, formatDateTime, getActiveLang, t } from "./i18n";
import { localVisitTime, offlineAlerts, visitId } from "./offline";
import { Icon, Notice, symptomGroups, symptomLabel, visitTypeList, visitTypeMeta } from "./ui";
import { AlertCard, Readback } from "./visit";

const categoryTypes: Record<Household["category"], VisitType> = {
  pregnant: "ANC", newborn: "HBNC", child: "IMMUNISATION", eligible_couple: "FP_REFERRAL",
};

export function OfflineChecklist({ households, cachedAt, rules, onSave, onSaveAudio, onRetry, onHouseholdChange, busy, initial }: {
  households: Household[]; cachedAt: string | null; rules: RuleData | null; onSave: (visit: QueuedVisit) => void;
  onRetry: () => void; onHouseholdChange: (name: string) => void; busy: boolean;
  initial?: Pick<QueuedVisit, "household_id" | "visit_type" | "symptoms" | "services_given">;
  onSaveAudio?: (household: Household) => void;
}) {
  const lang = getActiveLang();
  const [householdId, setHouseholdId] = useState(initial ? String(initial.household_id) : "");
  const [visitType, setVisitType] = useState<VisitType>(initial?.visit_type ?? "ANC");
  const [symptoms, setSymptoms] = useState<Symptom[]>(initial?.symptoms ?? []);
  const [fpDone, setFpDone] = useState(initial?.services_given.includes("fp_service_done") ?? false);
  const keptServices = initial && String(initial.household_id) === householdId && initial.visit_type === visitType
    ? initial.services_given.filter((service) => service !== "fp_service_done") : [];
  const [deviceError, setDeviceError] = useState(false);
  const offlineAlert = useRef<HTMLDivElement>(null);
  const household = households.find((item) => String(item.id) === householdId);
  const matching = rules && household ? offlineAlerts(rules.danger_rules, household, visitType, symptoms) : [];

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
    {!households.length ? <Notice onRetry={onRetry}>{t("offlineNeedInternetList")}</Notice> : <>
      <div className="offline-section">
        <label htmlFor="household">{t("offlineSavedListLabel")}</label>
        {cachedAt && <p className="offline-cached-at">{t("offlineUpdatedAt", { time: formatDateTime(cachedAt, lang) })}</p>}
        <select id="household" required value={householdId} onChange={(event) => {
          const id = event.target.value;
          setHouseholdId(id);
          setSymptoms([]);
          setFpDone(false);
          const selected = households.find((item) => String(item.id) === id);
          onHouseholdChange(selected ? displayName(selected, lang) : "");
          if (selected) chooseType(categoryTypes[selected.category]);
        }}>
          <option value="">{t("offlineSelectPlaceholder")}</option>
          {households.map((item) => <option key={item.id} value={item.id}>{displayName(item, lang)}</option>)}
        </select>
      </div>
      <fieldset className="offline-section">
        <legend>{t("offlineVisitTypeLegend")}</legend>
        <div className="pick-grid">{visitTypeList.map((type) => {
          const info = visitTypeMeta(type);
          return <button key={type} type="button"
            className="pick" aria-pressed={type === visitType} onClick={() => chooseType(type)}>
            <Icon name={info.icon} size={24} /> <span>{info.label}</span>
          </button>;
        })}</div>
      </fieldset>
      {symptomGroups[visitType] && <fieldset className="offline-section">
        <legend>{t("offlineSymptomsLegend")}</legend>
        <div className="symptom-options">{symptomGroups[visitType].map((item) => <label key={item} className="pick symptom-pick">
          <input type="checkbox" checked={symptoms.includes(item)} onChange={() =>
            setSymptoms((current) => current.includes(item) ? current.filter((symptom) => symptom !== item) : [...current, item])} />
          <span>{symptomLabel(item)}</span>
        </label>)}</div>
      </fieldset>}
      {visitType === "FP_REFERRAL" && <label className="pick select-service">
        <input type="checkbox" checked={fpDone} onChange={(event) => setFpDone(event.target.checked)} />
        <span>{t("offlineFpDone")}</span>
      </label>}
      {!rules && <Notice onRetry={onRetry}>{t("offlineNeedInternetRules")}</Notice>}
      {matching.length > 0 && <div ref={offlineAlert}><AlertCard alerts={matching} /></div>}
      {deviceError && <Notice>{t("offlineSaveFailed")}</Notice>}
      <div className="offline-save">
        <button type="submit" className="button button--gold" disabled={busy || !household}>
          <Icon name="check" /> {t("offlineSaveButton")}
        </button>
        {onSaveAudio && <button className="button button--outline" type="button" disabled={busy || !household}
          onClick={() => household && onSaveAudio(household)}>
          {t("offlineSaveAudioOnly")}
        </button>}
      </div>
    </>}
  </form>;
}

export function OfflineReview({ draft, households, transcript, listening, partial, busy, onYes, onChange, onMic }: {
  draft: OfflineDraft; households: Household[]; transcript: string; listening: boolean; partial: string; busy: boolean;
  onYes: () => void; onChange: () => void; onMic: () => void;
}) {
  const lang = getActiveLang();
  const shown = { draft_id: "offline", transcript, source: "rules", ...draft } as unknown as Draft;
  const ready = !draft.missing.length;
  return <div className="stack offline-review">
    <p className="offline-note" role="status"><Icon name="offline" size={19} /> {t("offlineReviewBanner")}</p>
    {ready ? <Readback draft={shown} households={households} review onEditField={() => onChange()} /> : <div className="card stack offline-ask-card">
      <p className="draft-question">{displaySpoken(draft.question, lang) || t("offlineAskMore")}</p>
      {draft.fields.beneficiary_name && <p>{displaySpoken(draft.readback, lang)}</p>}
    </div>}
    <p className="offline-heard" role="status">
      {listening ? t("offlineHeardListening", { text: partial }) : t("offlineHeardPrefix", { text: transcript })}
    </p>
    <div className="answer-actions">
      {ready && <button type="button" className="button button--gold" disabled={busy} onClick={onYes}>
        <Icon name="check" /> {t("draftConfirm")}
      </button>}
      <button type="button" className="button button--outline" disabled={busy} onClick={onChange}>
        {ready ? t("draftChange") : t("offlineFillManual")}
      </button>
    </div>
    <button type="button" className={`button button--ink${listening ? " button--listening" : ""}`} disabled={busy} aria-pressed={listening} onClick={onMic}>
      <Icon name="mic" /> {listening ? t("offlineStopMic") : ready ? t("offlineSayConfirm") : t("offlineSayAnswer")}
    </button>
  </div>;
}
