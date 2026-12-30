from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.core.time import as_utc, market_date, market_day_start, utcnow
from app.models.models import (
    Account,
    Category,
    HoldingSnapshot,
    Instrument,
    MarketPrice,
    Platform,
    PortfolioSnapshot,
    Transaction,
    TransactionType,
)
from app.services.market_data import GIC_ASSET_TYPE, MAX_CLOSE_GAP, latest_fx_rate, latest_prices, prices_on

PRICED_STATUSES = {"ok", "stale"}
# A past year with no saved value: shown at the money put in, and left out of gains.
AT_COST = "at_cost"
QUANTITY_EPSILON = 1e-8
TIMESERIES_FIELDS = {
    TransactionType.contribution: ("contributions", 1),
    TransactionType.investment_buy: ("investments", 1),
    TransactionType.dividend_reinvestment: ("investments", 1),
    TransactionType.investment_sell: ("investments", -1),
    TransactionType.withdrawal: ("withdrawals", 1),
    TransactionType.dividend_interest: ("dividends", 1),
}


def portfolio_summary(db: Session, year=None):
    return _summary(_portfolio_pl_rows(db, year=year), _account_names(db))


def _past_year_end(year: int | None) -> date | None:
    return date(year, 12, 31) if year is not None and year < market_date().year else None


def _market(db: Session, year: int | None):
    """(prices, USD/CAD, stale cutoff) for a view: now, or December 31 for a past year."""
    year_end = _past_year_end(year)
    if year_end:
        return *prices_on(db, year_end), market_day_start(year_end - MAX_CLOSE_GAP)
    return latest_prices(db), latest_fx_rate(db), utcnow() - timedelta(hours=24)


def portfolio_overview(db: Session, year=None, category_level: str = "precise", currency: str = "CAD"):
    market = _market(db, year)
    usd_cad_rate = market[1]
    reporting = _effective_currency(currency, usd_cad_rate)
    rows = _portfolio_pl_rows(db, year=year, currency=currency, market=market)
    summary = _summary(rows, _account_names(db))
    converted = [row for row in rows if row["book_value_reporting"] is not None]
    priced = [row for row in converted if row["record_type"] != "cash" and row["price_status"] in PRICED_STATUSES]
    priced_book = sum(row["book_value_reporting"] for row in priced)
    unrealized_pl = sum(row["unrealized_pl_reporting"] or 0 for row in priced)
    return {
        "totals": {
            "currency": reporting,
            # No stored USD/CAD rate: USD was requested (values fall back to CAD) or USD rows could not be converted.
            "fx_missing": usd_cad_rate is None and (currency != "CAD" or any(row["fx_missing"] for row in rows)),
            "book_value": round(sum(row["book_value_reporting"] for row in converted), 2),
            "market_value": round(sum(_reporting_value(row) for row in converted), 2),
            "unrealized_pl": round(unrealized_pl, 2),
            "unrealized_pl_pct": round(unrealized_pl / priced_book * 100, 2) if priced_book else None,
            "investable_cash": round(sum(row["book_value_reporting"] or 0 for row in summary["investable_cash"]), 2),
        },
        "summary": summary,
        "distribution": {
            group_by: _allocation(rows, _label(group_by, category_level)) for group_by in ("sector", "account", "platform")
        },
        "health": _health(db, rows),
        "insights": {
            **_holding_insights(rows),
            **_income_insights(db, year, reporting, usd_cad_rate),
        },
    }


def _holding_insights(rows: list[dict]):
    holdings = [row for row in rows if row["record_type"] != "cash"]
    valued = [row for row in holdings if row["market_value_reporting"] is not None]
    values_by_symbol = {}
    for row in valued:
        symbol = row["symbol"]
        values_by_symbol[symbol] = values_by_symbol.get(symbol, 0.0) + row["market_value_reporting"]
    ranked = sorted(
        ((symbol, value) for symbol, value in values_by_symbol.items() if value > 0),
        key=lambda item: (-item[1], item[0]),
    )
    total = sum(value for _, value in ranked)
    largest = None
    top_three_pct = None
    if ranked:
        symbol, value = ranked[0]
        largest = {"symbol": symbol, "share_pct": round(value / total * 100, 2)}
        top_three_pct = round(sum(value for _, value in ranked[:3]) / total * 100, 2)
    return {
        "largest_holding": largest,
        "top_three_pct": top_three_pct,
        "valued_positions": len(valued),
        "positions": len(holdings),
    }


