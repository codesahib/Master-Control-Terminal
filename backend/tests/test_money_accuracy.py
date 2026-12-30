"""Numbers that used to be wrong: gain with deposits, past-year prices, holdings without units, room and funding."""
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.time import market_date
from app.db.session import Base
from app.models.models import HoldingSnapshot, Instrument, MarketPrice, PortfolioSnapshot, Transaction
from app.schemas.schemas import AccountTransactionCreate, ContributionCreate, HoldingDepositCreate, ManualValuationUpsert
from app.services import finance, market_data
from app.services.finance import (
    create_account_transaction, create_contribution, get_contribution_room, list_available_contributions,
    restore_all_data, seed_reference_data, update_account_transaction, upsert_contribution_limit, upsert_manual_valuation,
)
from app.services.portfolio import _portfolio_pl_rows, portfolio_history, portfolio_overview

WS = "Wealthsimple"


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_reference_data(session)
        yield session
    engine.dispose()


def deposit(db, day, amount, account="TFSA", platform=WS):
    return create_contribution(db, ContributionCreate(transaction_date=day, account_name=account, platform_name=platform, amount=amount))


def payload(kind, day, amount, platform=WS, account="TFSA", **extra):
    return AccountTransactionCreate(
        transaction_type=kind, transaction_date=day, account_name=account, platform_name=platform, amount=amount, **extra
    )


def trade(db, *args, **extra):
    return create_account_transaction(db, payload(*args, **extra))


def fund(db, kind, day, amount, **extra):
    return trade(db, kind, day, amount, symbol="FUND", is_custom_symbol=True, **extra)


def value_fund(db, day, amount):
    instrument_id = db.scalar(select(Instrument.id).where(Instrument.symbol == "FUND"))
    upsert_manual_valuation(db, ManualValuationUpsert(
        account_name="TFSA", platform_name=WS, instrument_id=instrument_id, market_value=amount, snapshot_date=day
    ))


def holdings(db, **filters):
    return {row["symbol"]: row for row in _portfolio_pl_rows(db, **filters) if row["record_type"] == "holding"}


def listed(db, symbol, price=None, currency="CAD"):
    instrument = db.scalar(select(Instrument).where(Instrument.symbol == symbol))
    instrument.currency = currency
    if price:
        db.add(MarketPrice(instrument_id=instrument.id, price=price, currency=currency, priced_at=datetime.now(timezone.utc)))
    db.commit()
    return instrument


# --- value history

def test_history_separates_deposits_from_gain_and_ends_on_the_live_value(db):
    today = market_date()
    start = today - timedelta(days=30)
    old = deposit(db, start - timedelta(days=5), 1000)
    old.created_at = datetime.now(timezone.utc) - timedelta(days=35)
    account_id = old.account_id
    db.add(PortfolioSnapshot(
        snapshot_date=start, account_id=account_id, book_value=1000, market_value=1000,
        created_at=datetime.now(timezone.utc) - timedelta(days=30),
    ))
    db.commit()
    # Entered today, dated before the first point: that point's value never included it.
    deposit(db, start - timedelta(days=1), 500)
    trade(db, "dividend_interest", today, 40)
    trade(db, "withdrawal", today, 200)

    first, last = portfolio_history(db)

    assert (first["date"], first["market_value"], first["net_contributions"]) == (start, 1000, 1000)
    assert (last["date"], last["market_value"], last["net_contributions"]) == (today, 1340, 1300)
    gain = (last["market_value"] - first["market_value"]) - (last["net_contributions"] - first["net_contributions"])
    assert gain == 40
    assert last["market_value"] == portfolio_overview(db)["totals"]["market_value"]


def test_history_counts_only_the_new_money_of_an_opening_investment(db):
    deposit(db, "2026-01-05", 1000).created_at = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)
    opening = fund(db, "opening_position", "2026-02-01", 5000, source_amount=1000, funding_cash_sources=[{"platform_name": WS, "amount": 1000}])
    opening.created_at = datetime(2026, 2, 1, 12, tzinfo=timezone.utc)
    account_id = opening.account_id
    db.add(PortfolioSnapshot(
        snapshot_date=date(2026, 2, 5), account_id=account_id, book_value=5000, market_value=8300,
        created_at=datetime(2026, 2, 5, 12, tzinfo=timezone.utc),
    ))
    db.add(PortfolioSnapshot(snapshot_date=market_date(), account_id=account_id, book_value=0, market_value=0))
    db.commit()
    assert portfolio_history(db)[-1]["net_contributions"] == 5000

    # It arrived already worth more: that gain was earned before the app was watching.
    fund(db, "investment_buy", "2026-02-10", 300)
    value_fund(db, "2026-02-15", 8300)
    value_fund(db, "2026-06-30", 8500)
    first, last = portfolio_history(db, days=3650)
    # The first point is after the arrival, so it already carries that gain and later ranges show no false loss.
    assert first["net_contributions"] == last["net_contributions"] == 5000 + (8300 - 5300)
    assert last["market_value"] - last["net_contributions"] == 200


