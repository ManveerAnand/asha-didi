// Paper slips and reading chips, built only from what the brain already returned.
import type { CSSProperties, ReactNode } from "react";
import type { ConversationAction, Household, HouseholdCard, Readings, VisitType } from "./api";
import { aboutCard } from "./nlu/about";
import { displayName, displaySpoken, displayTodayReason, formatHouseholdIdentity, getActiveLang, lookupHouseholdName, t, type StringKey } from "./i18n";
import { Icon, type IconName, money, serviceLabel, shortDate, symptomLabel, useCountUp, visitTypeMeta } from "./ui";
import { urgencyOf } from "./today";

type Risk = "ok" | "watch" | "danger";
export type ReadingTile = { key: string; label: StringKey; value: string; risk?: Risk };

// Cut-offs match reading_symptoms() in backend/app/nlu/readings.py; Hb uses the NHM anaemia bands (<7 severe, <11 anaemic).
export function readingTiles(r: Readings = {}, visitType?: VisitType | null): ReadingTile[] {
  const newborn = visitType === "HBNC" || visitType === "IMMUNISATION";
  const tiles: ReadingTile[] = [];
  const add = (key: string, label: StringKey, value: number | string | undefined, risk?: Risk) => {
    if (value !== undefined) tiles.push({ key, label, value: String(value), risk });
  };
  const { bp_sys: sys, bp_dia: dia, temp_f: temp, mother_temp_f: mother, hb } = r;
  if (sys !== undefined) add("bp", "readingBp", dia === undefined ? sys : `${sys}/${dia}`, sys >= 140 || (dia ?? 0) >= 90 ? "danger" : "ok");
  if (temp !== undefined) add("temp", "readingTemp", `${temp}°`,
    newborn ? (temp > 99 || temp < 95.9 ? "danger" : "ok") : temp > 102 ? "danger" : temp > 100 ? "watch" : "ok");
  if (mother !== undefined) add("mother", "readingMotherTemp", `${mother}°`, mother > 102 ? "danger" : mother > 100 ? "watch" : "ok");
  if (hb !== undefined) add("hb", "readingHb", hb, hb < 7 ? "danger" : hb < 11 ? "watch" : "ok");
  add("weight", "readingWeight", r.weight_kg, newborn && r.weight_kg !== undefined && r.weight_kg < 1.8 ? "danger" : undefined);
  add("rr", "readingBreaths", r.rr, newborn && (r.rr ?? 0) >= 60 ? "danger" : undefined);
  add("pads", "readingPads", r.pads_per_day, visitType === "HBNC" && (r.pads_per_day ?? 0) > 5 ? "danger" : undefined);
  add("feeds", "readingFeeds", r.feeds_per_day, newborn && (r.feeds_per_day ?? 99) < 7 ? "danger" : undefined);
  add("urine", "readingUrine", r.urine_per_day, newborn && (r.urine_per_day ?? 99) < 6 ? "danger" : undefined);
  return tiles;
}

const urgencyKey = { danger: "urgencyDanger", today: "urgencyToday", overdue: "urgencyOverdue", this_week: "urgencyThisWeek" } as const;

export const riskWords: Record<Risk, StringKey> = { ok: "readingNormal", watch: "readingWatch", danger: "urgencyDangerWord" };

export function ReadingChips({ readings, visitType, onEdit }: {
  readings?: Readings; visitType?: VisitType | null; onEdit?: (label: string) => void;
}) {
  const tiles = readingTiles(readings, visitType);
  if (!tiles.length) return null;
  return <div className="readings">
    {tiles.map(({ key, label, value, risk }) => {
      const body = <><span>{t(label)}</span><strong className="num">{value}</strong>{risk && <small>{t(riskWords[risk])}</small>}</>;
      const className = `reading${risk ? ` reading--${risk}` : ""}`;
      return onEdit
        ? <button type="button" key={key} className={`${className} changed-field`} aria-label={t("draftEditFieldAria", { field: `${t(label)} ${value}` })}
          onClick={() => onEdit(`${t(label)} ${value}`)}>{body}</button>
        : <div key={key} className={`${className} changed-field`}>{body}</div>;
    })}
  </div>;
}