def _income_insights(db: Session, year: int | None, reporting: str, usd_cad_rate: float | None):
    end = _past_year_end(year) or market_date()
    query = (
        select(Transaction.currency, func.sum(Transaction.amount))
        .where(Transaction.transaction_type == TransactionType.dividend_interest, Transaction.transaction_date <= end)
        .group_by(Transaction.currency)
    )
    if year is not None:
        query = query.where(Transaction.transaction_date >= date(year, 1, 1))
    amounts = [_convert(amount, currency or "CAD", reporting, usd_cad_rate) for currency, amount in db.execute(query)]
    converted = [amount for amount in amounts if amount is not None]
    return {
        "recorded_income": round(sum(converted), 2) if converted or not amounts else None,
        "income_fx_missing": None in amounts,
    }


def portfolio_health(db: Session, year=None):
    return _health(db, _portfolio_pl_rows(db, year=year))


def portfolio_history(db: Session, days: int = 365, currency: str = "CAD"):
    usd_cad_rate = latest_fx_rate(db)
    reporting = _effective_currency(currency, usd_cad_rate)
    today = market_date()
    points = [
        (day, float(book or 0), float(market or 0), as_utc(saved_at))
        for day, book, market, saved_at in db.execute(
            select(
                PortfolioSnapshot.snapshot_date,
                func.sum(PortfolioSnapshot.book_value),
                func.sum(PortfolioSnapshot.market_value),
                func.max(PortfolioSnapshot.created_at),
            )
            .where(PortfolioSnapshot.snapshot_date >= today - timedelta(days=days), PortfolioSnapshot.snapshot_date < today)
            .group_by(PortfolioSnapshot.snapshot_date)
            .order_by(PortfolioSnapshot.snapshot_date)
        )
    ]
    if db.scalar(select(PortfolioSnapshot.id).limit(1)):
        # Today is worked out live, so the last point always matches the headline value.
        totals = _account_totals(db).values()
        points.append((today, sum(book for book, _ in totals), sum(market for _, market in totals), utcnow()))
    flows = _external_flows(db, usd_cad_rate)
    return [
        {
            "date": day,
            "book_value": _convert(book, "CAD", reporting, usd_cad_rate),
            "market_value": _convert(market, "CAD", reporting, usd_cad_rate),
            # Only what the saved value could include: dated by that day and already entered when it was saved.
            "net_contributions": _convert(
                sum(amount for flow_day, entered_at, amount in flows if flow_day <= day and entered_at <= saved_at),
                "CAD", reporting, usd_cad_rate,
            ),
            "currency": reporting,
        }
        for day, book, market, saved_at in points
    ]


def _external_flows(db: Session, usd_cad_rate: float | None):
    """(date, entered at, CAD amount) for money that came into or left the portfolio."""
    flows = []

    def add(day, txn, value):
        # ponytail: USD flows use the latest rate, like the rest of the history; store FX per day if exact returns matter.
        converted = _convert(value, txn.currency or "CAD", "CAD", usd_cad_rate)
        if converted is not None:
            flows.append((day, as_utc(txn.created_at), converted))

    opened = set()
    for txn in db.scalars(
        select(Transaction)
        .where(Transaction.transaction_type.in_(
            [TransactionType.contribution, TransactionType.withdrawal, TransactionType.opening_position]
        ))
        .order_by(Transaction.transaction_date, Transaction.id)
    ):
        amount = float(txn.amount)
        if txn.transaction_type == TransactionType.contribution:
            add(txn.transaction_date, txn, amount)
        elif txn.transaction_type == TransactionType.withdrawal:
            add(txn.transaction_date, txn, -amount)
        else:
            add(txn.transaction_date, txn, amount - float(txn.source_amount or 0))  # the rest was already recorded as cash
            position = (txn.account_id, txn.platform_id, txn.instrument_id)
            if position not in opened:
                opened.add(position)
                add(txn.transaction_date, txn, _gain_before_tracking(db, txn))
    return flows


