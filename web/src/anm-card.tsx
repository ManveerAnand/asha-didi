// Pieces shared by the claims board, the inbox and the visit report.
import { useState, type ReactNode } from "react";
import { t } from "./i18n";
import { Icon, money, type IconName } from "./ui";

export function CardHead({ icon, name, line, amount, tag, onOpen }: {
  icon: IconName; name: string; line: string; amount?: number; tag?: ReactNode; onOpen?: () => void;
}) {
  return <>
    <span className="anm-ic"><Icon name={icon} size={24} /></span>
    <div className="anm-row-text">
      {tag}
      {/* The button's hit area is stretched over the whole card in supervisor.css. */}
      <h3>{onOpen ? <button type="button" className="card-open" aria-label={t("supOpenReport", { name })} onClick={onOpen}>{name}</button> : name}</h3>
      <p>{line}</p>
    </div>
    {amount !== undefined && <strong className="anm-chip num">{money(amount)}</strong>}
  </>;
}

export function QueryForm({ id, name, busy, onSend, onCancel }: {
  id: string; name: string; busy: boolean; onSend: (note: string) => void; onCancel: () => void;
}) {
  const [note, setNote] = useState("");
  const quickNotes = [t("anmQuickNote1"), t("anmQuickNote2"), t("anmQuickNote3")];
  return <form className="query-form" onSubmit={(event) => {
    event.preventDefault();
    if (!busy && note.trim()) onSend(note.trim());
  }}>
    <label htmlFor={id}>{t("anmQueryFor", { name })}</label>
    <textarea id={id} rows={2} maxLength={500} value={note} onChange={(event) => setNote(event.target.value)} required autoFocus />
    <div className="quick-notes">
      {quickNotes.map((text) => <button key={text} type="button" className="button button--outline" disabled={busy}
        onClick={() => setNote(text)}>{text}</button>)}
    </div>
    <div className="anm-actions">
      <button type="submit" className="button button--ink" disabled={busy || !note.trim()}>{t("anmSendQuery")}</button>
      <button type="button" className="button button--outline" disabled={busy} onClick={onCancel}>{t("tourClose")}</button>
    </div>
  </form>;
}
