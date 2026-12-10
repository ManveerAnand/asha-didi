// Live cards (research/design/proto-C.html): facts are born from the orb as chips, warnings re-sort to the top,
// they snap into one paper card at the readback, then an ink seal and a flight into today's visits.
import { useEffect, useState, type CSSProperties } from "react";
import type { DraftFields, TodayItem, Visit } from "./api";
import { readingTiles } from "./cards";
import { displayName, getActiveLang, otherLabelText, t } from "./i18n";
import "./live.css";
import { urgencyOf } from "./today";
import { Icon, serviceLabel, symptomLabel, visitTypeMeta, type IconName } from "./ui";

export type LivePhase = "orbit" | "card" | "sealed";
export type Fact = { key: string; kind: "name" | "warn" | "reading" | "done"; label: string; value?: string; detail?: string; risk?: "ok" | "watch" | "danger"; icon: IconName };

/** Everything the brain has heard so far, danger and warnings first. */
export function liveFacts(fields: Partial<DraftFields> | Visit, name: string): Fact[] {
  const visit = fields.visit_type ? visitTypeMeta(fields.visit_type) : null;
  const age = fields.visit_type === "ANC" && fields.pregnancy_month != null ? `${fields.pregnancy_month} ${t("draftMonthUnit")}`
    : fields.child_age_days != null ? `${fields.child_age_days} ${t("draftDayUnit")}` : "";
  const facts: Fact[] = [];
  for (const item of fields.symptoms ?? []) facts.push({ key: item, kind: "warn", label: symptomLabel(item), icon: "warning" });
  const head = name || visit?.label;
  if (head) facts.push({ key: "name", kind: "name", label: head, detail: [name && visit?.label, age].filter(Boolean).join(", "), icon: visit?.icon ?? "home" });
  for (const tile of readingTiles(fields.readings, fields.visit_type)) {
    facts.push({ key: tile.key, kind: "reading", label: t(tile.label), value: tile.value, risk: tile.risk, icon: "anc" });
  }
  for (const item of fields.services_given ?? []) facts.push({ key: item, kind: "done", label: serviceLabel(item), icon: "check" });
  for (const item of fields.other ?? []) facts.push({ key: item, kind: "done", label: otherLabelText(item, getActiveLang()), icon: "check" });
  const rank = (fact: Fact) => (fact.risk === "danger" ? 0 : fact.kind === "warn" ? 1 : fact.kind === "name" ? 2 : fact.kind === "reading" ? 3 : 4);
  return facts.sort((a, b) => rank(a) - rank(b));
}

// where the chips float before the readback, as % of the stage: centre first, then alternating sides
const ORBIT: [number, number][] = [[50, 12], [32, 30], [66, 47], [34, 64], [66, 80], [32, 93], [68, 20], [50, 56], [50, 38]];

/** A number that rolls into place, digit by digit. */
function Roll({ text }: { text: string }) {
  const [set, setSet] = useState(false);
  useEffect(() => { const frame = requestAnimationFrame(() => setSet(true)); return () => cancelAnimationFrame(frame); }, []);
  return <b className="roll" aria-label={text}>
    {[...text].map((char, i) => /\d/.test(char)
      ? <span key={i} className="roll-digit" aria-hidden="true">
        <span style={{ transform: `translateY(-${(set ? 10 + Number(char) : 0) * 1.2}em)`, transitionDelay: `${i * 120}ms` }}>
          {Array.from({ length: 20 }, (_, n) => <i key={n}>{n % 10}</i>)}
        </span>
      </span>
      : <span key={i} aria-hidden="true">{char}</span>)}
  </b>;
}

export function LiveCard({ facts, phase, date, visits, onLanded }: {
  facts: Fact[]; phase: LivePhase; date: string; visits: TodayItem[]; onLanded: () => void;
}) {
  const sealed = phase === "sealed";
  useEffect(() => {
    if (!sealed) return;
    navigator.vibrate?.(25);
    const timer = window.setTimeout(onLanded, 4_800);
    return () => window.clearTimeout(timer);
  }, [sealed]);

  const name = facts.find((fact) => fact.kind === "name");
  const others = visits.filter((item) => !item.done_today && displayName(item, getActiveLang()) !== name?.label).slice(0, 3);
  const summary = facts.filter((fact) => fact.kind !== "name").map((fact) => (fact.value ? `${fact.label} ${fact.value}` : fact.label)).join(", ");

  return <div className={`live live--${phase}`}>
    <div className="live-cluster">
      <div className="live-area" style={{ "--rows": facts.length } as CSSProperties}>
        <div className="live-paper"><h2>{date}</h2></div>
        {facts.map((fact, index) => {
          const [x, y] = ORBIT[index % ORBIT.length];
          return <div key={fact.key} className={`fact fact--${fact.kind}${fact.risk ? ` fact--${fact.risk}` : ""}`}
            style={{ "--x": `${x}%`, "--y": `${y}%`, "--i": index } as CSSProperties}>
            <div className="fact-face">
              <Icon name={fact.icon} size={22} />
              <span className="fact-words">{fact.label}{fact.detail && <small>{fact.detail}</small>}</span>
              {fact.value && <Roll key={fact.value} text={fact.value} />}
            </div>
          </div>;
        })}
        <div className="live-stamp" aria-hidden={!sealed}><Icon name="check" size={30} /><span>{t("liveStamp")}</span></div>
      </div>
    </div>
    {sealed && <section className="live-sheet" aria-label={t("liveVisits")}>
      <h2>{t("liveVisits")}</h2>
      <div className="live-visit live-visit--new"><Icon name="check" size={24} /><div><strong>{name?.label}</strong><small>{summary || name?.detail}</small></div></div>
      {others.map((item) => <div key={`${item.household_id}-${item.kind}`} className={`live-visit${urgencyOf(item) === "danger" ? " live-visit--danger" : ""}`}>
        <Icon name={urgencyOf(item) === "danger" ? "warning" : visitTypeMeta(item.kind).icon} size={24} />
        <div><strong>{displayName(item, getActiveLang())}</strong><small>{visitTypeMeta(item.kind).label}</small></div>
      </div>)}
    </section>}
  </div>;
}
