// Live cards, ported from research/design/proto-C.html: facts are born from the orb as chips on threads, drift and
// re-sort (warnings first), snap into one paper card at the readback, then an ink seal and a flight into today's visits.
import { useEffect, useRef, useState, type CSSProperties } from "react";
import type { DraftFields, TodayItem, Visit } from "./api";
import "./born.css";
import { readingTiles, riskWords } from "./cards";
import { displayName, getActiveLang, otherLabelText, t } from "./i18n";
import "./live.css";
import { urgencyOf } from "./today";
import { Icon, money, serviceLabel, symptomLabel, useCountUp, visitTypeMeta, type IconName } from "./ui";

export type LivePhase = "orbit" | "card" | "sealed";
export type Fact = { key: string; kind: "name" | "age" | "warn" | "reading" | "done" | "money"; label: string; value?: string; detail?: string; risk?: "ok" | "watch" | "danger"; icon: IconName };

/** Everything the brain has heard so far, danger and warnings first. */
export function liveFacts(fields: Partial<DraftFields> | Visit, name: string): Fact[] {
  const visit = fields.visit_type ? visitTypeMeta(fields.visit_type) : null;
  const age = fields.visit_type === "ANC" && fields.pregnancy_month != null ? `${fields.pregnancy_month} ${t("draftMonthUnit")}`
    : fields.child_age_days != null ? `${fields.child_age_days} ${t("draftDayUnit")}` : "";
  const facts: Fact[] = [];
  for (const item of fields.symptoms ?? []) facts.push({ key: item, kind: "warn", label: symptomLabel(item), icon: "warning" });
  const head = name || visit?.label;
  if (head) facts.push({ key: "name", kind: "name", label: head, detail: name ? visit?.label : "", icon: visit?.icon ?? "home" });
  if (head && age) facts.push({ key: "age", kind: "age", label: age, icon: "check" });
  for (const tile of readingTiles(fields.readings, fields.visit_type)) {
    facts.push({ key: tile.key, kind: "reading", label: t(tile.label), value: tile.value, risk: tile.risk, icon: "anc" });
  }
  for (const item of fields.services_given ?? []) facts.push({ key: item, kind: "done", label: serviceLabel(item), icon: "check" });
  for (const item of fields.other ?? []) facts.push({ key: item, kind: "done", label: otherLabelText(item, getActiveLang()), icon: "check" });
  const rank = (fact: Fact) => (fact.risk === "danger" ? 0 : { warn: 1, name: 2, age: 3, reading: 4, done: 5, money: 6 }[fact.kind]);
  return facts.sort((a, b) => rank(a) - rank(b));
}

// card rows: the age pill shares the name's row
const ROW = { name: 66, age: 0, warn: 62, reading: 74, done: 46, money: 62 };
const GAP = 8;

function cardRows(facts: Fact[]) {
  let top = 40;
  const centres = facts.map(() => 0);
  // as in proto-C: in orbit warnings lead, on the card the name heads it and they follow
  for (const fact of [...facts].sort((a, b) => Number(b.kind === "name") - Number(a.kind === "name"))) {
    if (!ROW[fact.kind]) continue;
    centres[facts.indexOf(fact)] = top + ROW[fact.kind] / 2;
    top += ROW[fact.kind] + GAP;
  }
  const name = centres[facts.findIndex((fact) => fact.kind === "name")];
  return { centres: centres.map((centre) => centre || name), height: top + 4 };
}

/** Where the chips float, so that no thread has to cross another chip: one column beside the orb, centred on it
 * (PC), or alternating left and right of a middle channel under it (phone). */
function orbitPlaces(chips: (HTMLElement | null)[], orb: { x: number; y: number }, width: number, height: number) {
  const beside = orb.x < 0;
  const gap = beside ? 22 : 12;
  const heights = chips.map((chip) => chip?.offsetHeight ?? 0);
  const total = heights.reduce((sum, h) => sum + h + gap, -gap);
  let top = beside ? Math.max(4, Math.min(height - total - 4, orb.y - total / 2)) : 16;
  return chips.map((chip, i) => {
    const half = (chip?.offsetWidth ?? 0) / 2;
    const y = top + heights[i] / 2;
    top += heights[i] + gap;
    // the column bows away from the orb: middle chips sit farther out than the ends
    const bow = chips.length > 1 ? 1 - Math.abs((2 * i) / (chips.length - 1) - 1) : 0;
    return { x: beside ? 40 + 60 * bow + half : width / 2 + (i % 2 ? 1 : -1) * (16 + half), y };
  });
}

type Body = { x: number; y: number; s: number; vx: number; vy: number; vs: number; at: number };

