from calendar import monthrange
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.core.time import market_date
from app.services.market_data import GIC_ASSET_TYPE, fetch_adjusted_history
from app.services.portfolio import list_holdings

MAX_CLOSE_GAP = timedelta(days=7)


def _months_before(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def portfolio_movers(db: Session, year: int | None = None):
    today = market_date()
    as_of = date(year, 12, 31) if year is not None and year < today.year else today
    cutoffs = {
        "1W": as_of - timedelta(weeks=1),
        "1M": _months_before(as_of, 1),
        "3M": _months_before(as_of, 3),
        "6M": _months_before(as_of, 6),
        "1Y": _months_before(as_of, 12),
        "YTD": date(as_of.year - 1, 12, 31),
    }
    listings = {}
    for row in list_holdings(db, year=year):
        provider_symbol = row.get("provider_symbol")
        if provider_symbol and row["quantity"] and row["asset_type"] not in {"manual", GIC_ASSET_TYPE}:
            listings[provider_symbol] = row["symbol"]

    history = (
        fetch_adjusted_history(tuple(sorted(listings)), min(cutoffs.values()) - MAX_CLOSE_GAP, as_of)
        if listings else {}
    )
    periods = {}
    for period, cutoff in cutoffs.items():
        ranked = []
        for provider_symbol, symbol in listings.items():
            closes = history.get(provider_symbol, {})
            start = max((day for day in closes if cutoff - MAX_CLOSE_GAP <= day <= cutoff), default=None)
            end = max((day for day in closes if as_of - MAX_CLOSE_GAP <= day <= as_of), default=None)
            if start is None or end is None or start >= end:
                continue
            change = round((closes[end] / closes[start] - 1) * 100, 2)
            ranked.append({"symbol": symbol, "return_pct": change, "end_date": end})

        gainers = sorted(
            (row for row in ranked if row["return_pct"] > 0),
            key=lambda row: (-row["return_pct"], row["symbol"]),
        )
        losers = sorted(
            (row for row in ranked if row["return_pct"] < 0),
            key=lambda row: (row["return_pct"], row["symbol"]),
        )
        periods[period] = {"gainers": gainers[:5], "losers": losers[:5], "covered": len(ranked)}
    return {"as_of": as_of, "eligible": len(listings), "periods": periods}
