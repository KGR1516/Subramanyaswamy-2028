"""Technical factors computed for every stock at once from daily price tables.

FACTORS says in plain words what each one measures. Every value uses only prices known on
that day.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FACTORS = {
    "12-month strength": "Rise over 12 months, ignoring the latest month",
    "6-month strength": "Rise over 6 months, ignoring the latest month",
    "3-year strength": "Rise over 3 years",
    "Steady strength": "6 and 12-month rise divided by the size of daily swings",
    "Near 52-week high": "Price as a share of its highest in a year",
    "Above 200-day average": "Price compared with its 200-day average",
    "Winning months": "Share of the last 12 months that ended higher",
    "Latest month's rise": "Rise in the last month",
    "Daily swings": "Size of daily price swings over a year",
    "Biggest one-day jump": "Largest one-day rise in the last month",
    "Traded value": "Rupees traded a day, a stand-in for company size",
    "Rising volume": "Traded value of the last 3 months against the last year",
}


def values(prices: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """{factor: table of values, one row per day, one column per stock}."""
    close = prices["Close"].ffill(limit=5)
    value = close * prices["Volume"]
    daily = close.pct_change(fill_method=None)
    up12, up6 = close.shift(21) / close.shift(252) - 1, close.shift(21) / close.shift(126) - 1
    swings = daily.rolling(252, min_periods=200).std() * np.sqrt(252)
    monthly = close / close.shift(21) - 1
    wins = sum((monthly.shift(21 * k) > 0).astype("float32") for k in range(12)) / 12
    year_value = value.rolling(252, min_periods=200).mean()
    return {
        "12-month strength": up12,
        "6-month strength": up6,
        "3-year strength": close / close.shift(756) - 1,
        "Steady strength": (up12 + up6) / swings,
        "Near 52-week high": close / close.rolling(252, min_periods=200).max(),
        "Above 200-day average": close / close.rolling(200).mean() - 1,
        "Winning months": wins.where(up12.notna()),
        "Latest month's rise": monthly,
        "Daily swings": swings,
        "Biggest one-day jump": daily.rolling(21).max(),
        "Traded value": year_value,
        "Rising volume": value.rolling(63).mean() / year_value,
    }