def _gain_before_tracking(db: Session, opening: Transaction) -> float:
    """What an existing investment had already gained by its first manual value (0 without one).

    It arrived with that gain, so the portfolio did not earn it while the app was watching. It counts from the
    opening date: the first value kept can be later than the first one entered, because old values used to be replaced.
    """
    first = db.scalars(
        select(HoldingSnapshot)
        .where(
            HoldingSnapshot.record_type == "holding",
            HoldingSnapshot.account_id == opening.account_id,
            HoldingSnapshot.instrument_id == opening.instrument_id,
            (HoldingSnapshot.platform_id == opening.platform_id) | HoldingSnapshot.platform_id.is_(None),
            HoldingSnapshot.snapshot_date >= opening.transaction_date,
        )
        .order_by(HoldingSnapshot.snapshot_date, HoldingSnapshot.id)
        .limit(1)
    ).first()
    if not first:
        return 0.0
    # Until that value the holding counted at book: the opening plus any trades so far.
    trades = [
        (txn.transaction_date, txn.transaction_type == TransactionType.investment_sell, float(txn.amount), float(txn.fees or 0))
        for txn in db.scalars(
            select(Transaction)
            .where(
                Transaction.account_id == opening.account_id,
                Transaction.platform_id == opening.platform_id,
                Transaction.instrument_id == opening.instrument_id,
                Transaction.transaction_type.in_(
                    [TransactionType.opening_position, TransactionType.investment_buy, TransactionType.investment_sell]
                ),
                Transaction.transaction_date <= first.snapshot_date,
            )
            .order_by(Transaction.transaction_date, Transaction.id)
        )
    ]
    book, _ = _replay_without_units(trades, [])
    return float(first.market_value) - book


def _account_totals(db: Session) -> dict[int, list[float]]:
    """Current CAD [book, market] per account."""
    totals = {}
    for row in _portfolio_pl_rows(db):
        if row["book_value_reporting"] is None:
            continue
        account_totals = totals.setdefault(row["account_id"], [0.0, 0.0])
        account_totals[0] += row["book_value_reporting"]
        account_totals[1] += _reporting_value(row)
    return totals


def record_portfolio_snapshots(db: Session) -> None:
    """Upsert today's (Toronto day) CAD book/market totals per account. Called after every price refresh."""
    today = market_date()
    for account_id, (book_value, market_value) in _account_totals(db).items():
        snapshot = db.scalar(
            select(PortfolioSnapshot).where(PortfolioSnapshot.snapshot_date == today, PortfolioSnapshot.account_id == account_id)
        )
        if not snapshot:
            snapshot = PortfolioSnapshot(snapshot_date=today, account_id=account_id, currency="CAD")
            db.add(snapshot)
        snapshot.book_value = round(book_value, 2)
        snapshot.market_value = round(market_value, 2)
        snapshot.created_at = utcnow()  # a later refresh that day also sees later entries
    db.commit()


def _account_names(db: Session):
    return list(db.scalars(select(Account.name).order_by(Account.name)))


def _reporting_value(row: dict):
    """CAD market value, falling back to CAD book value when the row has no price."""
    return row["market_value_reporting"] if row["market_value_reporting"] is not None else row["book_value_reporting"]


def _summary(rows: list[dict], account_names: list[str]):
    account_pl = []
    for account_name in account_names:
        totals = {
            "book": 0.0,
            "market": 0.0,
            "pl": 0.0,
            "bookReporting": 0.0,
            "marketReporting": 0.0,
            "plReporting": 0.0,
        }
        for row in rows:
            if row["account_name"] != account_name:
                continue
            if row["price_status"] == AT_COST:
                totals["market"] += float(row["market_value"])
                totals["marketReporting"] += float(row["market_value_reporting"] or 0)
            if row["price_status"] not in PRICED_STATUSES:
                continue
            totals["book"] += float(row["book_value"])
            totals["market"] += float(row.get("market_value") or 0)
            totals["pl"] += float(row.get("unrealized_pl") or 0)
            totals["bookReporting"] += float(row.get("book_value_reporting") or 0)
            totals["marketReporting"] += float(row.get("market_value_reporting") or 0)
            totals["plReporting"] += float(row.get("unrealized_pl_reporting") or 0)
        account_pl.append(
            {
                "account": account_name,
                **totals,
                "plPct": (totals["plReporting"] / totals["bookReporting"] * 100) if totals["bookReporting"] else None,
            }
        )

    return {
        "investable_cash": [row for row in rows if row["record_type"] == "cash" and row["book_value"] > 0],
        "allocation": _allocation(rows, _label("sector")),
        "account_pl": account_pl,
    }


def _label(group_by: str, category_level: str = "precise"):
    if group_by == "sector":
        if category_level == "broad":
            return lambda row: row.get("broad_category")
        return lambda row: row.get("precise_category") or row.get("broad_category")
    key = "account_name" if group_by == "account" else "platform_name"
    return lambda row: row.get(key)


def _allocation(rows: list[dict], label_of):
    """Allocation by label: reporting-currency market value (book when unpriced)."""
    totals = {}
    for row in rows:
        value = _reporting_value(row)
        if value is None:
            continue  # no FX rate: counted in health.fx_missing
        label = label_of(row) or "Uncategorized"
        totals[label] = totals.get(label, 0.0) + value
    return [
        {"label": label, "value": round(value, 2)}
        for label, value in sorted(totals.items(), key=lambda item: item[1], reverse=True)
        if round(value, 2) > 0
    ]


