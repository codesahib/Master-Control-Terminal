from datetime import date

from app.services import portfolio_movers as movers


def test_movers_rank_listings_by_direction_and_require_history_near_both_ends(monkeypatch):
    as_of = date(2026, 5, 31)  # Sunday, with April 30 as the one-month cutoff.
    monkeypatch.setattr(movers, "market_date", lambda: as_of)

    def holding(symbol, quantity=1, asset_type=None):
        return {"provider_symbol": symbol, "symbol": symbol, "quantity": quantity, "asset_type": asset_type}

    holdings = [
        *(holding(symbol) for symbol in "ABCDEFGHIJKLMN"),
        holding("A"), holding("SOLD", quantity=0), holding("MANUAL", asset_type="manual"),
    ]
    monkeypatch.setattr(movers, "list_holdings", lambda db, year: holdings)

    def history(symbols, start, end):
        assert symbols == tuple("ABCDEFGHIJKLMN")
        assert start == date(2025, 5, 24)
        assert end == as_of
        closes = (120, 110, 105, 104, 103, 102, 100, 80, 83, 85, 90, 96, 99)
        result = {
            symbol: {date(2026, 4, 30): 100, date(2026, 5, 22): 120, date(2026, 5, 29): close}
            for symbol, close in zip("ABCDEFGHIJKLM", closes, strict=True)
        }
        result["N"] = {date(2026, 5, 1): 100, date(2026, 5, 29): 500}
        return result

    monkeypatch.setattr(movers, "fetch_adjusted_history", history)
    result = movers.portfolio_movers(None)

    assert result["eligible"] == 14
    assert list(result["periods"]) == ["1W", "1M", "3M", "6M", "1Y", "YTD"]
    monthly = result["periods"]["1M"]
    assert monthly["covered"] == 13
    assert [(row["symbol"], row["return_pct"]) for row in monthly["gainers"]] == [
        ("A", 20), ("B", 10), ("C", 5), ("D", 4), ("E", 3),
    ]
    assert [row["symbol"] for row in monthly["losers"]] == ["H", "I", "J", "K", "L"]
    assert result["periods"]["1W"]["gainers"] == []
    assert result["periods"]["1Y"]["covered"] == 0