/** What Didi says about herself, as a titled checklist in the screen's language. */
export function AboutBody({ topic, points }: { topic: string; points: string[] }) {
  const card = aboutCard(topic, getActiveLang() === "hi", points);
  return card && <>{card.title && <h3>{card.title}</h3>}
    <ul className="checklist">{card.points.map((point) => <li key={point}><Icon name="check" size={20} />{point}</li>)}</ul></>;
}

/** One beat of her story as the stage shows it: the sentence she says, and the card that goes with it. */
export type StoryBeat = { sentence: string; chars: number; icon: IconName; title: string; line: string; stat?: string };

/** The beats of a show_about reply in the screen's language (empty for any other reply, or one without beats). */
export function storyOf(actions: ConversationAction[]): StoryBeat[] {
  const lang = getActiveLang();
  const about = actions.find((action) => action.type === "show_about");
  return about?.type !== "show_about" ? [] : (about.beats ?? []).map((beat) => ({
    sentence: displaySpoken(beat.say, lang), chars: beat.say.speech.length, icon: beat.icon as IconName,
    title: displaySpoken(beat.title, lang), line: displaySpoken(beat.line, lang), stat: beat.stat,
  }));
}

type SlipKind = "danger" | "money" | "house" | "past" | "due" | `visit-${VisitType}`;

/** Icon tile + title row shared by the household recap slips, so each kind reads apart at a glance. */
function SlipHead({ icon, title, sub }: { icon: IconName; title: ReactNode; sub?: ReactNode }) {
  return <div className="slip-head"><span className="slip-icon"><Icon name={icon} size={22} /></span>
    <div>{title}{sub}</div></div>;
}

function Slip({ index, kind, children }: { index: number; kind?: SlipKind; children: ReactNode }) {
  return <div className={`slip${kind ? ` slip--${kind}` : ""}`} style={{ "--i": index } as CSSProperties}>{children}</div>;
}

function CountedMoney({ amount }: { amount: number }) {
  return <strong className="slip-money num">{money(useCountUp(amount))}</strong>;
}