def _health(db: Session, rows: list[dict]):
    holdings = [row for row in rows if row["record_type"] != "cash"]
    cash_rows = [row for row in rows if row["record_type"] == "cash"]

    def cash(row):
        return {
            "account_name": row["account_name"],
            "platform_name": row["platform_name"],
            "currency": row["currency"],
            "amount": row["book_value"],
        }

    return {
        "missing_price": sum(row["price_status"] in {"missing", "currency_mismatch"} for row in holdings),
        "missing_quantity": sum(row["price_status"] == "missing_quantity" for row in holdings),
        "stale": sum(row["price_status"] == "stale" for row in holdings),
        "fx_missing": sum(bool(row.get("fx_missing")) for row in rows),
        "negative_cash": [cash(row) for row in cash_rows if row["book_value"] < 0],
        "idle_cash": [cash(row) for row in cash_rows if row["book_value"] > 0],
        "prices_updated_at": db.scalar(select(func.max(MarketPrice.priced_at))),
    }


def sort_pl_rows(rows: list[dict], sort_by: str = "symbol", sort_direction: str = "desc"):
    reverse = sort_direction == "desc"
    if sort_by == "symbol":
        return sorted(rows, key=lambda row: row["symbol"].lower(), reverse=reverse)
    # Cross-currency comparisons use the CAD reporting values; rows without a value go last.
    field = {"market_value": "market_value_reporting", "unrealized_pl": "unrealized_pl_reporting"}.get(sort_by, sort_by)
    present = [row for row in rows if row.get(field) is not None]
    missing = [row for row in rows if row.get(field) is None]
    return sorted(present, key=lambda row: row[field], reverse=reverse) + missing


