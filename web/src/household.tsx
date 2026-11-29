import { useEffect, useState } from "react";
import { api, ApiError, type Category, type HouseholdCard, type HouseholdDetail } from "./api";
import { claimVisitType, Icon, money, Notice, SampleRate, shortDate, Status, visitTypeInfo } from "./ui";

const stages: Record<Category, string> = {
  pregnant: "Garbhvati", newborn: "Navjaat", child: "Bachcha", eligible_couple: "Parivar niyojan",
};

export function HouseholdScreen({ id, added, offline, busy, onStart }: {
  id: number; added: boolean; offline: boolean; busy: boolean; onStart: (household: HouseholdCard) => void;
}) {
  const [detail, setDetail] = useState<HouseholdDetail | null>(null);
  const [failure, setFailure] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setFailure("");
    void api.household(id).then((value) => {
      if (active) setDetail(value);
    }).catch((error) => {
      if (!active) return;
      setFailure(error instanceof ApiError && error.status === 404
        ? "Yeh ghar register mein nahi mila." : "Ghar ki jankari abhi nahi aa rahi.");
    });
    return () => { active = false; };
  }, [id, attempt]);

  const household = detail?.household;
  const due = detail?.next_due;
  const identification = household && [
    household.husband_name && `${household.husband_name} ji ki patni`,
    household.father_name && `Pita ${household.father_name} ji`,
    household.tola, household.landmark,
  ].filter(Boolean).join(" · ");

  return <main className="stack household-screen">
    <a className="household-back" href="#/" data-tour="household-back"><Icon name="back" size={20} /> Aaj ki visits</a>
    {failure && <Notice onRetry={() => setAttempt((value) => value + 1)}>{failure}</Notice>}
    {!detail && !failure && <p role="status">Ghar ki jankari aa rahi hai…</p>}
    {detail && household && <>
      <article className="card household-profile">
        {added && <p className="household-added" role="status"><Icon name="check" /> Ghar jud gaya</p>}
        <span className="tile-icon"><Icon name="home" size={29} /></span>
        <h1>{household.name}</h1>
        {identification && <p>{identification}</p>}
        <div className="tags">
          <span className="tag">{stages[household.category]}</span>
          {household.pregnancy_month !== null && <span className="tag">{household.pregnancy_month} mahine</span>}
          {household.child_dob && <span className="tag">Janm <time dateTime={household.child_dob}>{shortDate(household.child_dob)}</time></span>}
        </div>
      </article>
      {!!detail.open_alerts?.length && <section className="alert-card household-alert">
        <div className="alert-heading"><Icon name="warning" size={28} /><h2>Khatre ka sanket</h2></div>
        <ul>{detail.open_alerts.map((alert) => <li key={alert.id}>
          <time dateTime={alert.date}>{shortDate(alert.date)}</time>
          <p>{alert.text}</p>
        </li>)}</ul>
      </section>}
      <button className="button button--gold household-start" disabled={busy || offline} onClick={() => onStart(household)}>
        <Icon name="mic" size={26} /> Is ghar ki visit bolein
      </button>
      <section className="card household-history">
        <h2>Agli visit</h2>
        {due ? <div className="household-due">
          <Icon name={visitTypeInfo[due.kind].icon} />
          <div>
            <strong>{visitTypeInfo[due.kind].label}</strong>
            {due.due_by && <time dateTime={due.due_by}>{shortDate(due.due_by)}</time>}
            <p>{due.why_text || due.reason_text}</p>
          </div>
        </div> : <p>Abhi koi agli visit tay nahi hai.</p>}
      </section>
      <section className="card household-history">
        <h2>Pichhli visits</h2>
        {detail.recent_visits.length ? <ul className="household-items">
          {detail.recent_visits.slice(0, 3).map((visit) => <li key={visit.id}>
            <Icon name={visitTypeInfo[visit.visit_type].icon} />
            <div>
              <strong>{visitTypeInfo[visit.visit_type].label}</strong>
              <p><time dateTime={visit.visit_date}>{shortDate(visit.visit_date)}</time></p>
              {visit.summary_text && <p>{visit.summary_text}</p>}
            </div>
          </li>)}
        </ul> : <p>Ab tak koi visit darj nahi hai.</p>}
      </section>
      <section className="card household-history">
        <h2>Baaki claims</h2>
        {detail.open_claims.length ? <>
          <SampleRate />
          <ul className="household-items">
            {detail.open_claims.map((line) => <li key={line.id}>
              <div><strong>{visitTypeInfo[claimVisitType[line.code]].label}</strong><p><Status status={line.status} /></p></div>
              <strong className="line-amount">{money(line.amount)}</strong>
            </li>)}
          </ul>
        </> : <p>Koi claim baaki nahi hai.</p>}
      </section>
    </>}
  </main>;
}
