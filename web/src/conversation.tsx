import { useLayoutEffect, useRef } from "react";
import type { ConversationAction, ConversationTurn, HouseholdCard } from "./api";
import { claimVisitType, Icon, money, SampleRate, shortDate, Status, visitTypeInfo } from "./ui";
import { Readback, Result } from "./visit";

export type ConversationPanel = Extract<ConversationAction, {
  type: "show_draft" | "confirmed" | "disambiguate" | "show_household" | "household_added";
}>;

export function ConversationStrip({ turns }: { turns: ConversationTurn[] }) {
  const strip = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = strip.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [turns]);
  if (!turns.length) return null;
  return <section className="conversation-strip" ref={strip} role="log" aria-label="Pichhli baatcheet" tabIndex={0}>
    {turns.map((turn) => <div className="conversation-turn" key={turn.id}>
      <p className="bubble bubble--you"><strong>Aap</strong>{turn.transcript}</p>
      <p className="bubble bubble--didi"><strong>Didi</strong>{turn.reply}</p>
    </div>)}
  </section>;
}

function householdDetails(household: HouseholdCard) {
  return [
    [household.husband_name, household.husband_name && `${household.husband_name} ki patni`],
    [household.father_name, household.father_name && `${household.father_name} ki beti`],
    [household.tola, household.tola],
    [household.landmark, household.landmark],
  ].filter(([detail]) => detail && !household.summary_text?.toLowerCase().includes(detail.toLowerCase()))
    .map(([, label]) => label).join(" · ");
}

function CandidateCards({ panel, reply, busy, onTurn }: {
  panel: Extract<ConversationPanel, { type: "disambiguate" }>; reply?: string; busy: boolean; onTurn: (text: string) => void;
}) {
  return <section className="stack">
    <h2>Kis ghar ki baat hai?</h2>
    {panel.question.text !== reply && <p className="question">{panel.question.text}</p>}
    {panel.candidates.map((candidate) => {
      const details = householdDetails(candidate);
      return <button key={candidate.id} className="sample-choice" disabled={busy} onClick={() =>
        onTurn([candidate.name, candidate.summary_text, details].filter(Boolean).join(", "))}>
        <Icon name="home" size={27} />
        <span><strong>{candidate.name}</strong>{candidate.summary_text && <span>{candidate.summary_text}</span>}
          {details && <span>{details}</span>}</span>
        <Icon name="arrow" size={20} />
      </button>;
    })}
    <button className="button button--outline" disabled={busy} onClick={() => onTurn("cancel karo")}>Radd karein</button>
  </section>;
}

function HouseholdView({ panel }: { panel: Extract<ConversationPanel, { type: "show_household" | "household_added" }> }) {
  const household = panel.household;
  const details = householdDetails(household);
  return <section className="stack">
    {panel.type === "household_added" && <p className="household-added" role="status"><Icon name="check" /> Ghar jud gaya</p>}
    <article className="card household-profile">
      <span className="tile-icon"><Icon name="home" size={29} /></span>
      <h2>{household.name}</h2>
      {household.summary_text && <p>{household.summary_text}</p>}
      {details && <p>{details}</p>}
      {household.pregnancy_month !== null && <p>Garbh ka mahina <strong>{household.pregnancy_month}</strong></p>}
    </article>
    {panel.type === "show_household" && <>
      <section className="card household-history">
        <h2>Pichhli visits</h2>
        {panel.recent_visits.length ? <ul className="household-items">
          {panel.recent_visits.map((visit) => <li key={visit.id}>
            <Icon name={visitTypeInfo[visit.visit_type].icon} />
            <div><strong>{visitTypeInfo[visit.visit_type].label}</strong><p>{shortDate(visit.visit_date)}</p></div>
          </li>)}
        </ul> : <p>Ab tak koi visit darj nahi hai.</p>}
      </section>
      <section className="card household-history">
        <h2>Baaki claims</h2>
        {panel.open_claims.length ? <>
          <SampleRate />
          <ul className="household-items">
            {panel.open_claims.map((line) => <li key={line.id}>
              <div><strong>{visitTypeInfo[claimVisitType[line.code]].label}</strong><p><Status status={line.status} /></p></div>
              <strong className="line-amount">{money(line.amount)}</strong>
            </li>)}
          </ul>
        </> : <p>Koi claim baaki nahi hai.</p>}
      </section>
    </>}
  </section>;
}

export function ConversationCards({ panels, reply, expectReply, busy, onTurn, onType, onDone }: {
  panels: ConversationPanel[]; reply?: string; expectReply: boolean; busy: boolean;
  onTurn: (text: string) => void; onType: () => void; onDone: () => void;
}) {
  const picking = panels.some((panel) => panel.type === "disambiguate");
  if (!panels.length) return null;
  return <main className="stack conversation-cards">
    {panels.map((panel, index) => {
      switch (panel.type) {
        case "show_draft":
          if (picking && !panel.draft.fields.visit_type && !panel.draft.fields.symptoms.length
            && !panel.draft.fields.services_given.length) return null;
          return <section className="stack" key={`draft-${panel.draft.draft_id}`}>
            <h2>{picking ? "Visit ki jankari" : "Visit sahi hai?"}</h2>
            <Readback draft={panel.draft} />
            {!picking && panel.draft.question && <p className="question">{panel.draft.question.text}</p>}
            {!picking && <>
              <div className="answer-actions">
                <button className="button button--gold" disabled={busy || !!panel.draft.missing.length || !!panel.draft.candidates.length}
                  onClick={() => onTurn("haan")}><Icon name="check" /> Haan</button>
                <button className="button button--outline" disabled={busy} onClick={onType}><Icon name="edit" /> Badlo</button>
              </div>
              <button className="text-button cancel-turn" disabled={busy} onClick={() => onTurn("cancel karo")}>Visit radd karein</button>
            </>}
          </section>;
        case "confirmed":
          return <Result key={`result-${panel.result.visit.id}`} result={panel.result} onDone={onDone}
            showDone={!expectReply && index === panels.length - 1} />;
        case "disambiguate":
          return <CandidateCards key="disambiguate" panel={panel} reply={reply} busy={busy} onTurn={onTurn} />;
        case "show_household":
        case "household_added":
          return <HouseholdView key={`${panel.type}-${panel.household.id}`} panel={panel} />;
      }
    })}
  </main>;
}