def list_holdings(db: Session, account=None, year=None):
    as_of_date = _past_year_end(year) or market_date()
    source_platform = aliased(Platform)
    q = (
        select(
            Transaction,
            Account,
            Platform,
            source_platform,
            Instrument,
            Category,
        )
        .outerjoin(Account, Transaction.account_id == Account.id)
        .outerjoin(Platform, Transaction.platform_id == Platform.id)
        .outerjoin(source_platform, Transaction.source_platform_id == source_platform.id)
        .outerjoin(Instrument, Transaction.instrument_id == Instrument.id)
        .outerjoin(Category, Transaction.category_id == Category.id)
        .where(Transaction.transaction_date <= as_of_date)
        .order_by(Transaction.transaction_date, Transaction.id)
    )
    if account:
        q = q.where(func.lower(Account.name) == account.lower())

    cash = {}
    positions = {}

    def cash_row(account_row, platform, currency):
        cash_key = (account_row.id, platform.id if platform else None, currency)
        return cash.setdefault(
            cash_key,
            {
                "account_name": account_row.name,
                "platform_name": platform.canonical_name if platform else None,
                "currency": currency,
                "book_value": 0.0,
            },
        )

    def adjust_cash(account_row, platform, currency, amount):
        cash_row(account_row, platform, currency)["book_value"] += amount

    for txn, account_row, platform, source_platform_row, instrument, category in db.execute(q):
        if not account_row:
            continue

        currency = txn.currency or "CAD"
        cash_row(account_row, platform, currency)
        fee_currency = txn.fee_currency or currency
        fees = float(txn.fees or 0)

        if txn.transaction_type == TransactionType.contribution:
            adjust_cash(account_row, platform, currency, float(txn.amount))
            continue
        if txn.transaction_type == TransactionType.withdrawal:
            adjust_cash(account_row, platform, currency, -float(txn.amount))
            adjust_cash(account_row, platform, fee_currency, -fees)
            continue
        if txn.transaction_type == TransactionType.dividend_interest:
            adjust_cash(account_row, platform, currency, float(txn.amount))
            adjust_cash(account_row, platform, fee_currency, -fees)
            continue
        if txn.transaction_type == TransactionType.transfer:
            if source_platform_row:
                adjust_cash(account_row, source_platform_row, currency, -float(txn.amount))
                adjust_cash(account_row, source_platform_row, fee_currency, -fees)
                adjust_cash(account_row, platform, currency, float(txn.amount))
            continue
        if txn.transaction_type == TransactionType.currency_exchange:
            adjust_cash(account_row, platform, txn.source_currency or "CAD", -float(txn.source_amount or 0))
            adjust_cash(account_row, platform, fee_currency, -fees)
            adjust_cash(account_row, platform, currency, float(txn.amount))
            continue
        if txn.transaction_type not in {
            TransactionType.investment_buy,
            TransactionType.opening_position,
            TransactionType.investment_sell,
            TransactionType.dividend_reinvestment,
            TransactionType.quantity_adjustment,
        }:
            continue

        amount = float(txn.amount)
        if txn.transaction_type in {TransactionType.investment_buy, TransactionType.opening_position}:
            cash_currency = txn.source_currency or currency
            cash_amount = float(txn.source_amount if txn.source_amount is not None else txn.amount)
            adjust_cash(account_row, platform, cash_currency, -cash_amount)
        elif txn.transaction_type == TransactionType.dividend_reinvestment and txn.source_amount is not None:
            adjust_cash(account_row, platform, txn.source_currency or currency, -float(txn.source_amount))
        elif txn.transaction_type == TransactionType.investment_sell:
            adjust_cash(account_row, platform, currency, amount)
        adjust_cash(account_row, platform, fee_currency, -fees)

        position_key = (account_row.id, platform.id if platform else None, instrument.id if instrument else None, currency)
        position = positions.setdefault(
            position_key,
            {
                "instrument_id": instrument.id if instrument else None,
                "account_name": account_row.name,
                "platform_name": platform.canonical_name if platform else None,
                "currency": currency,
                "symbol": instrument.symbol if instrument else "Unspecified",
                "provider_symbol": instrument.provider_symbol if instrument else None,
                "name": instrument.name if instrument else None,
                "asset_type": instrument.asset_type if instrument else None,
                "category_id": None,
                "broad_category": None,
                "precise_category": None,
                "quantity": 0.0,
                "book_value": 0.0,
                "has_quantity": False,
                "trades_without_units": [],
                "units_adjusted": False,
            },
        )
        if txn.quantity is None and (amount or fees) and txn.transaction_type != TransactionType.quantity_adjustment:
            position["trades_without_units"].append(
                (txn.transaction_date, txn.transaction_type == TransactionType.investment_sell, amount, fees)
            )
        if category:
            position["category_id"] = category.id
            position["broad_category"] = category.broad
            position["precise_category"] = category.precise

        # Quantities are rounded to the DB scale (8 dp) so float drift never leaves ghost holdings.
        if txn.transaction_type in {TransactionType.investment_buy, TransactionType.opening_position, TransactionType.dividend_reinvestment}:
            position["book_value"] += amount + fees
            if txn.quantity is not None:
                position["quantity"] = round(position["quantity"] + txn.quantity, 8)
                position["has_quantity"] = True
            continue

        if txn.transaction_type == TransactionType.quantity_adjustment:
            position["units_adjusted"] = True
            if txn.quantity is not None:
                position["quantity"] = round(position["quantity"] + txn.quantity, 8)
                position["has_quantity"] = True
            continue

        if txn.quantity is not None and position["quantity"]:
            sold_share = min(txn.quantity / position["quantity"], 1.0)
            position["book_value"] -= position["book_value"] * sold_share
            position["quantity"] = round(position["quantity"] - txn.quantity, 8)
            position["has_quantity"] = True
        else:
            position["book_value"] -= amount

    manual_values = _manual_values(db, as_of_date)
    holdings = []
    for (account_id, platform_id, currency), row in cash.items():
        book_value = round(row["book_value"], 2)
        if book_value:
            holdings.append(
                {
                    "id": f"cash:{account_id}:{platform_id or 0}:{currency}",
                    "as_of_date": as_of_date,
                    "account_id": account_id,
                    "platform_id": platform_id,
                    "category_id": None,
                    "account_name": row["account_name"],
                    "platform_name": row["platform_name"],
                    "instrument_id": None,
                    "symbol": "Cash",
                    "broad_category": "Cash",
                    "precise_category": "Cash",
                    "record_type": "cash",
                    "quantity": None,
                    "manual_valuation_date": None,
                    "book_value": book_value,
                    "currency": row["currency"],
                }
            )
    for (account_id, platform_id, instrument_id, currency), row in positions.items():
        quantity = row["quantity"] if abs(row["quantity"]) >= QUANTITY_EPSILON else 0.0
        manual_value = manual_date = None
        if not row["has_quantity"]:
            # A GIC is worth its principal, so old manual values never change its book value.
            valuations = [] if row["asset_type"] == GIC_ASSET_TYPE else (
                manual_values.get((account_id, platform_id, instrument_id, row["category_id"]))
                or manual_values.get((account_id, None, instrument_id, row["category_id"]))
                or []
            )
            row["book_value"], manual_value = _replay_without_units(row["trades_without_units"], valuations)
            manual_date = valuations[-1][0] if valuations else None
        if quantity or abs(row["book_value"]) >= 0.005:
            holdings.append(
                {
                    "id": f"holding:{account_id}:{platform_id or 0}:{instrument_id or 0}:{currency}",
                    "as_of_date": as_of_date,
                    "account_id": account_id,
                    "platform_id": platform_id,
                    "category_id": row["category_id"],
                    "account_name": row["account_name"],
                    "platform_name": row["platform_name"],
                    "instrument_id": row["instrument_id"],
                    "symbol": row["symbol"],
                    "provider_symbol": row["provider_symbol"],
                    "name": row["name"],
                    "asset_type": row["asset_type"],
                    "broad_category": row["broad_category"],
                    "precise_category": row["precise_category"],
                    "record_type": "holding",
                    "quantity": quantity if row["has_quantity"] else None,
                    # An "Adjust units" entry may have filled in the missing units, so trust the count then.
                    "units_incomplete": row["has_quantity"] and not row["units_adjusted"] and any(amount for _, _, amount, _ in row["trades_without_units"]),
                    "manual_value": manual_value,
                    "manual_valuation_date": manual_date,
                    "book_value": row["book_value"],
                    "currency": row["currency"],
                }
            )
    return sorted(
        holdings,
        key=lambda row: (row["account_name"], row["record_type"], row["symbol"], row["currency"], row.get("platform_name") or ""),
    )