/** The reply as a stack of slips: danger first, then who, readings, what was found and done, and money. */
export function replyCards(actions: ConversationAction[], households: Household[]): ReactNode[] {
  const lang = getActiveLang();
  const slips: { kind?: SlipKind; body: ReactNode }[] = [];
  const list = (title: StringKey, items: string[]) => items.length && slips.push({
    body: <><h3>{t(title)}</h3><ul className="checklist">{items.map((item) => <li key={item}><Icon name="check" size={20} />{item}</li>)}</ul></>,
  });
  const money_ = (label: StringKey, amount: number) => slips.push({
    kind: "money", body: <><h3>{t(label)}</h3><CountedMoney amount={amount} /></>,
  });
  const who = (name: string, detail: string) => slips.push({ body: <><strong className="slip-name">{name}</strong>{detail && <p>{detail}</p>}</> });

  for (const action of actions) {
    // with beats the story is the stage's own deck; an older reply without them is a plain checklist
    if (action.type === "show_about") { if (!action.beats?.length) slips.push({ body: <AboutBody topic={action.topic} points={action.points} /> }); }
    else if (action.type === "show_draft") {
      const fields = action.draft.fields;
      const age = fields.visit_type === "ANC" && fields.pregnancy_month !== null ? `${fields.pregnancy_month} ${t("draftMonthUnit")}`
        : fields.child_age_days !== null ? `${fields.child_age_days} ${t("draftDayUnit")}` : "";
      const name = lookupHouseholdName(fields.beneficiary_id, fields.beneficiary_name, households, lang);
      if (name) who(name, [fields.visit_type && visitTypeMeta(fields.visit_type).label, age].filter(Boolean).join(", "));
      if (readingTiles(fields.readings, fields.visit_type).length) {
        slips.push({ body: <ReadingChips readings={fields.readings} visitType={fields.visit_type} /> });
      }
      list("draftSectionSymptoms", fields.symptoms.map(symptomLabel));
      list("draftSectionServices", fields.services_given.map(serviceLabel));
    } else if (action.type === "confirmed") {
      const { alerts, claim_lines, earned_total } = action.result;
      if (alerts.length) slips.unshift({
        kind: "danger",
        body: <><h3><Icon name="warning" size={22} /> {t("dangerTitle")}</h3>{alerts.map((alert) => <p key={alert.rule_id}>{displaySpoken(alert, lang)}</p>)}
          <a className="button" href="tel:108"><Icon name="phone" size={20} /> {t("dangerCall108")}</a></>,
      });
      const total = claim_lines.reduce((sum, line) => sum + line.amount, 0);
      if (total) money_("resultClaimAdded", total);
      money_("homeEarnedLabel", earned_total);
    } else if (action.type === "show_hisaab") {
      // asked for the supervisor's part: what waits for approval comes first
      if (action.focus) money_("hisaabAwaiting", action.hisaab.awaiting_anm);
      money_("homeEarnedLabel", action.hisaab.earned);
      money_("hisaabApproved", action.hisaab.approved);
      if (!action.focus) money_("hisaabAwaiting", action.hisaab.awaiting_anm);
    } else if (action.type === "show_today") {
      for (const item of action.today.items.filter((item) => !item.done_today).slice(0, 4)) {
        const urgency = urgencyOf(item);
        const meta = visitTypeMeta(item.kind);
        // Colour by visit type so the list scans at a glance; danger still takes the whole card red.
        slips.push({ kind: urgency === "danger" ? "danger" : `visit-${item.kind}`,
          body: <SlipHead icon={urgency === "danger" ? "warning" : meta.icon} title={<strong className="slip-name">{displayName(item, lang)}</strong>}
            sub={<span className="slip-meta">{meta.label}
              {urgency !== "this_week" && <span className={`slip-pill slip-pill--${urgency}`}>{t(urgencyKey[urgency])}</span>}</span>} /> });
      }
    } else if (action.type === "show_household" || action.type === "household_added") {
      const summary = action.household.summary_text && lang !== "hi" ? action.household.summary_text : formatHouseholdIdentity(action.household as HouseholdCard, lang);
      slips.push({ kind: "house", body: <SlipHead icon="home" title={<strong className="slip-name">{displayName(action.household, lang)}</strong>}
        sub={summary && <p>{summary}</p>} /> });
      if (action.type === "household_added") continue;
      // danger first, then the last visit, then what is due
      if (action.open_alerts?.length) slips.push({
        kind: "danger",
        body: <><h3><Icon name="warning" size={22} /> {t("dangerTitle")}</h3>
          {action.open_alerts.map((alert) => <p key={alert.id}>{displaySpoken(alert, lang)}</p>)}</>,
      });
      const last = action.recent_visits[0];
      if (last) slips.push({ kind: "past", body: <>
        <SlipHead icon="undo" title={<h3>{t("desktopLastVisit", { date: shortDate(last.visit_date) })}</h3>}
          sub={<strong>{visitTypeMeta(last.visit_type).label}</strong>} />
        {(last.symptoms.length > 0 || last.services_given.length > 0) && <ul className="slip-chips">
          {last.symptoms.map((code) => <li key={code} className="slip-chip slip-chip--symptom">{symptomLabel(code)}</li>)}
          {last.services_given.map((code) => <li key={code} className="slip-chip"><Icon name="check" size={16} />{serviceLabel(code)}</li>)}
        </ul>}
        <ReadingChips readings={last.readings} visitType={last.visit_type} />
      </> });
      const due = action.next_due;
      if (due) {
        const label = visitTypeMeta(due.kind).label;
        const reason = displayTodayReason(due, lang);
        slips.push({ kind: "due", body: <SlipHead icon="calendar" title={<h3>{t("householdNextDue")}</h3>}
          sub={<><strong className="slip-name">{label}</strong>
            {due.urgency === "overdue" && <span className="slip-pill">{t("urgencyOverdue")}</span>}
            {reason && !reason.includes(label) && <p>{reason}</p>}</>} /> });
      }
    }
  }
  return slips.map(({ kind, body }, index) => <Slip key={index} index={index} kind={kind}>{body}</Slip>);
}
