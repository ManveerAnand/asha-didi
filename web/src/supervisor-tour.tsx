// The Supervisor's walkthrough: the ASHA tour's engine (tour.tsx) pointed at the claims board.
import { useEffect, useLayoutEffect, useState } from "react";
import { t, type StringKey } from "./i18n";
import { audioFor, targetFor, TourFrame, useTourKeys, useTourPlacement, useTourShell } from "./tour";
import { cancelSpeech, speak } from "./voice";
import tourSpeech from "./voice/tour-audio.json";

// A line is silent until its clip is baked into tour-audio.json: nothing here ever calls the speech service.
const speech: Partial<Record<string, string>> = tourSpeech;
const lines = {
  "sup-greet": "supTourGreet", "sup-totals": "supTourTotals", "sup-danger": "supTourDanger", "sup-claim": "supTourClaim",
  "sup-claim-none": "supTourClaimNone", "sup-approved": "supTourApproved", "sup-bulk": "supTourBulk",
  "sup-live": "supTourLive", "sup-form": "supTourForm", "sup-finish": "supTourFinish",
} as const satisfies Record<string, StringKey>;
type LineId = keyof typeof lines;

const steps = [
  ["totals", "sup-totals"], ["row-danger", "sup-danger"], ["row-routine", "sup-claim"],
  ["bulk", "sup-bulk"], ["live", "sup-live"], ["claim-form", "sup-form"],
] as const;
const claimStep = 2;
const bulkStep = 3;
const approveButton = '[data-tour="row-routine"] .button--ok';

export function SupervisorTour({ approved, onClose }: { approved: boolean; onClose: () => void }) {
  const [index, setIndex] = useState(-1);
  const [muted, setMuted] = useState(false);
  const [starting, setStarting] = useState(false);
  const shell = useTourShell(Object.keys(lines).filter((id) => speech[id]));
  const justApproved = index === claimStep && approved;
  const none = index === claimStep && !approved && !targetFor("row-routine");
  const finishing = index === steps.length;
  const idAt = (at: number): LineId => at < 0 ? "sup-greet" : at === steps.length ? "sup-finish"
    : at !== claimStep ? steps[at][1] : approved ? "sup-approved" : targetFor("row-routine") ? "sup-claim" : "sup-claim-none";
  const target = index < 0 || finishing ? "" : justApproved ? "total-approved" : steps[index][0];
  const asking = index === claimStep && !approved && !none;

  function read(id: LineId) {
    const line = speech[id];
    return line ? speak(line, shell.audio.current[id] ?? audioFor(id)) : Promise.resolve();
  }

  useEffect(() => {
    if (justApproved && !muted) void read("sup-approved");
  }, [justApproved]);

  useLayoutEffect(() => {
    shell.heading.current?.focus({ preventScroll: true });
  }, [index, justApproved]);

  useTourPlacement(shell, target, window.matchMedia("(min-width: 1024px)").matches,
    (app) => asking ? [app.querySelector<HTMLElement>(approveButton)] : [], [index, approved]);

  function move(next: number) {
    // with no routine claim left there is no bulk button to point at
    const to = next === bulkStep && !targetFor("bulk") ? next + (next > index ? 1 : -1) : next;
    if (to < 0 || to > steps.length) return;
    setIndex(to);
    cancelSpeech();
    if (!muted) void read(idAt(to));
  }

  async function start() {
    setStarting(true);
    if (!muted) await read("sup-greet");
    if (shell.dialog.current?.open) move(0);
  }

  useTourKeys(shell, onClose, (forward) => { if (index >= 0) move(index + (forward ? 1 : -1)); });

  return <TourFrame shell={shell} title={t(lines[idAt(index)])} step={index} total={steps.length} muted={muted} onMute={() => {
    setMuted(!muted);
    if (!muted) cancelSpeech();
    else if (!starting || index >= 0) void read(idAt(index));
  }}>
    <div className="tour-controls">
      {index < 0 ? <>
        <button className="button button--outline" type="button" onClick={onClose}>{t("tourLater")}</button>
        <button className="button button--gold" type="button" disabled={starting} onClick={() => void start()}>{t("supTourStart")}</button>
      </> : finishing ? <>
        <button className="button button--outline" type="button" onClick={() => move(index - 1)}>{t("tourBack")}</button>
        <button className="button button--gold" type="button" onClick={onClose}>{t("tourDone")}</button>
      </> : <>
        <button className="button button--outline" type="button" onClick={onClose}>{t("tourClose")}</button>
        <button className="button button--outline" type="button" disabled={index === 0} onClick={() => move(index - 1)}>{t("tourBack")}</button>
        <button className="button button--gold" type="button" onClick={() => move(index + 1)}>
          {t(asking ? "tourSkipNext" : "tourNext")}
        </button>
      </>}
    </div>
  </TourFrame>;
}