def _replay_without_units(trades, valuations) -> tuple[float, float | None]:
    """Book value and current value of a holding with no unit count.

    A manual value replaces the running value; later buys add to it and later sales take away from it.
    A sale removes the share of the book that it sold: proceeds over the value held just before. With no manual
    value yet, the book is the best guess of that value, and a sale for more than it closes the holding.
    A value entered on the day of a trade is taken to include that trade.
    """
    book, value = 0.0, None
    pending = list(valuations)
    for day, is_sale, amount, fees in trades:
        while pending and pending[0][0] < day:
            value = pending.pop(0)[1]
        if is_sale:
            worth = book if value is None else value
            book -= book * (min(amount / worth, 1.0) if worth > 0 else 1.0)
            value = None if value is None else max(value - amount, 0.0)
        else:
            book += amount + fees
            value = None if value is None else value + amount
    return book, pending[-1][1] if pending else value


def _filter_by_platform(rows: list[dict], platform: str | None) -> list[dict]:
    if not platform:
        return rows
    platform_name = platform.lower()
    return [row for row in rows if (row.get("platform_name") or "").lower() == platform_name]


def grouped_holdings(db: Session, account=None, year=None, platform=None):
    rows = list_holdings(db, account=account, year=year)
    return _group_holding_rows(_filter_by_platform(rows, platform))


def _group_holding_rows(rows: list[dict]):
    grouped = {}
    for row in rows:
        key = (
            row["record_type"],
            row["instrument_id"],
            row["symbol"],
            row["currency"],
        )
        group = grouped.setdefault(
            key,
            {
                **row,
                "id": f"{row['record_type']}:{row['symbol']}:{row['currency']}",
                "platform_name": None,
                "quantity": 0.0 if row["quantity"] is not None else None,
                "book_value": 0.0,
                "average_price": None,
                "children": [],
            },
        )
        child = {**row, "average_price": _average_price(row), "children": []}
        group["children"].append(child)
        group["book_value"] = round(float(group["book_value"]) + float(row["book_value"]), 2)
        if row["quantity"] is not None:
            group["quantity"] = round(float(group["quantity"] or 0) + float(row["quantity"]), 6)
    for group in grouped.values():
        accounts = {child["account_name"] for child in group["children"]}
        group["account_name"] = group["children"][0]["account_name"] if len(accounts) == 1 else "All"
        group["average_price"] = _average_price(group)
        group["children"].sort(key=lambda child: child.get("platform_name") or "")
    return sorted(grouped.values(), key=lambda row: (row["record_type"], row["symbol"], row["currency"]))


def _average_price(row: dict):
    quantity = row.get("quantity")
    if not quantity:
        return None
    return round(float(row["book_value"]) / float(quantity), 4)


def portfolio_pl(db: Session, account=None, year=None, platform=None, status=None):
    rows = _filter_by_platform(_portfolio_pl_rows(db, account=account, year=year), platform)
    if status:
        rows = [row for row in rows if row.get("price_status", "").lower() == status.lower()]
    return _group_pl_rows(rows)


