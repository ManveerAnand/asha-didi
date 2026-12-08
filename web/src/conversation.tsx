import type { ConversationAction, Household, HouseholdCard } from "./api";
import { displayName, formatHouseholdIdentity, getActiveLang, localizePlace, lookupHouseholdName, t } from "./i18n";
import { Icon, shortDate, visitTypeMeta } from "./ui";
import { Readback, Result } from "./visit";

export type ConversationPanel = Extract<ConversationAction, {
  type: "show_draft" | "confirmed" | "disambiguate" | "duplicate";
}>;

function CandidateCards({ panel, busy, onTurn }: {
  panel: Extract<ConversationPanel, { type: "disambiguate" }>; busy: boolean; onTurn: (text: string, householdId?: number) => void;
}) {
  const lang = getActiveLang();
  return <section className="stack">
    <h2>{t("disambiguateTitle")}</h2>
    {panel.candidates.map((candidate) => {
      const parent = candidate.husband_name || candidate.father_name;
      const details = [
        localizePlace(candidate.tola, lang),
        parent && t("householdHomeOf", { name: localizePlace(parent, lang) }),
      ].filter(Boolean).join(" · ");
      const landmark = localizePlace(candidate.landmark, lang);
      return <button type="button" key={candidate.id} className="sample-choice" disabled={busy} onClick={() => onTurn("", candidate.id)}>
        <Icon name="home" size={26} />
        <span>
          <strong>{displayName(candidate, lang)}</strong>
          <strong>{details || formatHouseholdIdentity(candidate as HouseholdCard, lang)}</strong>
          {landmark && <span>{landmark}</span>}
        </span>
        <Icon name="arrow" size={20} />
      </button>;
    })}
    <button type="button" className="button button--outline" disabled={busy} onClick={() => onTurn("cancel karo")}>
      {t("disambiguateCancel")}
    </button>
  </section>;
}

export function ConversationCards({ panels, households, expectReply, busy, reviewing, prompt, onTurn, onType, onEditField, onDone }: {
  panels: ConversationPanel[]; households: Household[]; expectReply: boolean; busy: boolean; reviewing: boolean; prompt: string;
  onTurn: (text: string, householdId?: number) => void; onType: () => void;
  onEditField?: (fieldHint: string) => void; onDone: () => void;
}) {
  const lang = getActiveLang();
  const picking = panels.some((panel) => panel.type === "disambiguate");
  if (!panels.length) return null;

  return <main className="stack conversation-cards">
    {panels.map((panel, index) => {
      switch (panel.type) {
        case "show_draft":
          if (picking && !panel.draft.fields.visit_type && !panel.draft.fields.symptoms.length
            && !panel.draft.fields.services_given.length) return null;
          return <section className="stack" aria-label={t("draftFallbackName")} key={`draft-${panel.draft.draft_id}`}>
            <Readback draft={panel.draft} households={households} review={!picking} onEditField={!picking ? onEditField : undefined} />
            {!picking && <>
              {panel.draft.missing.length > 0 && <p role="status">
                {(lang === "hi" ? panel.draft.question?.speech : panel.draft.question?.text) || prompt || t("draftMissingFallback")}
              </p>}
              <div className="answer-actions">
                <button type="button" className="button button--gold" data-tour="confirm"
                  disabled={busy || reviewing || !!panel.draft.missing.length || !!panel.draft.candidates.length}
                  onClick={() => onTurn("haan darj karo")}>
                  <Icon name="check" /> {t("draftConfirm")}
                </button>
                <button type="button" className="button button--outline" disabled={busy} onClick={onType}>
                  <Icon name="edit" /> {t("draftChange")}
                </button>
              </div>
              <button type="button" className="text-button cancel-turn" disabled={busy} onClick={() => onTurn("cancel karo")}>
                {t("draftCancel")}
              </button>
            </>}
          </section>;
        case "duplicate": {
          const dupName = lookupHouseholdName(panel.draft.fields.beneficiary_id, panel.draft.fields.beneficiary_name, households, lang)
            || t("duplicateFallbackName");
          return <section className="card duplicate-card stack" key={`duplicate-${panel.existing_visit.id}`} aria-labelledby="duplicate-title">
            <h2 id="duplicate-title">{t("duplicateTitle", { name: dupName })}</h2>
            <p>{visitTypeMeta(panel.existing_visit.visit_type).label} · <time dateTime={panel.existing_visit.visit_date}>{shortDate(panel.existing_visit.visit_date)}</time></p>
            <button type="button" className="button button--gold" disabled={busy} onClick={() => onTurn("pehli visit dekhein")}>
              {t("duplicateViewFirst")}
            </button>
            <button type="button" className="button button--outline" disabled={busy} onClick={() => onTurn("nayi visit darj karein")}>
              {t("duplicateSaveNew")}
            </button>
          </section>;
        }
        case "confirmed":
          return <Result key={`result-${panel.result.visit.id}`} result={panel.result} onDone={onDone}
            showDone={!expectReply && index === panels.length - 1} />;
        case "disambiguate":
          return <CandidateCards key="disambiguate" panel={panel} busy={busy} onTurn={onTurn} />;
      }
    })}
  </main>;
}
