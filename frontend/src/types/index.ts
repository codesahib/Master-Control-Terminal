export type TransactionType =
  | "contribution"
  | "investment_buy"
  | "opening_position"
  | "investment_sell"
  | "transfer"
  | "dividend_interest"
  | "dividend_reinvestment"
  | "quantity_adjustment"
  | "currency_exchange"
  | "withdrawal";

export type AccountTransactionType = Exclude<TransactionType, "contribution">;

export interface ActivityRecord {
  id: number;
  transaction_date: string;
  account_name?: string;
  platform_name?: string;
  amount: number;
  currency: string;
  notes?: string;
}

export interface Contribution extends ActivityRecord {}

export interface AccountTransaction extends ActivityRecord {
  transaction_type: AccountTransactionType;
  source_platform_name?: string;
  instrument_id?: number;
  symbol?: string;
  broad_category?: string;
  precise_category?: string;
  quantity?: number;
  fees?: number;
  fee_currency?: string;
  source_amount?: number;
  source_currency?: string;
  funding_contributions?: FundingContribution[];
}

export interface FundingContribution {
  contribution_id: number;
  amount: number;
  platform_name?: string;
}

export interface ContributionFunding {
  id: number;
  platform_name: string;
  source_label: string;
  remaining_amount: number;
}

export interface FundingCashSource {
  platform_name: string;
  amount: number;
}

export interface Holding {
  id: string;
  as_of_date: string;
  account_name: string;
  platform_name?: string;
  instrument_id?: number;
  symbol: string;
  broad_category?: string;
  precise_category?: string;
  record_type: "holding" | "cash" | "unused" | string;
  quantity?: number;
  book_value: number;
  currency: string;
  average_price?: number;
  children?: Holding[];
}

export type Transaction = Omit<AccountTransaction, "transaction_type"> & {
  transaction_type: TransactionType;
};

export interface PaginatedTransactions {
  items: Transaction[];
  total: number;
  page: number;
  page_size: number;
}

export interface PaginatedAccountTransactions {
  items: AccountTransaction[];
  total: number;
  page: number;
  page_size: number;
}

export interface PaginatedPortfolioPL {
  items: PortfolioPLRow[];
  total: number;
  page: number;
  page_size: number;
}

export interface AccountPLSummary {
  account: string;
  book: number;
  market: number;
  pl: number;
  bookReporting: number;
  marketReporting: number;
  plReporting: number;
  plPct?: number | null;
}

export interface PortfolioSummary {
  investable_cash: PortfolioPLRow[];
  allocation: DistributionPoint[];
  account_pl: AccountPLSummary[];
}

export interface DistributionPoint {
  label: string;
  value: number;
}

export interface ContributionRoom {
  account: string;
  tax_year: string;
  total_room: number;
  used: number;
  remaining: number;
}

export interface ContributionLimitSetting {
  account: string;
  tax_year: string;
  unused_room: number;
  new_room: number;
  total_room: number;
}

export interface SymbolSearchResult {
  id?: number | null;
  symbol: string;
  provider_symbol: string;
  name?: string;
  exchange?: string;
  currency?: string;
  asset_type?: string;
  provider: string;
  broad_category?: string | null;
  precise_category?: string | null;
}

export interface PortfolioPLRow extends Holding {
  provider_symbol?: string;
  name?: string;
  current_price?: number;
  price_currency?: string;
  priced_at?: string;
  market_value?: number;
  unrealized_pl?: number;
  unrealized_pl_pct?: number;
  reporting_currency: string;
  fx_rate_to_reporting?: number;
  book_value_reporting?: number;
  market_value_reporting?: number;
  unrealized_pl_reporting?: number;
  price_status: string;
  manual_valuation_date?: string;
  asset_type?: string | null;
  children?: PortfolioPLRow[];
}

export interface TimeSeriesPoint {
  month: string;
  currency?: string;
  contributions: number;
  investments: number;
  withdrawals?: number;
  dividends?: number;
}

export interface CashRow {
  account_name: string;
  platform_name?: string | null;
  currency: string;
  amount: number;
}

export interface PortfolioHealth {
  missing_price: number;
  missing_quantity: number;
  stale: number;
  fx_missing?: number;
  negative_cash: CashRow[];
  idle_cash: CashRow[];
  prices_updated_at?: string | null;
}

export interface HistoryPoint {
  date: string;
  currency?: string;
  book_value: number;
  market_value: number;
  net_contributions: number;
}

export interface PortfolioTotals {
  book_value: number;
  market_value: number;
  unrealized_pl: number;
  unrealized_pl_pct?: number | null;
  investable_cash: number;
  currency?: string;
  fx_missing?: boolean;
}

export type MoverPeriod = "1W" | "1M" | "3M" | "6M" | "1Y" | "YTD";

export interface PortfolioMover {
  symbol: string;
  return_pct: number;
  end_date: string;
}

export interface PortfolioMovers {
  as_of: string;
  eligible: number;
  periods: Record<MoverPeriod, { gainers: PortfolioMover[]; losers: PortfolioMover[]; covered: number }>;
}

export interface PortfolioOverview {
  totals: PortfolioTotals;
  summary: PortfolioSummary;
  distribution: { sector: DistributionPoint[]; account: DistributionPoint[]; platform: DistributionPoint[] };
  health: PortfolioHealth;
  insights: {
    recorded_income: number | null;
    income_fx_missing: boolean;
    largest_holding: { symbol: string; share_pct: number } | null;
    top_three_pct: number | null;
    valued_positions: number;
    positions: number;
  };
}

export interface PriceRefreshResult {
  instrument_id: number;
  symbol: string;
  status: "ok" | "error" | string;
  error?: string;
}