def _portfolio_pl_rows(db: Session, account=None, year=None, currency: str = "CAD", market=None):
    prices, usd_cad_rate, stale_before = market or _market(db, year)
    reporting = _effective_currency(currency, usd_cad_rate)
    rows = []
    for holding in list_holdings(db, account=account, year=year):
        row = dict(holding)
        instrument_id = row.get("instrument_id")
        price = prices.get(instrument_id) if instrument_id else None
        if row["record_type"] != "cash" and row["quantity"] is None:
            price = None
        row["current_price"] = float(price.price) if price else None
        row["price_currency"] = price.currency if price else None
        row["priced_at"] = price.priced_at if price else None
        row["provider_symbol"] = row.get("provider_symbol")
        row["name"] = row.get("name")
        if row["record_type"] == "cash":
            row["market_value"] = row["book_value"]
            row["unrealized_pl"] = 0.0
            row["unrealized_pl_pct"] = 0.0
            row["price_status"] = "cash"
        elif row["quantity"] is None and row.get("asset_type") == GIC_ASSET_TYPE:
            # A GIC is worth its principal: book value grows with each renewal, interest shows as income.
            row["market_value"] = round(float(row["book_value"]), 2)
            row["unrealized_pl"] = 0.0
            row["unrealized_pl_pct"] = 0.0
            row["price_status"] = "ok"
        elif row["quantity"] is None:
            if row["manual_value"] is not None:
                market_value = round(row["manual_value"], 2)
                unrealized_pl = round(market_value - float(row["book_value"]), 2)
                row["market_value"] = market_value
                row["unrealized_pl"] = unrealized_pl
                row["unrealized_pl_pct"] = round(unrealized_pl / float(row["book_value"]) * 100, 2) if row["book_value"] else None
                row["price_status"] = "ok"
            else:
                past = _past_year_end(year) is not None
                row["market_value"] = round(float(row["book_value"]), 2) if past else None
                row["unrealized_pl"] = None
                row["unrealized_pl_pct"] = None
                row["price_status"] = AT_COST if past else "missing_quantity"
        elif row["units_incomplete"]:
            # Book value counts every buy but the units do not, so units x price would show a false loss.
            row["market_value"] = None
            row["unrealized_pl"] = None
            row["unrealized_pl_pct"] = None
            row["price_status"] = "missing_quantity"
        elif not price:
            row["market_value"] = None
            row["unrealized_pl"] = None
            row["unrealized_pl_pct"] = None
            row["price_status"] = "missing"
        elif price.currency and price.currency != row["currency"]:
            row["market_value"] = None
            row["unrealized_pl"] = None
            row["unrealized_pl_pct"] = None
            row["price_status"] = "currency_mismatch"
        else:
            market_value = round(float(row["quantity"]) * float(price.price), 2)
            unrealized_pl = round(market_value - float(row["book_value"]), 2)
            row["market_value"] = market_value
            row["unrealized_pl"] = unrealized_pl
            row["unrealized_pl_pct"] = round(unrealized_pl / float(row["book_value"]) * 100, 2) if row["book_value"] else None
            row["price_status"] = "stale" if as_utc(price.priced_at) < stale_before else "ok"
        _add_reporting_values(row, reporting, usd_cad_rate)
        rows.append(row)
    return rows


def _effective_currency(currency: str, usd_cad_rate: float | None) -> str:
    """Requested reporting currency, or CAD when USD is requested but no USD/CAD rate is stored yet."""
    return currency if currency == "CAD" or usd_cad_rate else "CAD"


def _rate(from_currency: str | None, to_currency: str, usd_cad_rate: float | None) -> float | None:
    """Multiplier between CAD and USD at the stored rate (CAD per USD). None when impossible."""
    if from_currency == to_currency:
        return 1.0
    if usd_cad_rate and (from_currency, to_currency) == ("USD", "CAD"):
        return usd_cad_rate
    if usd_cad_rate and (from_currency, to_currency) == ("CAD", "USD"):
        return 1 / usd_cad_rate
    return None


def _convert(value, from_currency: str | None, to_currency: str, usd_cad_rate: float | None):
    rate = _rate(from_currency, to_currency, usd_cad_rate)
    if value is None or rate is None:
        return None
    return round(float(value) * rate, 2)


def _add_reporting_values(row: dict, reporting: str, usd_cad_rate: float | None):
    row["reporting_currency"] = reporting
    row["fx_rate_to_reporting"] = _rate(row["currency"], reporting, usd_cad_rate)
    row["book_value_reporting"] = _convert(row.get("book_value"), row.get("currency"), reporting, usd_cad_rate)
    row["market_value_reporting"] = _convert(row.get("market_value"), row.get("currency"), reporting, usd_cad_rate)
    row["unrealized_pl_reporting"] = _convert(row.get("unrealized_pl"), row.get("currency"), reporting, usd_cad_rate)
    # No rate stored yet (refresh prices) or unsupported currency: totals skip the row, health reports it.
    row["fx_missing"] = row["book_value_reporting"] is None


