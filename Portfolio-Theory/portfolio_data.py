# TODO: Replace purchase-day Close estimates with broker execution quantities
# when available. Actual fills can differ from the close, affecting portfolio values.
"""Load portfolio datasets for Jupyter. All returns and weights are decimals."""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pandas as pd
import yfinance as yf

TICKERS = ("VT", "XLV", "FIDU", "AMZN", "TSM", "GOOGL", "NVDA")
INITIAL_ALLOCATION_DATE = pd.Timestamp("2026-09-10")

# Historical transactions

_TRANSACTIONS = pd.DataFrame(
    [
        ("2026-09-08", None, "deposit", 1067.00),
        ("2026-09-09", "VT", "buy", -500.47),
        ("2026-09-10", "NVDA", "buy", -53.50),
        ("2026-09-10", "GOOGL", "buy", -53.50),
        ("2026-09-10", "AMZN", "buy", -80.15),
        ("2026-09-10", "XLV", "buy", -133.50),
        ("2026-09-10", "FIDU", "buy", -133.50),
        ("2026-09-10", "VT", "buy", -32.23),
        ("2026-09-10", "TSM", "buy", -80.15),
        ("2026-09-23", "VT", "dividend", 0.95),
        ("2026-09-23", "FIDU", "dividend", 0.21),
        ("2026-09-24", "XLV", "dividend", 0.36),
        ("2026-10-09", "TSM", "dividend", 0.16),
        # December dividend reinvestments
        ("2026-12-23", "VT", "dividend", 2.71),
        ("2026-12-23", "VT", "buy", -2.71),
        ("2026-12-23", "FIDU", "dividend", 0.22),
        ("2026-12-23", "FIDU", "buy", -0.22),
        ("2026-12-24", "NVDA", "dividend", 0.04),
        ("2026-12-24", "NVDA", "buy", -0.04),
        ("2026-12-24", "XLV", "dividend", 0.40),
        ("2026-12-24", "XLV", "buy", -0.40),
    ],
    columns=["date", "ticker", "type", "amount"],
)


_REINVESTMENTS = {
    ("2026-12-23", "VT"): 0.01825,
    ("2026-12-23", "FIDU"): 0.00249,
    ("2026-12-24", "NVDA"): 0.00030,
    ("2026-12-24", "XLV"): 0.00222,
}


@dataclass
class PortfolioData:
    """Market history spans the requested window. Account data starts at deposit."""

    tickers: list[str]
    transactions: pd.DataFrame
    holdings: pd.DataFrame
    asset_prices: pd.DataFrame
    close_prices: pd.DataFrame
    asset_returns: pd.DataFrame
    benchmark_prices: pd.DataFrame
    benchmark_returns: pd.DataFrame
    risk_free_annual: pd.Series
    risk_free_daily: pd.Series
    initial_investments: pd.Series
    initial_weights: pd.Series
    initial_market_weights: pd.Series
    quantities: pd.DataFrame
    cash_balance: pd.Series
    market_values: pd.DataFrame
    historical_weights: pd.DataFrame
    portfolio_wealth: pd.Series
    portfolio_returns: pd.Series
    metadata: dict


@lru_cache(maxsize=4)
def _market_data(symbols, start, end):
    histories = {}
    for symbol in symbols:
        history = yf.Ticker(symbol).history(
            start=start, end=end, interval="1d", auto_adjust=False
        )
        if history.empty or not {"Close", "Adj Close"}.issubset(history):
            raise ValueError(f"Missing Yahoo Finance prices for {symbol}")
        history.index = history.index.tz_localize(None).normalize()
        frame = history[["Close", "Adj Close"]].sort_index()
        histories[symbol] = frame.loc[
            (frame.index >= pd.Timestamp(start)) & (frame.index < pd.Timestamp(end))
        ]

    url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS3MO"
    rates = pd.read_csv(url, index_col=0, parse_dates=True, na_values=["."])
    annual = rates["DGS3MO"].dropna().sort_index() / 100
    return histories, annual, pd.Timestamp.now(tz="UTC")


