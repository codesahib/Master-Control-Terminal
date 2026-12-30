import datetime as dt
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.schemas import DistributionPoint, PortfolioSummaryRead


class CashPositionRead(BaseModel):
    account_name: str
    platform_name: Optional[str] = None
    currency: str
    amount: float


class PortfolioHealthRead(BaseModel):
    missing_price: int
    missing_quantity: int
    stale: int
    fx_missing: int
    negative_cash: list[CashPositionRead]
    idle_cash: list[CashPositionRead]
    prices_updated_at: Optional[dt.datetime] = None


class PortfolioTotalsRead(BaseModel):
    currency: str
    fx_missing: bool
    book_value: float
    market_value: float
    unrealized_pl: float
    unrealized_pl_pct: Optional[float] = None
    investable_cash: float


class DistributionSetRead(BaseModel):
    sector: list[DistributionPoint]
    account: list[DistributionPoint]
    platform: list[DistributionPoint]


class HoldingShareRead(BaseModel):
    symbol: str
    share_pct: float


class PortfolioInsightsRead(BaseModel):
    recorded_income: float | None
    income_fx_missing: bool
    largest_holding: HoldingShareRead | None
    top_three_pct: float | None
    valued_positions: int
    positions: int


class PortfolioOverviewRead(BaseModel):
    totals: PortfolioTotalsRead
    summary: PortfolioSummaryRead
    distribution: DistributionSetRead
    health: PortfolioHealthRead
    insights: PortfolioInsightsRead


class PortfolioHistoryPoint(BaseModel):
    date: dt.date
    book_value: float
    market_value: float
    # Deposits minus withdrawals so far. Value change minus this change is the investment gain.
    net_contributions: float
    currency: str


class PortfolioMoverRead(BaseModel):
    symbol: str
    return_pct: float
    end_date: dt.date


class PortfolioMoverPeriodRead(BaseModel):
    gainers: list[PortfolioMoverRead]
    losers: list[PortfolioMoverRead]
    covered: int


class PortfolioMoversRead(BaseModel):
    as_of: dt.date
    eligible: int
    periods: dict[Literal["1W", "1M", "3M", "6M", "1Y", "YTD"], PortfolioMoverPeriodRead]


class TimeSeriesRead(BaseModel):
    month: str
    currency: str
    contributions: float
    investments: float
    withdrawals: float
    dividends: float


class SymbolCandidateRead(BaseModel):
    id: Optional[int] = None
    symbol: str
    provider_symbol: str
    name: Optional[str] = None
    exchange: Optional[str] = None
    currency: Optional[str] = None
    asset_type: Optional[str] = None
    provider: str
    broad_category: Optional[str] = None
    precise_category: Optional[str] = None


class SymbolCreate(BaseModel):
    provider_symbol: str = Field(min_length=1, max_length=80)
    symbol: Optional[str] = Field(default=None, max_length=50)
    name: Optional[str] = Field(default=None, max_length=200)
    exchange: Optional[str] = Field(default=None, max_length=80)
    currency: Optional[str] = Field(default=None, pattern="^[A-Z]{3}$")
    asset_type: Optional[str] = Field(default=None, max_length=50)