# --- past years

def yahoo(closes, splits):
    days = pd.to_datetime(["2025-12-30", "2025-12-31", "2026-06-01", "2026-12-30"])
    frame = pd.concat({"Close": pd.DataFrame(closes, index=days), "Stock Splits": pd.DataFrame(splits, index=days)}, axis=1)

    class Yahoo:
        @staticmethod
        def download(symbols, **kwargs):
            assert kwargs["auto_adjust"] is False
            return frame

    return lambda: Yahoo


def past_year(db, monkeypatch):
    monkeypatch.setattr("app.services.portfolio.market_date", lambda: date(2026, 12, 30))
    trade(db, "investment_buy", "2025-03-01", 100, symbol="ABC", quantity=2)
    trade(db, "investment_buy", "2025-03-01", 100, symbol="USA", quantity=1, currency="USD")
    listed(db, "ABC", price=99)
    listed(db, "USA", price=500, currency="USD")


def test_past_year_uses_year_end_prices_fx_and_undoes_later_splits(db, monkeypatch):
    past_year(db, monkeypatch)
    monkeypatch.setattr(market_data, "_yf", yahoo(
        {"ABC": [9, 10, 30, 99], "USA": [140, 150, 300, 500], "CAD=X": [1.3, 1.25, 1.4, 1.5]},
        {"ABC": [0, 0, 3.0, 0], "USA": [0, 0, 0, 0], "CAD=X": [0, 0, 0, 0]},
    ))

    rows = holdings(db, year=2025)
    # Yahoo shows 10 after the 3-for-1 split of June 2026; on December 31 it traded at 30.
    assert (rows["ABC"]["current_price"], rows["ABC"]["market_value"], rows["ABC"]["price_status"]) == (30, 60, "ok")
    assert rows["USA"]["market_value_reporting"] == 150 * 1.25
    assert rows["ABC"]["priced_at"].date() == date(2025, 12, 31)
    assert holdings(db)["ABC"]["current_price"] == 99
    assert db.scalar(select(func.count(MarketPrice.id))) == 2  # viewing a past year saves nothing


def test_past_year_asks_again_for_a_symbol_that_failed_alone(db, monkeypatch):
    past_year(db, monkeypatch)
    nan, calls = float("nan"), []

    def flaky():
        calls.append(1)
        abc = [9, 10, 30, 99] if len(calls) > 1 else [nan] * 4
        return yahoo({"ABC": abc, "USA": [140, 150, 300, 500], "CAD=X": [1.3, 1.25, 1.4, 1.5]}, {"ABC": [0] * 4, "USA": [0] * 4, "CAD=X": [0] * 4})()

    monkeypatch.setattr(market_data, "_yf", flaky)
    assert holdings(db, year=2025)["ABC"]["current_price"] == 10
    assert len(calls) == 2


def test_past_year_never_falls_back_to_todays_price(db, monkeypatch):
    past_year(db, monkeypatch)  # Yahoo is blocked by conftest
    assert holdings(db, year=2025)["ABC"]["price_status"] == "missing"

    instrument = listed(db, "ABC")
    db.add(MarketPrice(instrument_id=instrument.id, price=12, currency="CAD", priced_at=datetime(2025, 12, 30, 21, tzinfo=timezone.utc)))
    db.commit()
    row = holdings(db, year=2025)["ABC"]
    assert (row["current_price"], row["price_status"]) == (12, "ok")


# --- holdings without units

def test_selling_a_whole_fund_for_a_profit_closes_it(db):
    fund(db, "investment_buy", "2026-01-05", 1000)
    fund(db, "investment_sell", "2026-02-05", 1200)
    assert holdings(db) == {}


