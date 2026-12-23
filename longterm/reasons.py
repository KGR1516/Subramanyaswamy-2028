"""Explains each pick: how it performed, the likely reason and what could go wrong.

Prices and company figures can suggest why a stock rose but cannot prove it, so every
reason is tagged Likely or Guessing.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

GOOD_GROWTH = 0.15
BIG_DAY, BIG_VOLUME = 0.08, 3.0


def _change(close: pd.Series, days: int) -> float:
    return close.iloc[-1] / close.iloc[-days - 1] - 1 if len(close) > days else np.nan


def _yearly(close: pd.Series, years: int) -> float:
    total = _change(close, 252 * years)
    return (1 + total) ** (1 / years) - 1 if pd.notna(total) else np.nan


def performance(close: pd.DataFrame) -> pd.DataFrame:
    """Past returns, swings and distance from the 52-week high for every stock."""
    rows = {}
    for sym in close.columns:
        c = close[sym].ffill(limit=5).loc[close[sym].first_valid_index():]
        rows[sym] = {
            "price": c.iloc[-1], "ret_1m": _change(c, 21), "ret_6m": _change(c, 126),
            "ret_12m": _change(c, 252), "yearly_3y": _yearly(c, 3), "yearly_10y": _yearly(c, 10),
            "swings": c.pct_change(fill_method=None).tail(252).std() * np.sqrt(252),
            "below_high": c.iloc[-1] / c.tail(252).max() - 1,
        }
    return pd.DataFrame(rows).T.astype(float)


def biggest_day(close: pd.Series, volume: pd.Series) -> dict:
    """Date, rise and volume multiple of the best day in the last 6 months."""
    rise = close.ffill(limit=5).pct_change(fill_method=None).tail(126)
    day = rise.idxmax()
    usual = volume.shift().rolling(20, min_periods=10).mean().loc[day]
    return {"big_day": day, "big_rise": float(rise.max()),
            "big_volume": float(volume.loc[day] / usual) if usual > 0 else np.nan}


def industry_strength(perf: pd.DataFrame, members: pd.DataFrame) -> pd.DataFrame:
    """Median 6-month return of each industry with 5+ index members, ranked."""
    by = perf["ret_6m"].groupby(members["industry"].reindex(perf.index))
    out = by.median()[by.count() >= 5].sort_values(ascending=False).to_frame("median")
    out["rank"] = range(1, len(out) + 1)
    out["strong"] = (out["rank"] <= max(1, len(out) // 4)) & (out["median"] > perf["ret_6m"].median())
    return out


def _pct(x: float) -> str:
    return f"{x * 100:+.0f}%"


def explain(row: pd.Series, industries: pd.DataFrame) -> dict:
    """Main reason, confidence, evidence and risks for one pick."""
    # Yahoo sometimes has no quarterly figures; the yearly accounts are the next best.
    quarterly = pd.notna(row["earnings_growth"]) or pd.notna(row["revenue_growth"])
    profit, sales = (row["earnings_growth"], row["revenue_growth"]) if quarterly else (
        row["profit_growth_year"], row["sales_growth_year"])
    period = "latest quarterly" if quarterly else "last yearly"
    group = industries.loc[row["industry"]] if row["industry"] in industries.index else None
    strong = group is not None and bool(group["strong"])
    growing = pd.notna(profit) and profit >= GOOD_GROWTH and not (pd.notna(sales) and sales <= 0)

    causes = [text for text, true in (("Profit growth", growing), ("Strong industry", strong)) if true]
    confidence = "Likely" if causes else "Guessing"
    if not causes and row["big_rise"] >= BIG_DAY and row["big_volume"] >= BIG_VOLUME:
        causes = ["One-off news or results"]
    if not causes:
        causes = ["Price rising without profit growth" if pd.notna(profit) and profit < 0
                  else "No clear reason found"]

    evidence = []
    if pd.notna(profit):
        evidence.append(f"{period} profit {_pct(profit)} on a year ago")
    if pd.notna(sales):
        evidence.append(f"{period} sales {_pct(sales)}" if pd.isna(profit) else f"sales {_pct(sales)}")
    if group is not None:
        evidence.append(f"{row['industry']} is #{group['rank']:.0f} of {len(industries)} industries "
                        f"over 6 months ({_pct(group['median'])} median)")
    evidence.append(f"best day {_pct(row['big_rise'])} on {row['big_day']:%d %b %Y} "
                    f"at {row['big_volume']:.1f}x usual volume")

    risks = [text for text, true in (
        (f"swings a lot ({row['swings'] * 100:.0f}% a year)", row["swings"] > 0.45),
        (f"already {_pct(row['below_high'])} from its high", row["below_high"] < -0.15),
        (f"expensive at {row['pe_ratio']:.0f}x profit", row["pe_ratio"] > 60),
        ("profit is falling", pd.notna(profit) and profit < 0),
        ("high debt", row["debt_ratio"] > 1.5),
        ("fails half or more of 9 company health checks", bool(row["weak"])),
        ("no company figures available", row["figures_check"] == "No figures from Yahoo"),
    ) if true]
    return {"reason": " + ".join(causes), "confidence": confidence,
            "evidence": "; ".join(evidence), "risks": "; ".join(risks) or "none flagged"}
