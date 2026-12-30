import pytest

from app.services import market_data


@pytest.fixture(autouse=True)
def no_yahoo(monkeypatch):
    """Tests never call Yahoo. A test that needs prices patches `_yf` or the fetch function itself."""

    def blocked():
        raise RuntimeError("tests must not call Yahoo")

    monkeypatch.setattr(market_data, "_yf", blocked)
    for cached in (market_data._download_closes_on, market_data._download_adjusted_history):
        cached.cache_clear()