def test_sale_removes_the_sold_share_of_the_book_when_the_value_is_known(db):
    fund(db, "investment_buy", "2026-01-05", 1000)
    value_fund(db, "2026-02-01", 1200)
    fund(db, "investment_sell", "2026-02-05", 600)
    row = holdings(db)["FUND"]
    assert (row["book_value"], row["market_value"], row["unrealized_pl"]) == (500, 600, 100)


def test_manual_value_moves_with_later_trades_and_old_values_are_kept(db, monkeypatch):
    monkeypatch.setattr("app.services.portfolio.market_date", lambda: date(2026, 12, 30))
    fund(db, "investment_buy", "2025-01-05", 1000)
    value_fund(db, "2025-12-31", 1100)
    fund(db, "investment_buy", "2026-03-05", 5000)
    fund(db, "investment_buy", "2026-03-06", 0, fees=5)  # a fee alone adds to the book, not to the value
    row = holdings(db)["FUND"]
    assert (row["book_value"], row["market_value"]) == (6005, 6100)

    value_fund(db, "2026-06-30", 6500)
    row = holdings(db)["FUND"]
    assert (row["market_value"], row["manual_valuation_date"]) == (6500, date(2026, 6, 30))
    assert holdings(db, year=2025)["FUND"]["market_value"] == 1100

    value_fund(db, "2026-06-30", 6400)  # same day: a correction, not a second value
    assert holdings(db)["FUND"]["market_value"] == 6400
    assert db.scalar(select(func.count(HoldingSnapshot.id))) == 2


def test_old_manual_value_never_changes_what_a_gic_sale_removes(db):
    fund(db, "investment_buy", "2026-01-05", 1000)
    value_fund(db, "2026-02-01", 1050)
    db.scalar(select(Instrument).where(Instrument.symbol == "FUND")).asset_type = "gic"
    db.commit()
    assert holdings(db)["FUND"]["market_value"] == 1000
    fund(db, "investment_sell", "2026-03-05", 1000)
    assert holdings(db) == {}


def test_buys_with_and_without_units_ask_for_a_value_instead_of_a_false_loss(db):
    trade(db, "investment_buy", "2026-01-05", 10000, symbol="ABC")
    trade(db, "investment_buy", "2026-01-06", 100, symbol="ABC", quantity=2)
    listed(db, "ABC", price=50)
    row = holdings(db)["ABC"]
    assert (row["price_status"], row["market_value"], row["unrealized_pl"]) == ("missing_quantity", None, None)

    trade(db, "quantity_adjustment", "2026-01-07", 0, symbol="ABC", quantity=200)
    row = holdings(db)["ABC"]
    assert (row["price_status"], row["market_value"]) == ("ok", 10100)


def test_past_year_without_a_value_shows_the_money_put_in(db, monkeypatch):
    monkeypatch.setattr("app.services.portfolio.market_date", lambda: date(2026, 12, 30))
    fund(db, "investment_buy", "2025-01-05", 1000)
    value_fund(db, "2026-06-30", 1300)
    row = holdings(db, year=2025)["FUND"]
    assert (row["market_value"], row["unrealized_pl"], row["price_status"]) == (1000, None, "at_cost")
    card = next(card for card in portfolio_overview(db, year=2025)["summary"]["account_pl"] if card["account"] == "TFSA")
    assert (card["marketReporting"], card["plPct"]) == (1000, None)
    assert holdings(db)["FUND"]["market_value"] == 1300


# --- adding money in one step

def add_money(db, day, amount, **changes):
    instrument_id = db.scalar(select(Instrument.id).where(Instrument.symbol == "FUND"))
    values = dict(transaction_date=day, account_name="TFSA", platform_name=WS, instrument_id=instrument_id, amount=amount)
    return finance.add_money_to_holding(db, HoldingDepositCreate(**{**values, **changes}))