/** proto-C's spring: each chip is thrown out of the orb, drifts in orbit, and settles into its row. */
function useFlight(area: React.RefObject<HTMLDivElement>, facts: Fact[], centres: number[], carded: boolean, from_: string, linger: number) {
  const latest = useRef({ facts, centres, carded });
  latest.current = { facts, centres, carded };
  useEffect(() => {
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const bodies = new Map<string, Body>();
    let frame = 0, last = performance.now(), snappedAt = 0, born = 0;
    const tick = (now: number) => {
      const box = area.current;
      if (!box) return; // a frame can land between unmount and cleanup
      const { facts, centres, carded } = latest.current;
      const dt = Math.min(0.05, (now - last) / 1000), time = now / 1000;
      last = now;
      snappedAt = carded ? snappedAt || now : 0;
      const rect = box.getBoundingClientRect();
      const orb = document.querySelector(from_)?.getBoundingClientRect();
      const from = orb ? { x: orb.x + orb.width / 2 - rect.x, y: orb.y + orb.height / 2 - rect.y } : { x: rect.width / 2, y: -90 };
      const width = box.clientWidth, height = box.clientHeight;
      const places = orbitPlaces(facts.map((fact) => box.querySelector<HTMLElement>(`[data-key="${CSS.escape(fact.key)}"] > .fact-chip`)), from, width, height);
      facts.forEach((fact, i) => {
        const node = box.querySelector<HTMLElement>(`[data-key="${CSS.escape(fact.key)}"]`);
        if (!node) return;
        let body = bodies.get(fact.key);
        if (!body) {
          born = Math.max(now, born + 150);
          body = { x: from.x, y: from.y, s: 0.2, vx: 0, vy: 0, vs: 0, at: born };
          bodies.set(fact.key, body);
        }
        const here = still || now >= body.at;
        node.classList.toggle("is-born", here);
        if (!here) return;
        // a chip born onto a finished card may hover over its own empty row before it joins
        const late = linger > 0 && body.at > snappedAt;
        const snapped = carded && (still || (now - snappedAt > 120 + i * 90 && (!late || now - body.at > linger)));
        node.classList.toggle("is-snapped", snapped);
        const chip = node.firstElementChild as HTMLElement;
        const target = snapped ? { x: fact.kind === "age" ? width - 24 - chip.offsetWidth / 2 : width / 2, y: centres[i] }
          : carded && late ? { x: width / 2, y: centres[i] } : places[i];
        for (const [p, v, to] of [["x", "vx", target.x], ["y", "vy", target.y], ["s", "vs", 1]] as const) {
          if (still) { body[p] = to; continue; }
          body[v] += ((to - body[p]) * 70 - body[v] * 14) * dt;
          body[p] += body[v] * dt;
        }
        const drift = still || carded ? 0 : 1;
        const x = body.x + Math.sin(time * 0.7 + i * 1.7) * 6 * drift;
        const y = body.y + Math.cos(time * 0.9 + i * 2.3) * 8 * drift;
        node.style.transform = `translate(${x}px,${y}px) scale(${body.s})`;
      });
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, []);
}

/** A number that rolls into place, digit by digit. */
function Roll({ text }: { text: string }) {
  const [set, setSet] = useState(false);
  useEffect(() => { const frame = requestAnimationFrame(() => setSet(true)); return () => cancelAnimationFrame(frame); }, []);
  return <b className="roll" aria-label={text}>
    {[...text].map((char, i) => /\d/.test(char)
      ? <span key={i} className="roll-digit" aria-hidden="true">
        <span style={{ transform: `translateY(-${(set ? 10 + Number(char) : 0) * 1.2}em)`, transitionDelay: `${350 + i * 110}ms` }}>
          {Array.from({ length: 20 }, (_, n) => <i key={n}>{n % 10}</i>)}
        </span>
      </span>
      : <span key={i} aria-hidden="true">{char}</span>)}
  </b>;
}

const tone = (fact: Fact) => (fact.kind === "age" ? " is-age" : fact.kind === "money" ? " is-money" : fact.kind === "warn" ? (fact.risk === "danger" ? " is-danger" : " is-warn") : fact.kind === "reading" ? ` is-reading${fact.risk ? ` is-${fact.risk}` : ""}` : "");
const tick = <span className="tick"><Icon name="check" size={15} /></span>;
function Amount({ value }: { value: number }) {
  return <b className="num">{money(useCountUp(value, 1_400))}</b>;
}

function Chip({ fact, hidden }: { fact: Fact; hidden: boolean }) {
  return <div className={`fact-chip${tone(fact)}`} aria-hidden={hidden}>
    {fact.kind === "reading" ? <><small>{fact.label}</small><Roll key={fact.value} text={fact.value!} />{fact.risk && <em>{t(riskWords[fact.risk])}</em>}</>
      : fact.kind === "money" ? <><small>{fact.label}</small><Amount value={Number(fact.value)} /></>
        : <>
          {fact.kind === "done" ? tick : fact.kind !== "age" && <Icon name={fact.icon} size={21} />}
          <span className={fact.kind === "name" ? "write" : undefined}>{fact.label}{fact.kind === "warn" && fact.detail && <small>{fact.detail}</small>}</span>
        </>}
  </div>;
}

function Row({ fact, hidden, aged }: { fact: Fact; hidden: boolean; aged: boolean }) {
  return <div className={`fact-row${tone(fact)}${fact.kind === "name" && aged ? " fact-row--aged" : ""}`} aria-hidden={hidden}>
    {fact.kind === "name" ? <><span className="fact-ic"><Icon name={fact.icon} size={24} /></span><span><strong>{fact.label}</strong>{fact.detail && <small>{fact.detail}</small>}</span></>
      : fact.kind === "warn" ? <><Icon name="warning" size={28} /><span><strong>{fact.label}</strong><small>{fact.detail ?? t("liveWarnHint")}</small></span></>
        : fact.kind === "reading" ? <><small>{fact.label}</small><b>{fact.value}</b>{fact.risk ? <em>{t(riskWords[fact.risk])}</em> : <em />}</>
          : fact.kind === "done" ? <>{tick}<span>{fact.label}</span></>
          : fact.kind === "money" ? <><span>{fact.label}</span><b className="num">{money(Number(fact.value))}</b></> : <span>{fact.label}</span>}
  </div>;
}

export function LiveCard({ facts, phase, date, visits, onLanded, orb = ".stage-orb", linger = 0 }: {
  facts: Fact[]; phase: LivePhase; date: string; visits: TodayItem[]; onLanded: () => void;
  /** Where the chips are born from, and how long a late one hovers before joining the card. */
  orb?: string; linger?: number;
}) {
  const sealed = phase === "sealed";
  const carded = phase !== "orbit";
  useEffect(() => {
    if (!sealed) return;
    navigator.vibrate?.(25);
    const timer = window.setTimeout(onLanded, 4_800);
    return () => window.clearTimeout(timer);
  }, [sealed]);

  const area = useRef<HTMLDivElement>(null);
  const { centres, height } = cardRows(facts);
  useFlight(area, facts, centres, carded, orb, linger);
  // Re-sorting only moves chips: DOM order stays first-heard, so their entrance animations never replay.
  const heard = useRef<string[]>([]);
  for (const fact of facts) if (!heard.current.includes(fact.key)) heard.current.push(fact.key);
  const inOrder = [...facts].sort((a, b) => heard.current.indexOf(a.key) - heard.current.indexOf(b.key));

  const name = facts.find((fact) => fact.kind === "name");
  const age = facts.find((fact) => fact.kind === "age");
  const warn = facts.find((fact) => fact.kind === "warn");
  const others = visits.filter((item) => !item.done_today && displayName(item, getActiveLang()) !== name?.label).slice(0, 3);
  const summary = facts.filter((fact) => fact.kind === "reading" || fact.kind === "done").map((fact) => (fact.value ? `${fact.label} ${fact.value}` : fact.label)).join(", ");

  return <div className={`live live--${phase}`}>
    <div className="live-cluster">
      <div ref={area} className="live-area" style={{ "--paper": `${height}px` } as CSSProperties}>
        <div className="live-paper"><h2>{date}</h2></div>
        {inOrder.map((fact) => <div key={fact.key} data-key={fact.key} className={`fact fact--${fact.kind}${fact.risk ? ` fact--${fact.risk}` : ""}`}>
          <Chip fact={fact} hidden={carded} />
          <Row fact={fact} hidden={!carded} aged={!!age} />
        </div>)}
        <div className="live-stamp" aria-hidden={!sealed}><Icon name="check" size={28} /><span>{t("liveStamp")}</span><small>{date}</small></div>
      </div>
    </div>
    {sealed && <section className="live-sheet" aria-label={t("liveVisits")}>
      <h2>{t("liveVisits")}</h2>
      <div className="live-visit live-visit--new">
        <Icon name="check" size={24} />
        <div><strong>{[name?.label, age?.label].filter(Boolean).join(", ")}</strong><small>{summary || name?.detail}</small></div>
        {warn && <em>{warn.label}</em>}
      </div>
      {others.map((item) => <div key={`${item.household_id}-${item.kind}`} className={`live-visit${urgencyOf(item) === "danger" ? " live-visit--danger" : ""}`}>
        <Icon name={urgencyOf(item) === "danger" ? "warning" : visitTypeMeta(item.kind).icon} size={24} />
        <div><strong>{displayName(item, getActiveLang())}</strong><small>{visitTypeMeta(item.kind).label}</small></div>
      </div>)}
    </section>}
  </div>;
}