def load_portfolio_data(
    start=None, end=None, benchmarks=("VT", "SPY"), *, refresh=False
):
    """Load daily data with inclusive dates. Call refresh=True to reload in this kernel.

    The default history starts ten years before the deposit. Start must include
    the deposit and end must include the completed allocation. Asset and benchmark
    returns use adjusted closes over the full history. For inception studies slice
    asset_returns.loc[:"2026-09-08"]. Account values use Close and ledger dividends.
    Risk-free rates use the last available DGS3MO yield on each trading date.
    The daily proxy uses the previous trading date's yield and 252 periods.
    """
    transactions = _TRANSACTIONS.copy()
    transactions["date"] = pd.to_datetime(transactions["date"])
    inception = transactions["date"].min()
    start = (
        pd.Timestamp(start)
        if start is not None
        else inception - pd.DateOffset(years=10)
    )
    end = pd.Timestamp(end) if end is not None else pd.Timestamp.now("America/New_York")
    start = start.tz_localize(None).normalize()
    end = end.tz_localize(None).normalize()
    if start > inception or end < INITIAL_ALLOCATION_DATE:
        raise ValueError("Date range must include the deposit and initial purchases")
    transactions = transactions.loc[transactions["date"] <= end].copy()
    tickers = list(TICKERS)
    if isinstance(benchmarks, str):
        benchmarks = [benchmarks]
    benchmarks = list(dict.fromkeys(benchmarks))
    symbols = tuple(dict.fromkeys(tickers + benchmarks))
    if refresh:
        _market_data.cache_clear()
    # Yahoo's end date is exclusive.
    histories, annual, downloaded = _market_data(
        symbols, start.date(), (end + pd.Timedelta(days=1)).date()
    )
    prices = pd.DataFrame({s: frame["Adj Close"] for s, frame in histories.items()})
    closes = pd.DataFrame({s: histories[s]["Close"] for s in tickers})
    for panel in (prices, closes):
        invalid = ~np.isfinite(panel) | (panel <= 0)
        if invalid.any().any():
            bad = invalid.columns[invalid.any()].tolist()
            raise ValueError(f"Missing or invalid prices for {bad}")
    annual = annual.reindex(prices.index, method="ffill").rename("risk_free_annual")
    if annual.isna().any():
        raise ValueError("FRED DGS3MO does not cover the requested price history")
    daily = ((1 + annual.shift(1)) ** (1 / 252) - 1).rename("risk_free_daily")

    transactions["shares"] = 0.0
    transactions["estimated"] = False
    for idx, tx in transactions.loc[transactions["type"] == "buy"].iterrows():
        date, ticker = tx["date"], tx["ticker"]
        key = (date.strftime("%Y-%m-%d"), ticker)
        if key in _REINVESTMENTS:
            shares = _REINVESTMENTS[key]
        else:
            if date not in closes.index:
                raise ValueError(
                    f"Missing purchase close for {ticker} on {date.date()}"
                )
            shares = -tx["amount"] / closes.at[date, ticker]
            transactions.at[idx, "estimated"] = True
        transactions.at[idx, "shares"] = shares

    buys = transactions.loc[transactions["type"] == "buy"]
    invested = (
        -buys.loc[buys["date"] <= INITIAL_ALLOCATION_DATE]
        .groupby("ticker")["amount"]
        .sum()
    )
    invested = invested.reindex(tickers)
    if invested.isna().any() or (invested <= 0).any():
        raise ValueError("Expected a positive initial investment for each security")
    portfolio_prices = closes.loc[inception:]
    dates = portfolio_prices.index
    if dates.empty or dates[-1] < transactions["date"].max():
        raise ValueError("Market prices end before the last transaction")
    calendar = dates.union(pd.DatetimeIndex(transactions["date"].unique()))
    changes = buys.pivot_table(
        index="date", columns="ticker", values="shares", aggfunc="sum", fill_value=0
    )
    quantities = (
        changes.reindex(index=calendar, columns=tickers, fill_value=0)
        .cumsum()
        .loc[dates]
    )
    flows = transactions.groupby("date")["amount"].sum().reindex(calendar, fill_value=0)
    cash = flows.cumsum().loc[dates].rename("cash_balance")
    values = portfolio_prices * quantities
    wealth = (values.sum(axis=1) + cash).rename("portfolio_wealth")
    weights = values.div(wealth, axis=0)
    # Treat additional deposits as end-of-day external flows.
    deposits = (
        transactions.loc[transactions["type"] == "deposit"]
        .groupby("date")["amount"]
        .sum()
    )
    contributions = deposits.reindex(calendar, fill_value=0).cumsum().loc[dates].diff()
    returns = ((wealth.diff() - contributions) / wealth.shift(1)).iloc[1:]
    holdings = pd.DataFrame(
        {
            "quantity": quantities.iloc[-1],
            "close": portfolio_prices.iloc[-1],
            "market_value": values.iloc[-1],
            "weight": weights.iloc[-1],
        }
    )
    asset_prices = prices[tickers]
    benchmark_prices = prices[benchmarks]
    return PortfolioData(
        tickers=tickers,
        transactions=transactions,
        holdings=holdings,
        asset_prices=asset_prices,
        close_prices=closes,
        asset_returns=asset_prices.pct_change(fill_method=None).iloc[1:],
        benchmark_prices=benchmark_prices,
        benchmark_returns=benchmark_prices.pct_change(fill_method=None).iloc[1:],
        risk_free_annual=annual,
        risk_free_daily=daily,
        initial_investments=invested,
        initial_weights=invested / invested.sum(),
        initial_market_weights=weights.loc[INITIAL_ALLOCATION_DATE].copy(),
        quantities=quantities,
        cash_balance=cash,
        market_values=values,
        historical_weights=weights,
        portfolio_wealth=wealth,
        portfolio_returns=returns.rename("portfolio_returns"),
        metadata={
            "sources": ("Yahoo Finance", "FRED DGS3MO"),
            "downloaded_at": downloaded,
            "start": start,
            "end": end,
            "inception": inception,
            "initial_allocation_date": INITIAL_ALLOCATION_DATE,
            "last_observation": dates[-1],
        },
    )
