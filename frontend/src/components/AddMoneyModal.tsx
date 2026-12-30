import { FormEvent, useId, useState } from "react";
import { api } from "../api/client";
import { errorMessage, money, shortDate, today } from "../lib/format";
import { PortfolioPLRow } from "../types";
import { Dialog } from "./Dialog";
import { Field, MoneyInput } from "./form";

interface Props {
  row: PortfolioPLRow;
  onClose: () => void;
  onSaved: () => Promise<void> | void;
}

export function AddMoneyModal({ row, onClose, onSaved }: Props) {
  const formId = useId();
  // Opened for a single platform row; a grouped row with one child carries its platform on that child.
  const child = row.children?.length === 1 ? row.children[0] : undefined;
  const accountName = child?.account_name || row.account_name;
  const platformName = row.platform_name || child?.platform_name;
  const [amount, setAmount] = useState("");
  const [date, setDate] = useState(today());
  const [error, setError] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const added = Number(amount) || 0;
  // A value saved after this date was read off a statement that already had the money in it.
  const alreadyIncluded = Boolean(row.manual_valuation_date && date < row.manual_valuation_date);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setIsSaving(true);
    try {
      await api.post("/holding-deposits", {
        account_name: accountName,
        platform_name: platformName,
        instrument_id: row.instrument_id,
        transaction_date: date,
        amount: added,
      });
      await onSaved();
      onClose();
    } catch (exc) {
      setError(errorMessage(exc, "The money could not be saved."));
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <Dialog
      title="Add money"
      subtitle={`${row.name || row.symbol} · ${accountName}${platformName ? ` · ${platformName}` : ""}`}
      size="sm"
      busy={isSaving}
      onClose={onClose}
      footer={
        <>
          <span className="grow" />
          <button className="btn btn-s" type="button" onClick={onClose} disabled={isSaving}>Cancel</button>
          <button className="btn btn-p" type="submit" form={formId} disabled={isSaving}>{isSaving ? "Saving…" : "Add money"}</button>
        </>
      }
    >
      <form id={formId} className="form" onSubmit={submit}>
        <div className="fg">
          <Field label="Amount" htmlFor="add-amount"><MoneyInput id="add-amount" required min="0.01" value={amount} onChange={setAmount} currency="CAD" /></Field>
          <Field label="Date" htmlFor="add-date"><input id="add-date" className="inp" type="date" required value={date} onChange={(event) => setDate(event.target.value)} /></Field>
        </div>
        <p className="sub">Money in: <b className="num money">{money(row.book_value + added, "CAD")}</b></p>
        {row.market_value != null && <p className="sub">Current value: <b className="num money">{money(row.market_value + (alreadyIncluded ? 0 : added), "CAD")}</b></p>}
        <p className="sub">
          {alreadyIncluded && row.manual_valuation_date ? `The value you saved on ${shortDate(row.manual_valuation_date)} already includes this money. ` : ""}
          This is a new {accountName} contribution, so it uses your {accountName} room.
        </p>
        {error && <p className="form-error" role="alert">{error}</p>}
      </form>
    </Dialog>
  );
}