def _manual_values(db: Session, as_of: date):
    """[(date, value), ...] oldest first, per account, platform, instrument and category."""
    values = {}
    for snapshot in db.scalars(
        select(HoldingSnapshot)
        .where(HoldingSnapshot.record_type == "holding", HoldingSnapshot.snapshot_date <= as_of)
        .order_by(HoldingSnapshot.snapshot_date, HoldingSnapshot.id)
    ):
        key = (snapshot.account_id, snapshot.platform_id, snapshot.instrument_id, snapshot.category_id)
        values.setdefault(key, []).append((snapshot.snapshot_date, float(snapshot.market_value)))
    return values


def _group_pl_rows(rows: list[dict]):
    grouped = _group_holding_rows(rows)
    for group in grouped:
        children = group["children"]
        market_values = [float(row["market_value"]) for row in children if row.get("market_value") is not None]
        unrealized_values = [float(row["unrealized_pl"]) for row in children if row.get("unrealized_pl") is not None]
        statuses = {row["price_status"] for row in children}
        group["current_price"] = children[0].get("current_price") if len({row.get("current_price") for row in children}) == 1 else None
        group["price_currency"] = children[0].get("price_currency") if len({row.get("price_currency") for row in children}) == 1 else None
        group["priced_at"] = max((row["priced_at"] for row in children if row.get("priced_at")), default=None)
        group["manual_valuation_date"] = max(
            (row["manual_valuation_date"] for row in children if row.get("manual_valuation_date")),
            default=None,
        )
        group["market_value"] = round(sum(market_values), 2) if market_values else None
        group["unrealized_pl"] = round(sum(unrealized_values), 2) if unrealized_values else None
        group["reporting_currency"] = children[0]["reporting_currency"]
        group["fx_rate_to_reporting"] = children[0].get("fx_rate_to_reporting") if len({row.get("fx_rate_to_reporting") for row in children}) == 1 else None
        group["book_value_reporting"] = round(
            sum(float(row["book_value_reporting"]) for row in children if row.get("book_value_reporting") is not None),
            2,
        )
        reporting_market_values = [float(row["market_value_reporting"]) for row in children if row.get("market_value_reporting") is not None]
        reporting_pl_values = [float(row["unrealized_pl_reporting"]) for row in children if row.get("unrealized_pl_reporting") is not None]
        group["market_value_reporting"] = round(sum(reporting_market_values), 2) if reporting_market_values else None
        group["unrealized_pl_reporting"] = round(sum(reporting_pl_values), 2) if reporting_pl_values else None
        group["unrealized_pl_pct"] = (
            round(float(group["unrealized_pl"]) / float(group["book_value"]) * 100, 2)
            if group.get("unrealized_pl") is not None and group["book_value"]
            else None
        )
        group["price_status"] = children[0]["price_status"] if len(statuses) == 1 else "mixed"
    return grouped


def distribution(db: Session, group_by: str, year: int | None = None, category_level: str = "precise", currency: str = "CAD"):
    return _allocation(_portfolio_pl_rows(db, year=year, currency=currency), _label(group_by, category_level))


def timeseries(db: Session, year: int | None = None, currency: str = "CAD"):
    # ponytail: converts every month at the latest stored USD/CAD rate; store historical FX if exact history matters.
    usd_cad_rate = latest_fx_rate(db)
    reporting = _effective_currency(currency, usd_cad_rate)
    q = select(Transaction.transaction_date, Transaction.transaction_type, Transaction.amount, Transaction.currency)
    if year:
        q = q.where(Transaction.transaction_date >= date(year, 1, 1), Transaction.transaction_date < date(year + 1, 1, 1))
    months = {}
    for transaction_date, transaction_type, amount, transaction_currency in db.execute(q):
        if transaction_type not in TIMESERIES_FIELDS:
            continue
        value = _convert(amount, transaction_currency or "CAD", reporting, usd_cad_rate)
        if value is None:
            continue
        field, sign = TIMESERIES_FIELDS[transaction_type]
        month = f"{transaction_date:%Y-%m}"
        totals = months.setdefault(
            month, {"month": month, "currency": reporting, "contributions": 0.0, "investments": 0.0, "withdrawals": 0.0, "dividends": 0.0}
        )
        totals[field] += sign * value
    return [
        {key: round(value, 2) if isinstance(value, float) else value for key, value in months[month].items()}
        for month in sorted(months)
    ]