def test_added_money_is_one_contribution_and_one_buy_and_raises_the_value(db):
    upsert_contribution_limit(db, "TFSA", "2026", 7000)
    deposit(db, "2026-01-05", 1000)
    fund(db, "investment_buy", "2026-01-05", 1000, funding_cash_sources=[{"platform_name": WS, "amount": 1000}])
    value_fund(db, "2026-02-01", 1100)

    contribution, buy = add_money(db, "2026-03-01", 500)

    assert (contribution.transaction_type.value, buy.transaction_type.value) == ("contribution", "investment_buy")
    rows = _portfolio_pl_rows(db)
    assert [(row["symbol"], row["book_value"], row["market_value"], row["unrealized_pl"]) for row in rows] == [("FUND", 1500, 1600, 100)]
    assert pools(db) == {}  # nothing is left as loose cash
    assert {row["account"]: row["used"] for row in get_contribution_room(db, 2026)}["TFSA"] == 1500

    value_fund(db, "2026-04-01", 1700)
    add_money(db, "2026-04-01", 300)  # value typed first, money added later the same day
    assert holdings(db)["FUND"]["market_value"] == 2000
    add_money(db, "2026-03-15", 200)  # entered late: the April value already included it
    assert holdings(db)["FUND"]["market_value"] == 2000
    value_fund(db, "2026-04-01", 2100)  # what you type always wins
    assert holdings(db)["FUND"]["market_value"] == 2100


def test_added_money_is_refused_for_other_holdings_and_saves_nothing(db):
    fund(db, "investment_buy", "2026-01-05", 1000)
    trade(db, "investment_buy", "2026-01-05", 100, symbol="ABC", quantity=2)
    before = db.scalar(select(func.count(Transaction.id)))
    with pytest.raises(ValueError, match="not valued by hand"):
        add_money(db, "2026-02-01", 50, instrument_id=db.scalar(select(Instrument.id).where(Instrument.symbol == "ABC")))
    with pytest.raises(LookupError):
        add_money(db, "2026-02-01", 50, platform_name="EQ Bank")
    db.rollback()
    assert db.scalar(select(func.count(Transaction.id))) == before


# --- room, funding, restore

def test_fhsa_excess_lowers_next_years_room(db, monkeypatch):
    monkeypatch.setattr(finance, "market_date", lambda: date(2026, 6, 1))
    for year in ("2025", "2026"):
        upsert_contribution_limit(db, "FHSA", year, 8000)
    deposit(db, "2025-11-05", 10000, account="FHSA")  # CRA example: $2,000 over leaves $6,000 for 2026
    room = {row["account"]: row for row in get_contribution_room(db, 2026)}["FHSA"]
    assert (room["total_room"], room["remaining"]) == (6000, 6000)


def test_new_year_room_counts_before_the_server_restarts(db, monkeypatch):
    for account in ("RRSP", "TFSA", "FHSA"):
        upsert_contribution_limit(db, account, "2026", 7000)
    monkeypatch.setattr(finance, "market_date", lambda: date(2027, 1, 1))
    live = get_contribution_room(db, 2027)
    assert {row["account"]: row["total_room"] for row in live} == {"RRSP": 7000, "TFSA": 14000, "FHSA": 15000}
    finance.seed_contribution_limits(db, today=date(2027, 1, 1))
    assert get_contribution_room(db, 2027) == live


def pools(db, transaction=None):
    return {row["platform_name"]: row["remaining_amount"] for row in list_available_contributions(db, "TFSA", transaction)}


def test_transfer_without_funding_moves_cash_instead_of_copying_it(db):
    deposit(db, "2026-01-05", 1000)
    transfer = trade(db, "transfer", "2026-01-06", 400, platform="EQ Bank", source_platform_name=WS)
    assert pools(db) == {WS: 600, "EQ Bank": 400}
    assert pools(db, transfer)[WS] == 1000  # editing the transfer can use its own cash again


def test_editing_a_funded_buy_still_works_after_an_unfunded_transfer(db):
    deposit(db, "2026-01-05", 1000)
    funding = [{"platform_name": WS, "amount": 1000}]
    buy = fund(db, "investment_buy", "2026-01-06", 1000, funding_cash_sources=funding)
    fund(db, "investment_sell", "2026-02-06", 1000)
    trade(db, "transfer", "2026-02-07", 1000, platform="EQ Bank", source_platform_name=WS)
    edited = payload("investment_buy", "2026-01-06", 1000, symbol="FUND", is_custom_symbol=True, notes="edited", funding_cash_sources=funding)
    assert update_account_transaction(db, buy.id, edited).notes == "edited"


@pytest.mark.parametrize("data", [{}, {"accounts": []}, {"accounts": [{"id": 1, "name": "TFSA"}]}, {"transactions": []}])
def test_restore_refuses_a_backup_without_accounts_or_transactions(db, data):
    deposit(db, "2026-01-05", 1000)
    with pytest.raises(ValueError, match="nothing was changed"):
        restore_all_data(db, {"data": data})
    assert db.scalar(select(func.count(Transaction.id))) == 1
