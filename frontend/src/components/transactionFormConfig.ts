import { AccountTransactionType } from "../types";

export const platformOptions = ["Wealthsimple", "EQ Bank", "CIBC", "Quest Trade", "Sun Life"];

export const accountTransactionOptions: { label: string; value: AccountTransactionType; hint: string }[] = [
  { label: "Buy", value: "investment_buy", hint: "Shares, funds or a GIC" },
  { label: "Opening investment", value: "opening_position", hint: "One you owned before tracking it here" },
  { label: "Sell", value: "investment_sell", hint: "Turn a holding into cash" },
  { label: "Transfer", value: "transfer", hint: "Move cash between platforms" },
  { label: "Dividend", value: "dividend_interest", hint: "Dividend or interest paid to you" },
  { label: "Reinvest", value: "dividend_reinvestment", hint: "Dividend used to buy more units" },
  { label: "Adjust units", value: "quantity_adjustment", hint: "Fix units after a split or a mistake" },
  { label: "Exchange", value: "currency_exchange", hint: "Change CAD to USD, or back" },
  { label: "Withdrawal", value: "withdrawal", hint: "Cash taken out of an account" },
];

export const categoryOptions: Record<string, string[]> = {
  Cash: ["Cash"],
  Bond: ["Bond", "GIC", "Money Market"],
  Balanced: ["Balanced", "Target Date Fund"],
  "All Equity": [
    "All Equity",
    "Canadian Equity",
    "US Equity",
    "International Equity",
    "Emerging Markets",
    "Stock",
    "REIT",
    "Gold ETF",
    "Crypto",
  ],
  Income: ["Dividend", "Interest"],
  Other: ["Other"],
};

export function preciseOptionsFor(broadCategory: string) {
  return categoryOptions[broadCategory] || [];
}
