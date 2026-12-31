import { FormEvent, useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import { errorMessage, money, today, TYPE_LABELS } from "../lib/format";
import { AccountTransaction, AccountTransactionType, ContributionFunding, FundingCashSource, SymbolSearchResult } from "../types";
import { Dialog } from "./Dialog";
import { CURRENCIES, Field, MoneyInput, PlatformSelect, Section, Segmented } from "./form";
import { Icon } from "./Icon";
import { SymbolPicker } from "./SymbolPicker";
import { ACCOUNT_NAMES } from "./Shell";
import { accountTransactionOptions, categoryOptions, platformOptions, preciseOptionsFor } from "./transactionFormConfig";

interface Props {
  onClose: () => void;
  onSaved: () => Promise<void> | void;
  onDelete?: () => void;
  defaultAccount?: string;
  transaction?: AccountTransaction;
  defaultTransactionType?: AccountTransactionType;
  platforms?: string[];
}

// Opening investments have no units or fees, and are usually not listed.
const OPENING_FIELDS = { quantity: "", fees: "0", source_amount: "0", is_custom_symbol: true };

const AMOUNT_LABELS: Partial<Record<AccountTransactionType, string>> = {
  investment_buy: "Total cost",
  opening_position: "Original deposits",
  investment_sell: "Proceeds",
  dividend_interest: "Amount received",
  dividend_reinvestment: "Dividend used",
  transfer: "Amount moved",
  withdrawal: "Amount withdrawn",
};

export function AccountTransactionModal({
  onClose,
  onSaved,
  onDelete,
  defaultAccount = "RRSP",
  transaction,
  defaultTransactionType = "investment_buy",
  platforms = platformOptions,
}: Props) {
  const formId = useId();
  const defaultPlatform = platforms[0] || "";
  const [transactionType, setTransactionType] = useState<AccountTransactionType>(transaction?.transaction_type || defaultTransactionType);
  const [form, setForm] = useState({
    transaction_date: transaction?.transaction_date || today(),
    account_name: transaction?.account_name || defaultAccount,
    platform_name: transaction ? transaction.platform_name || "" : defaultPlatform,
    source_platform_name: transaction?.source_platform_name || "",
    broad_category: transaction?.broad_category || "",
    precise_category: transaction?.precise_category || "",
    instrument_id: transaction?.instrument_id || undefined,
    symbol: transaction?.symbol || "",
    instrument_name: "",
    is_custom_symbol: false,
    amount: String(transaction?.amount ?? ""),
    currency: transaction?.currency || "CAD",
    source_amount: transaction?.source_amount != null ? String(transaction.source_amount) : "",
    source_currency: transaction?.source_currency || "CAD",
    quantity: transaction?.quantity ? String(transaction.quantity) : "",
    fees: String(transaction?.fees ?? 0),
    fee_currency: transaction?.fee_currency || transaction?.currency || "CAD",
    notes: transaction?.notes || "",
    ...(!transaction && defaultTransactionType === "opening_position" ? OPENING_FIELDS : {}),
  });
  const platformChoices = transaction?.platform_name && !platforms.includes(transaction.platform_name) ? [transaction.platform_name, ...platforms] : platforms;
  const [error, setError] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const [symbolQuery, setSymbolQuery] = useState(transaction?.symbol || "");
  const [isSelectingSymbol, setIsSelectingSymbol] = useState(false);
  const symbolSelection = useRef(0);
  const [contributions, setContributions] = useState<ContributionFunding[]>([]);
  const [fundingCashSources, setFundingCashSources] = useState<FundingCashSource[]>(() => {
    const sources = new Map<string, FundingCashSource>();
    transaction?.funding_contributions?.forEach((funding) => {
      if (!funding.platform_name) return;
      const key = funding.platform_name.toLowerCase();
      const current = sources.get(key) || { platform_name: funding.platform_name, amount: 0 };
      current.amount += funding.amount;
      sources.set(key, current);
    });
    return [...sources.values()];
  });

  const isOpening = transactionType === "opening_position";
  const requiresSymbol = ["investment_buy", "opening_position", "investment_sell", "dividend_reinvestment", "quantity_adjustment"].includes(transactionType);
  // Dividends can name the paying symbol; bank interest leaves it empty.
  const showSymbol = requiresSymbol || transactionType === "dividend_interest";
  const requiresFunding = ["investment_buy", "opening_position", "transfer"].includes(transactionType);
  const isCurrencyExchange = transactionType === "currency_exchange";
  const isWithdrawal = transactionType === "withdrawal";
  const isAdjustment = transactionType === "quantity_adjustment";
  const isTransfer = transactionType === "transfer";
  const supportsSourceCash = ["investment_buy", "opening_position", "dividend_reinvestment"].includes(transactionType);
  const showCategories = !isCurrencyExchange && !isWithdrawal && !isTransfer;
  const set = (patch: Partial<typeof form>) => setForm((current) => ({ ...current, ...patch }));

  useEffect(() => {
    if (!transaction && defaultPlatform) {
      setForm((current) => (current.platform_name ? current : { ...current, platform_name: defaultPlatform }));
    }
  }, [defaultPlatform, transaction]);

  useEffect(() => {
    if (!requiresFunding) {
      setContributions([]);
      return;
    }
    api
      .get<ContributionFunding[]>("/available-contributions", { params: { account: form.account_name, exclude_transaction_id: transaction?.id } })
      .then((response) => setContributions(response.data))
      .catch(() => setContributions([]));
  }, [form.account_name, requiresFunding, transaction?.id]);

  function changeType(value: AccountTransactionType) {
    setTransactionType(value);
    setFundingCashSources([]);
    if (value === "opening_position") set({ ...OPENING_FIELDS, source_currency: form.currency });
    else if (isOpening) set({ source_amount: "" });
  }

  async function selectSymbol(candidate: SymbolSearchResult) {
    const selection = ++symbolSelection.current;
    setError("");
    setIsSelectingSymbol(candidate.id == null);
    try {
      // Search returns unsaved Yahoo candidates (id null); save the chosen one first.
      const symbol = candidate.id == null ? (await api.post<SymbolSearchResult>("/symbols", candidate)).data : candidate;
      if (selection !== symbolSelection.current) return;
      const broadCategory = symbol.broad_category || "";
      const preciseCategory = symbol.precise_category || "";
      setForm((current) => ({
        ...current,
        instrument_id: symbol.id ?? undefined,
        symbol: symbol.symbol,
        currency: symbol.currency || current.currency,
        instrument_name: symbol.name || "",
        broad_category: preciseCategory ? broadCategory : "",
        precise_category: broadCategory ? preciseCategory : "",
      }));
      setSymbolQuery(symbol.provider_symbol);
    } catch (exc: any) {
      if (selection !== symbolSelection.current) return;
      setError(exc?.response?.status === 422 ? "This listing's currency isn't supported. Use a custom symbol." : errorMessage(exc, "Could not save that symbol."));
    } finally {
      if (selection === symbolSelection.current) setIsSelectingSymbol(false);
    }
  }

  function toggleFundingCashSource(contribution: ContributionFunding) {
    setFundingCashSources((current) =>
      current.some((funding) => funding.platform_name === contribution.platform_name)
        ? current.filter((funding) => funding.platform_name !== contribution.platform_name)
        : [...current, { platform_name: contribution.platform_name, amount: 0 }]
    );
  }

  function updateFundingAmount(platformName: string, amount: string) {
    setFundingCashSources((current) => current.map((funding) => (funding.platform_name === platformName ? { ...funding, amount: Number(amount) || 0 } : funding)));
  }

  const cashNeeded = isOpening ? Number(form.source_amount || 0) : Number((supportsSourceCash && form.source_amount) || form.amount || 0) + Number(form.fees || 0);
  const fundingTotal = fundingCashSources.reduce((sum, funding) => sum + funding.amount, 0);

  function fillRemaining(contribution: ContributionFunding) {
    const allocatedElsewhere = fundingCashSources.filter((funding) => funding.platform_name !== contribution.platform_name).reduce((sum, funding) => sum + funding.amount, 0);
    const amount = Math.max(0, Math.min(contribution.remaining_amount, cashNeeded - allocatedElsewhere));
    updateFundingAmount(contribution.platform_name, String(Math.round(amount * 100) / 100));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (showSymbol && isSelectingSymbol) return;
    setError("");
    if (!form.transaction_date || !form.account_name || !form.platform_name || (!isAdjustment && form.amount === "")) {
      setError("Amount, date, account, and platform are required.");
      return;
    }
    if (requiresFunding && fundingCashSources.some((funding) => funding.amount <= 0)) {
      setError("Funding source amounts must be greater than zero.");
      return;
    }
    if (requiresFunding && fundingTotal - cashNeeded > 0.005) {
      setError("Paid from is more than the amount needed.");
      return;
    }
    if (isOpening && Math.abs(fundingTotal - cashNeeded) > 0.005) {
      setError("Paid from must equal the recorded cash to allocate.");
      return;
    }
    if (isTransfer && !form.source_platform_name) {
      setError("Source platform is required for transfers.");
      return;
    }

    setIsSaving(true);
    try {
      const payload = {
        transaction_type: transactionType,
        transaction_date: form.transaction_date,
        account_name: form.account_name || null,
        platform_name: form.platform_name || null,
        source_platform_name: isTransfer ? form.source_platform_name : null,
        broad_category: showCategories ? form.broad_category || null : null,
        precise_category: showCategories ? form.precise_category || null : null,
        instrument_id: showSymbol ? form.instrument_id || null : null,
        symbol: showSymbol ? form.symbol || null : null,
        instrument_name: showSymbol ? form.instrument_name || null : null,
        amount: isAdjustment ? 0 : Number(form.amount),
        currency: form.currency,
        source_amount: isOpening ? Number(form.source_amount || 0) : (isCurrencyExchange || supportsSourceCash) && form.source_amount ? Number(form.source_amount) : null,
        source_currency: isOpening ? form.currency : (isCurrencyExchange || supportsSourceCash) && form.source_amount ? form.source_currency : null,
        quantity: requiresSymbol && !isOpening && form.quantity ? Number(form.quantity) : null,
        fees: isAdjustment || isWithdrawal || isOpening ? 0 : Number(form.fees || 0),
        fee_currency: form.fee_currency || form.currency,
        notes: form.notes || null,
        is_custom_symbol: showSymbol ? form.is_custom_symbol : false,
        funding_cash_sources: requiresFunding ? fundingCashSources : [],
      };
      if (transaction) await api.put(`/account-transactions/${transaction.id}`, payload);
      else await api.post("/account-transactions", payload);
      await onSaved();
      onClose();
    } catch (exc) {
      setError(errorMessage(exc, "Failed to save the transaction."));
    } finally {
      setIsSaving(false);
    }
  }

  let step = 1;
  const amount = Number(form.amount || 0);
  const qty = Number(form.quantity || 0);
  const fees = Number(form.fees || 0);
  const summary = (
    <>
      <span className="sum-k">Summary</span>
      <div>
        <div className="sum-head">
          {TYPE_LABELS[transactionType]}
          {requiresSymbol && qty ? <span className="money"> {qty}</span> : ""}
          {showSymbol && form.symbol ? ` ${form.symbol}` : ""}
        </div>
        <div className="sub">{form.account_name} · {isTransfer ? `${form.source_platform_name || "?"} to ${form.platform_name || "?"}` : form.platform_name || "No platform"}</div>
      </div>
      <dl className="sum-rows money">
        {isCurrencyExchange ? (
          <>
            <div><dt>You give</dt><dd className="num">{money(Number(form.source_amount || 0), form.source_currency)}</dd></div>
            <div><dt>You get</dt><dd className="num">{money(amount, form.currency)}</dd></div>
            {Number(form.source_amount) > 0 && <div><dt>Rate</dt><dd className="num">{(amount / Number(form.source_amount)).toFixed(4)}</dd></div>}
          </>
        ) : (
          <>
            {!isAdjustment && <div><dt>Amount</dt><dd className="num">{money(amount, form.currency)}</dd></div>}
            {!isAdjustment && !isWithdrawal && !isOpening && <div><dt>Fees</dt><dd className="num">{money(fees, form.fee_currency)}</dd></div>}
            {isOpening && <div><dt>Recorded cash allocated</dt><dd className="num">{money(cashNeeded, form.currency)}</dd></div>}
            {requiresSymbol && qty > 0 && amount > 0 && <div><dt>Per unit</dt><dd className="num">{money(amount / qty, form.currency, 4)}</dd></div>}
          </>
        )}
      </dl>
      {requiresFunding && fundingCashSources.length > 0 && (
        <div className={`sum-check ${fundingTotal - cashNeeded > 0.005 ? "warn" : "ok"}`}>
          <Icon name={fundingTotal - cashNeeded > 0.005 ? "warn" : "check"} size={16} />
          <span className="money">
            {fundingTotal - cashNeeded > 0.005
              ? `Paid from ${money(fundingTotal)} is more than ${money(cashNeeded)} needed`
              : cashNeeded - fundingTotal > 0.005
                ? `Paid from ${money(fundingTotal)}, other cash ${money(cashNeeded - fundingTotal)}`
                : `Funding ${money(fundingTotal)} of ${money(cashNeeded)} needed`}
          </span>
        </div>
      )}
      {requiresSymbol && !form.symbol && <div className="sum-check warn"><Icon name="warn" size={16} />Pick a symbol</div>}
    </>
  );

  return (
    <Dialog
      title={transaction ? "Edit transaction" : "New transaction"}
      subtitle={<span className="hide-phone">Pick a type. The form only shows the fields that type needs.</span>}
      size="lg"
      busy={isSaving}
      onClose={onClose}
      aside={summary}
      footer={
        <>
          {transaction && onDelete && (
            <button className="btn btn-danger-g" type="button" onClick={onDelete}><Icon name="trash" size={16} />Delete</button>
          )}
          <span className="grow" />
          <button className="btn btn-s" type="button" onClick={onClose} disabled={isSaving}>Cancel</button>
          <button className="btn btn-p" type="submit" form={formId} disabled={isSaving || (showSymbol && isSelectingSymbol)}>{isSaving ? "Saving…" : "Save transaction"}</button>
        </>
      }
    >
      <form id={formId} className="form" onSubmit={submit}>
        {/* Phones get a select in place of the nine tiles, so the first field is on screen. */}
        <div className="f type-select">
          <label className="fl" htmlFor="tx-type">Type</label>
          {/* The input event stops here: a changed type alone needs no "Discard?" question. */}
          <select id="tx-type" className="inp" value={transactionType} onInput={(event) => event.stopPropagation()} onChange={(event) => changeType(event.target.value as AccountTransactionType)}>
            {accountTransactionOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
        </div>
        <div className="types" role="radiogroup" aria-label="Transaction type">
          {accountTransactionOptions.map((option) => (
            <button key={option.value} type="button" role="radio" aria-checked={transactionType === option.value} className={`type${transactionType === option.value ? " on" : ""}`} onClick={() => changeType(option.value)}>
              <Icon name={option.value} />
              {option.label}
            </button>
          ))}
        </div>

        <Section n={step++} title="Where">
          <Segmented label="Account" value={form.account_name} options={ACCOUNT_NAMES} onChange={(account_name) => { set({ account_name }); setFundingCashSources([]); }} />
          <Field label="Date" htmlFor="tx-date"><input id="tx-date" className="inp" type="date" required value={form.transaction_date} onChange={(event) => set({ transaction_date: event.target.value })} /></Field>
          {isTransfer ? (
            <>
              <Field label="From platform" htmlFor="tx-from"><PlatformSelect id="tx-from" required value={form.source_platform_name} platforms={platformChoices} onChange={(source_platform_name) => { set({ source_platform_name }); setFundingCashSources([]); }} /></Field>
              <Field label="To platform" htmlFor="tx-platform"><PlatformSelect id="tx-platform" required value={form.platform_name} platforms={platformChoices} onChange={(platform_name) => set({ platform_name })} /></Field>
            </>
          ) : (
            <Field label="Platform" htmlFor="tx-platform" span={6}><PlatformSelect id="tx-platform" required value={form.platform_name} platforms={platformChoices} onChange={(platform_name) => set({ platform_name })} /></Field>
          )}
        </Section>

        {(showSymbol || showCategories) && (
          <Section n={step++} title="What">
            {showSymbol && (
              <Field label={requiresSymbol ? "Symbol" : "Symbol (optional)"} htmlFor="tx-symbol" span={6}>
                <SymbolPicker
                  query={symbolQuery}
                  onQueryChange={(value) => {
                    symbolSelection.current++;
                    setIsSelectingSymbol(false);
                    setSymbolQuery(value);
                    set({ instrument_id: undefined, symbol: value, instrument_name: "", broad_category: "", precise_category: "" });
                  }}
                  isCustom={form.is_custom_symbol}
                  onCustomChange={(is_custom_symbol) => {
                    symbolSelection.current++;
                    setIsSelectingSymbol(false);
                    set({ is_custom_symbol });
                  }}
                  selected={Boolean(form.instrument_id)}
                  selectedName={form.instrument_name}
                  onSelect={selectSymbol}
                />
              </Field>
            )}
            {showSymbol && form.is_custom_symbol && (
              <Field label="Instrument name" htmlFor="tx-name" span={6}><input id="tx-name" className="inp" placeholder="For example: EQ Bank 1-year GIC" value={form.instrument_name} onChange={(event) => set({ instrument_name: event.target.value })} /></Field>
            )}
            {showCategories && (
              <>
                <Field label="Broad category" htmlFor="tx-broad">
                  <select id="tx-broad" className="inp" value={form.broad_category} onChange={(event) => set({ broad_category: event.target.value, precise_category: preciseOptionsFor(event.target.value)[0] || "" })}>
                    <option value="">None</option>
                    {form.broad_category && !Object.keys(categoryOptions).includes(form.broad_category) && <option>{form.broad_category}</option>}
                    {Object.keys(categoryOptions).map((category) => <option key={category} value={category}>{category}</option>)}
                  </select>
                </Field>
                <Field label="Precise category" htmlFor="tx-precise">
                  <select id="tx-precise" className="inp" value={form.precise_category} onChange={(event) => set({ precise_category: event.target.value })}>
                    <option value="">None</option>
                    {form.precise_category && !preciseOptionsFor(form.broad_category).includes(form.precise_category) && <option>{form.precise_category}</option>}
                    {preciseOptionsFor(form.broad_category).map((category) => <option key={category} value={category}>{category}</option>)}
                  </select>
                </Field>
              </>
            )}
          </Section>
        )}

        <Section n={step++} title="How much">
          {isOpening && <p className="sub">Original deposits are the fixed P/L baseline for an existing investment. Allocate cash already recorded in this account below. This entry does not use contribution room.</p>}
          {isCurrencyExchange ? (
            <>
              <Field label="You give" htmlFor="tx-from-amount"><MoneyInput id="tx-from-amount" required min="0.01" value={form.source_amount} onChange={(source_amount) => set({ source_amount })} currency={form.source_currency} onCurrencyChange={(source_currency) => set({ source_currency })} /></Field>
              <Field label="You get" htmlFor="tx-amount"><MoneyInput id="tx-amount" required min="0.000001" step="0.000001" value={form.amount} onChange={(value) => set({ amount: value })} currency={form.currency} onCurrencyChange={(currency) => set({ currency })} /></Field>
            </>
          ) : (
            <>
              {requiresSymbol && !isOpening && (
                <Field label={isAdjustment ? "Units to add (negative removes)" : "Quantity"} htmlFor="tx-qty" span={isAdjustment ? 6 : 2}>
                  <input id="tx-qty" className="inp num" type="number" inputMode={isAdjustment ? "text" : "decimal"} step="0.000001" min={isAdjustment ? undefined : "0"} value={form.quantity} onChange={(event) => set({ quantity: event.target.value })} />
                </Field>
              )}
              {!isAdjustment && (
                <Field label={AMOUNT_LABELS[transactionType] || "Amount"} htmlFor="tx-amount" span={isOpening ? 6 : requiresSymbol ? 2 : isWithdrawal ? 6 : 3} hint={CURRENCIES.includes(form.currency) ? undefined : <span className="warn-text">{form.currency} isn&apos;t supported. Pick CAD or USD, or use a custom symbol.</span>}>
                  <MoneyInput id="tx-amount" required min={transactionType === "investment_buy" ? "0" : "0.000001"} step="0.000001" value={form.amount} onChange={(value) => set({ amount: value })} currency={form.currency} onCurrencyChange={(currency) => set({ currency })} />
                </Field>
              )}
              {!isAdjustment && !isWithdrawal && !isOpening && (
                <Field label="Fees" htmlFor="tx-fees" span={requiresSymbol ? 2 : 3}>
                  <MoneyInput id="tx-fees" min="0" step="0.000001" value={form.fees} onChange={(value) => set({ fees: value })} currency={form.fee_currency} onCurrencyChange={(fee_currency) => set({ fee_currency })} />
                </Field>
              )}
              {supportsSourceCash && (
                <Field label={isOpening ? "Recorded cash to allocate" : "Cash used (optional)"} htmlFor="tx-cash" hint={isOpening ? "Use 0 when no existing recorded cash belongs to this investment." : "Only when you paid in another currency."} span={6}>
                  <MoneyInput id="tx-cash" required={isOpening} min={isOpening ? "0" : "0.000001"} step="0.000001" value={form.source_amount} onChange={(source_amount) => set({ source_amount })} currency={isOpening ? form.currency : form.source_currency} onCurrencyChange={(source_currency) => set(isOpening ? { currency: source_currency, source_currency } : { source_currency })} />
                </Field>
              )}
            </>
          )}
        </Section>

        {requiresFunding && (
          <Section n={step++} title="Paid from" optional>
            <div className="f c6">
              {contributions.filter((contribution) => (!isTransfer || contribution.platform_name.toLowerCase() === form.source_platform_name.toLowerCase()) && (!isOpening || contribution.platform_name.toLowerCase() === form.platform_name.toLowerCase())).map((contribution) => {
                const funding = fundingCashSources.find((item) => item.platform_name === contribution.platform_name);
                return (
                  <div className={`fund${funding ? " on" : ""}`} key={contribution.platform_name}>
                    <label className="fund-l">
                      <input className="cb" type="checkbox" checked={Boolean(funding)} onChange={() => toggleFundingCashSource(contribution)} />
                      <span className="fund-b">
                        <b>{contribution.source_label} · {contribution.platform_name}</b>
                        <span className="muted">{money(contribution.remaining_amount)} available</span>
                      </span>
                    </label>
                    {funding && (
                      <div className="fund-amt">
                        <MoneyInput id={`fund-${contribution.platform_name.replace(/\s+/g, "-")}`} required min="0.01" value={funding.amount ? String(funding.amount) : ""} onChange={(value) => updateFundingAmount(contribution.platform_name, value)} currency="CAD" />
                        <button className="btn btn-g sm" type="button" onClick={() => fillRemaining(contribution)}>Use all</button>
                      </div>
                    )}
                  </div>
                );
              })}
              {contributions.length === 0 && <p className="muted">No cash available to fund this from.</p>}
            </div>
          </Section>
        )}

        <Section n={step++} title="Note" optional>
          <div className="f c6">
            <label className="sr-only" htmlFor="tx-notes">Note</label>
            <textarea id="tx-notes" className="inp" rows={2} placeholder="For example: monthly auto-invest" value={form.notes} onChange={(event) => set({ notes: event.target.value })} />
          </div>
        </Section>

        {error && <p className="form-error" role="alert">{error}</p>}
      </form>
    </Dialog>
  );
}
