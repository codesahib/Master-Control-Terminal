from datetime import date
from decimal import Decimal

import pytest
from fastapi.encoders import jsonable_encoder
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db.session import Base
from app.models.models import Account, ContributionLimit, Platform, Transaction, TransactionFunding, TransactionType
from app.schemas.schemas import AccountTransactionCreate, ContributionCreate, ManualValuationUpsert
from app.services.finance import (
    create_account_transaction, create_contribution, delete_transaction, export_all_data,
    get_all_contribution_room, get_contribution_room, list_available_contributions,
    list_contribution_limits, restore_all_data, update_account_transaction, upsert_manual_valuation,
)
from app.services.portfolio import list_holdings, portfolio_pl, timeseries


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        account = Account(name="RRSP")
        session.add_all([account, Platform(canonical_name="Sun Life"), Platform(canonical_name="Other")])
        session.flush()
        for year in range(2023, 2027):
            session.add(ContributionLimit(account_id=account.id, tax_year=str(year), new_room=20000))
        session.commit()
        for day, amount in [
            ("2023-12-31", 3241.80), ("2024-02-28", 621.65), ("2024-12-31", 2238.59),
            ("2024-12-31", 3256.45), ("2025-01-09", 1848.20), ("2025-10-10", 177.09),
            ("2025-12-31", 1897.50), ("2026-02-28", 1997.26),
        ]:
            create_contribution(session, ContributionCreate(
                transaction_date=day, account_name="RRSP", platform_name="Sun Life", amount=amount,
            ))
        yield session
    engine.dispose()


def opening(**overrides):
    values = dict(
        transaction_type="opening_position", transaction_date="2026-03-31", account_name="RRSP",
        platform_name="Sun Life", symbol="SUNLIFE-RRSP", is_custom_symbol=True,
        instrument_name="Sun Life consolidated RRSP", broad_category="Other", precise_category="Other",
        amount=29503.02, source_amount=15278.54, currency="CAD", source_currency="CAD",
        funding_cash_sources=[{"platform_name": "Sun Life", "amount": 15278.54}],
    )
    values.update(overrides)
    return AccountTransactionCreate(**values)


def room_snapshot(db):
    return {
        "limits": list_contribution_limits(db),
        "annual": {year: get_contribution_room(db, year) for year in range(2023, 2027)},
        "all": get_all_contribution_room(db),
    }


def test_opening_preserves_every_year_and_reconciles_cash_valuation_backup_and_delete(db):
    before_room = room_snapshot(db)
    contributions = list(db.execute(select(Transaction.id, Transaction.amount, Transaction.transaction_date)))
    flows = timeseries(db)
    txn = create_account_transaction(db, opening())

    assert room_snapshot(db) == before_room
    assert list(db.execute(select(Transaction.id, Transaction.amount, Transaction.transaction_date)
                           .where(Transaction.transaction_type == TransactionType.contribution))) == contributions
    assert timeseries(db) == flows  # Historical stock is not a new money flow.
    assert list_available_contributions(db, "RRSP") == []
    assert db.scalar(select(func.sum(TransactionFunding.amount))) == Decimal("15278.54")
    holdings = list_holdings(db, account="RRSP")
    assert len(holdings) == 1
    assert holdings[0]["book_value"] == 29503.02
    assert holdings[0]["quantity"] is None
    assert portfolio_pl(db, account="RRSP")[0]["market_value"] is None

    for value, expected_pl in [(40000, 10496.98), (0, -29503.02)]:
        upsert_manual_valuation(db, ManualValuationUpsert(
            account_name="RRSP", platform_name="Sun Life", instrument_id=txn.instrument_id,
            broad_category="Other", precise_category="Other", market_value=value, snapshot_date=date(2026, 3, 31),
        ))
        row = portfolio_pl(db, account="RRSP")[0]
        assert row["market_value"] == value
        assert row["unrealized_pl"] == expected_pl
        assert room_snapshot(db) == before_room

    txn_id = txn.id
    backup = jsonable_encoder(export_all_data(db))
    restore_all_data(db, {"data": backup})
    assert room_snapshot(db) == before_room
    assert list_available_contributions(db, "RRSP") == []
    assert portfolio_pl(db, account="RRSP")[0]["unrealized_pl"] == -29503.02

    update_account_transaction(db, txn_id, opening(amount=30000))
    assert list_holdings(db, account="RRSP")[0]["book_value"] == 30000
    assert list_available_contributions(db, "RRSP") == []
    assert room_snapshot(db) == before_room

    delete_transaction(db, txn_id, contribution=False)
    assert list_holdings(db, account="RRSP")[0]["symbol"] == "Cash"
    assert list_available_contributions(db, "RRSP")[0]["remaining_amount"] == 15278.54
    assert room_snapshot(db) == before_room


def test_opening_without_existing_cash_does_not_spend_contributions(db):
    create_account_transaction(db, opening(source_amount=0, funding_cash_sources=[]))
    assert list_available_contributions(db, "RRSP")[0]["remaining_amount"] == 15278.54
    rows = {r["symbol"]: r for r in list_holdings(db, account="RRSP")}
    assert rows["Cash"]["book_value"] == 15278.54
    assert rows["SUNLIFE-RRSP"]["book_value"] == 29503.02


@pytest.mark.parametrize("changes, error", [
    ({"funding_cash_sources": []}, "funding must equal"),
    ({"source_amount": 100, "funding_cash_sources": [{"platform_name": "Sun Life", "amount": 90}]}, "funding must equal"),
    ({"platform_name": "Other"}, "holding platform"),
    ({"transaction_date": "2025-01-01"}, "after the opening date"),
    ({"currency": "USD", "source_currency": "USD"}, "holding currency"),
    ({"source_amount": 16000, "funding_cash_sources": [{"platform_name": "Sun Life", "amount": 16000}]}, "only"),
])
def test_opening_rejects_inconsistent_or_unavailable_funding(db, changes, error):
    with pytest.raises(ValueError, match=error):
        create_account_transaction(db, opening(**changes))
    assert db.scalar(select(func.count()).select_from(TransactionFunding)) == 0
    assert list_available_contributions(db, "RRSP")[0]["remaining_amount"] == 15278.54


@pytest.mark.parametrize("changes", [
    {"source_amount": None}, {"amount": 0}, {"quantity": 1}, {"fees": 1},
    {"source_currency": "USD"}, {"source_platform_name": "Other"}, {"symbol": None},
])
def test_opening_requires_explicit_cash_and_a_manually_valued_position(changes):
    with pytest.raises(ValueError, match="opening investments"):
        opening(**changes)
