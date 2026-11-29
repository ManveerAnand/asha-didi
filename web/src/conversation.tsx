import type { ConversationAction, HouseholdCard } from "./api";
import { Icon, shortDate, visitTypeInfo } from "./ui";
import { Readback, Result } from "./visit";

export type ConversationPanel = Extract<ConversationAction, {
  type: "show_draft" | "confirmed" | "disambiguate" | "duplicate";
}>;

function householdDetails(household: HouseholdCard) {
  return [
    [household.husband_name, household.husband_name && `${household.husband_name} ki patni`],
    [household.father_name, household.father_name && `${household.father_name} ki beti`],
    [household.tola, household.tola],
    [household.landmark, household.landmark],
  ].filter(([detail]) => detail && !household.summary_text?.toLowerCase().includes(detail.toLowerCase()))
    .map(([, label]) => label).join(" · ");
}

function CandidateCards({ panel, busy, onTurn }: {
  panel: Extract<ConversationPanel, { type: "disambiguate" }>; busy: boolean; onTurn: (text: string, householdId?: number) => void;
}) {
  return <section className="stack">
    <h2>Ghar chunein</h2>
    {panel.candidates.map((candidate) => {
      const details = [candidate.tola, (candidate.husband_name || candidate.father_name) && `${candidate.husband_name || candidate.father_name} ji ka ghar`].filter(Boolean).join(" · ");
      return <button key={candidate.id} className="sample-choice" disabled={busy} onClick={() =>
        onTurn("", candidate.id)}>
        <Icon name="home" size={27} />
        <span><strong>{candidate.name}</strong><strong>{details || householdDetails(candidate)}</strong>
          {candidate.landmark && <span>{candidate.landmark}</span>}</span>
        <Icon name="arrow" size={20} />
      </button>;
    })}
    <button className="button button--outline" disabled={busy} onClick={() => onTurn("cancel karo")}>Radd karein</button>
  </section>;
}

export function ConversationCards({ panels, expectReply, busy, reviewing, prompt, onTurn, onType, onDone }: {
  panels: ConversationPanel[]; expectReply: boolean; busy: boolean; reviewing: boolean; prompt: string;
  onTurn: (text: string, householdId?: number) => void; onType: () => void; onDone: () => void;
}) {
  const picking = panels.some((panel) => panel.type === "disambiguate");
  if (!panels.length) return null;
  return <main className="stack conversation-cards">
    {panels.map((panel, index) => {
      switch (panel.type) {
        case "show_draft":
          if (picking && !panel.draft.fields.visit_type && !panel.draft.fields.symptoms.length
            && !panel.draft.fields.services_given.length) return null;
          return <section className="stack" aria-label="Visit ki jankari" key={`draft-${panel.draft.draft_id}`}>
            <Readback draft={panel.draft} review={!picking} />
            {!picking && <>
              {panel.draft.missing.length > 0 && <p role="status">{panel.draft.question?.text || prompt || "Baaki jankari boliye."}</p>}
              <div className="answer-actions">
                <button className="button button--gold" data-tour="confirm" disabled={busy || reviewing || !!panel.draft.missing.length || !!panel.draft.candidates.length}
                  onClick={() => onTurn("haan darj karo")}><Icon name="check" /> Haan, darj karein</button>
                <button className="button button--outline" disabled={busy} onClick={onType}><Icon name="edit" /> Badlein</button>
              </div>
              <button className="text-button cancel-turn" disabled={busy} onClick={() => onTurn("cancel karo")}>Visit radd karein</button>
            </>}
          </section>;
        case "duplicate":
          return <section className="card duplicate-card stack" key={`duplicate-${panel.existing_visit.id}`} aria-labelledby="duplicate-title">
            <h2 id="duplicate-title">Aaj {panel.draft.fields.beneficiary_name || "is ghar"} ki yeh visit pehle se darj hai.</h2>
            <p>{visitTypeInfo[panel.existing_visit.visit_type].label} · <time dateTime={panel.existing_visit.visit_date}>{shortDate(panel.existing_visit.visit_date)}</time></p>
            <button className="button button--gold" disabled={busy} onClick={() => onTurn("pehli visit dekhein")}>Pehli visit dekhein</button>
            <button className="button button--outline" disabled={busy} onClick={() => onTurn("nayi visit darj karein")}>Nayi visit darj karein</button>
          </section>;
        case "confirmed":
          return <Result key={`result-${panel.result.visit.id}`} result={panel.result} onDone={onDone}
            showDone={!expectReply && index === panels.length - 1} />;
        case "disambiguate":
          return <CandidateCards key="disambiguate" panel={panel} busy={busy} onTurn={onTurn} />;
      }
    })}
  </main>;
}
