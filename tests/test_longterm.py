"""Offline tests for the long-term list. The market is generated; NSE and Yahoo are faked."""
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from longterm import __main__ as cli
from longterm import company, figures, fundamental, prices, reasons, session, settings, study, technical

STYLE, HOLD = study.LONG_TERM, "6 months"


def market(trend, stocks=520, days=2900, seed=7):
    """Prices where each stock's drift lasts about a year. trend=0 is pure noise."""
    rng = np.random.default_rng(seed)
    index = pd.bdate_range(end="2026-12-22", periods=days)
    drift = np.repeat(rng.normal(0, trend, (days // 252 + 1, stocks)), 252, axis=0)[:days]
    names = [f"S{i:03d}" for i in range(stocks)]
    close = pd.DataFrame(100 * np.exp((rng.normal(0.0002, 0.02, drift.shape) + drift).cumsum(axis=0)), index, names)
    return {"Close": close, "Volume": pd.DataFrame(np.linspace(1e9, 1e7, stocks) * np.ones(close.shape), index, names) / close}


@pytest.fixture(scope="module")
def trending():
    return market(0.002)


def setup_study(history):
    close = history["Close"]
    turnover = (close * history["Volume"]).rolling(126, min_periods=60).mean()
    dates = study.month_ends(close.index)
    ahead = {HOLD: study.forward_returns(history, 126, next_open=False)}
    return ahead, turnover, close.shift(252).notna(), dates[dates >= close.index[260]]


def odds_of(history, scores):
    """Choose on the first half, test on the second; returns (chosen, odds or None)."""
    ahead, turnover, eligible, dates = setup_study(history)
    chosen = study.choose(study.run(scores, ahead, turnover, eligible, dates), STYLE, HOLD, dates)
    if not chosen:
        return chosen, None
    later = dates[len(dates) // 2:]
    score = study.combine(scores, chosen, turnover, eligible, later)
    return chosen, study.odds(study.test_picks(score, ahead, turnover, eligible, later), STYLE)


def test_a_planted_trend_is_found_and_works_later(trending):
    chosen, odds = odds_of(trending, technical.values(trending))
    assert chosen.get("6-month strength") == 1
    row = odds.loc[(study.TOGETHER, HOLD)]
    assert row["lead_low"] > 0 and row["beat_low"] > 0.5
    assert row["after_cost"] == pytest.approx(row["lead"] - STYLE.cost)


def test_random_prices_do_not_produce_a_supported_list():
    supported = 0
    for seed in range(3):
        noise = market(0, seed=seed)
        _, odds = odds_of(noise, technical.values(noise))
        supported += odds is not None and odds.loc[(study.TOGETHER, HOLD), "lead_low"] > 0
    assert supported <= 1


def test_factors_do_not_use_future_prices(trending):
    cut = trending["Close"].index[-200]
    changed = {f: df.copy() for f, df in trending.items()}
    for df in changed.values():
        df.loc[df.index > cut] = 1.0
    after = technical.values(changed)
    for name, table in technical.values(trending).items():
        pd.testing.assert_series_equal(table.loc[cut], after[name].loc[cut], obj=name)
    assert set(after) == set(technical.FACTORS)


def test_choice_of_factors_never_sees_the_second_half(trending):
    ahead, turnover, eligible, dates = setup_study(trending)
    middle = dates[len(dates) // 2]
    noise = pd.DataFrame(np.random.default_rng(1).normal(size=turnover.shape), turnover.index, turnover.columns)
    late = noise.where(turnover.index.to_series() < middle, ahead[HOLD])  # perfect, but only later
    chosen = study.choose(study.run({"Late": late}, ahead, turnover, eligible, dates), STYLE, HOLD, dates)
    assert chosen == {}


def frames(values, end="2026-12-22"):
    days = pd.bdate_range(end=end, periods=len(values), tz="Asia/Kolkata")
    close = pd.DataFrame({"A": values, "B": 10.0, "C": 10.0}, days)
    return {"Close": close, "Volume": close * 0 + 1000}


@pytest.mark.parametrize("hour, last", [(11, "2026-12-21"), (18, "2026-12-22")])
def test_unfinished_session_is_left_out(hour, last):
    got = prices.clean(frames([10.0] * 30), now=datetime(2026, 12, 22, hour, tzinfo=session.IST))
    assert str(got["Close"].index[-1].date()) == last and len(got["Volume"]) == len(got["Close"])


def test_history_before_an_unadjusted_split_is_dropped():
    now = datetime(2026, 12, 22, 18, tzinfo=session.IST)
    close = prices.clean(frames([100.0] * 20 + [20.0] * 10), now=now)["Close"]
    assert close["A"].isna().sum() == 20 and close["B"].notna().all()


@pytest.mark.parametrize("ratio, move, kept", [
    (20.0, 1.195, 30),    # Bosch, 23 Dec 2026: a real 19% rise on the day of a 20-for-1 split and bonus
    (1.5, 1 / 1.5, 5),    # a 1:2 bonus Yahoo did not adjust for
    (1.5, 1.5, 5),        # the same bonus adjusted twice
    (1.5, 0.93, 30),      # a normal fall on a correctly adjusted bonus day
    (0.0, 0.7, 30),       # a crash without any split is real
])
def test_only_wrong_split_adjustments_are_dropped(ratio, move, kept):
    now = datetime(2026, 12, 22, 18, tzinfo=session.IST)
    day = frames([50.0] * 25 + [50.0 * move] * 5)
    splits = day["Close"] * 0
    splits.iloc[25, 0] = ratio
    got = prices.clean({**day, prices.SPLITS: splits}, now=now)
    assert got["Close"]["A"].notna().sum() == kept and set(got) == {"Close", "Volume"}


@pytest.mark.parametrize("now, got, warned", [
    ("2026-12-23T11:00", "2026-12-22", False), ("2026-12-23T18:00", "2026-12-22", True),
    ("2026-12-28T08:00", "2026-12-25", False)])
def test_old_prices_are_flagged(now, got, warned):
    now = datetime.fromisoformat(now).replace(tzinfo=session.IST)
    assert bool(session.stale_note(date.fromisoformat(got), now)) == warned


# ---------------------------------------------------------- company accounts
def record(profit_growth=1.1, sector="Healthcare", **info):
    years = pd.to_datetime(["2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31"])
    grow, earn = 1.12 ** np.arange(4), profit_growth ** np.arange(4)
    accounts = pd.DataFrame({
        "sales": 1e10 * grow, "gross": 4e9 * grow, "operating": 2e9 * earn, "ebitda": 2.5e9 * earn,
        "interest": 1e8, "profit": 1.5e9 * earn, "assets": 1.2e10 * grow, "current_assets": 5e9 * grow,
        "current_bills": 2e9 * grow, "debt": 2e9, "long_debt": 1.5e9, "equity": 8e9 * grow, "cash": 1e9,
        "shares": 1e8, "operating_cash": 1.6e9 * earn, "free_cash": 1e9 * earn, "dividends": -3e8,
    }, index=years)
    base = {"sector": sector, "marketCap": 4e10, "trailingEps": 20.0, "returnOnEquity": 0.19, "revenueGrowth": 0.12,
            "earningsGrowth": 0.2, "heldPercentInsiders": 0.5, "heldPercentInstitutions": 0.2, "financialCurrency": "INR"}
    return {"info": {**base, **info}, "info_on": "2026-12-21", "accounts_on": "2026-12-10",
            "accounts": {f"{d:%Y-%m-%d}": r.to_dict() for d, r in accounts.iterrows()}}


def test_accounts_are_used_only_after_they_are_public():
    days = pd.bdate_range("2025-01-01", "2026-12-22")
    close = pd.DataFrame({"A": np.linspace(50, 100, len(days)), "USD": 100.0}, days)
    dates = pd.DatetimeIndex(["2026-06-26", "2026-07-01", "2026-12-22"])
    got = fundamental.history({"A": record(1.3), "USD": record(1.3, financialCurrency="USD")}, close, dates)
    roe = 1.5 * 1.3 ** np.array([2, 3, 3]) / (8 * 1.12 ** np.array([2, 3, 3]))
    assert got["Return on equity"]["A"].tolist() == pytest.approx(roe)
    assert got["Earnings yield"]["A"].iloc[-1] == pytest.approx(1.5e9 * 1.3 ** 3 / 4e10)
    assert got["Earnings yield"]["USD"].isna().all()  # dollars can't be compared with a rupee price


def test_health_share_matches_the_report_checks():
    days = pd.bdate_range("2025-01-01", "2026-12-22")
    close = pd.DataFrame(100.0, days, ["GOOD", "BAD", "BANK"])
    records = {"GOOD": record(1.3), "BAD": record(0.4), "BANK": record(1.3, sector="Financial Services")}
    values = fundamental.history(records, close, pd.DatetimeIndex(["2026-12-22"]))
    share = fundamental.health(values, {"BANK"}).iloc[0]
    assert share["GOOD"] == 1 and share["BANK"] == 1 and share["BAD"] < 0.5


def test_missing_company_data_is_reported_and_never_invented():
    f = figures.calculate({}, 400.0, date(2026, 12, 22))
    assert f["figures_check"] == "No figures from Yahoo" and f["checks_passed"] == ""
    assert all(pd.isna(f[c]) for c in figures.FIGURES)


def explained(**changes):
    row = dict(industry="Healthcare", earnings_growth=0.4, revenue_growth=0.1, big_rise=0.1, big_volume=5.0,
               big_day=pd.Timestamp("2026-08-03"), swings=0.3, weak=False, below_high=-0.02, pe_ratio=30.0, debt_ratio=0.1,
               figures_check="Complete", profit_growth_year=0.5, sales_growth_year=0.2)
    industries = pd.DataFrame({"median": [0.24, 0.01], "rank": [1, 2], "strong": [True, False]},
                              index=["Healthcare", "Power"])
    out = reasons.explain(pd.Series({**row, **changes}), industries)
    return out["reason"], out["confidence"], out["risks"]


def test_reasons_and_confidence():
    assert explained() == ("Profit growth + Strong industry", "Likely", "none flagged")
    assert explained(industry="Power", earnings_growth=-0.2) == (
        "One-off news or results", "Guessing", "profit is falling")
    no_quarter = dict(industry="Power", earnings_growth=np.nan, revenue_growth=np.nan)
    assert explained(**no_quarter)[:2] == ("Profit growth", "Likely")  # from the yearly accounts
    assert explained(industry="New", earnings_growth=np.nan, revenue_growth=np.nan, big_rise=0.03,
                     profit_growth_year=np.nan, sales_growth_year=np.nan) == (
        "No clear reason found", "Guessing", "none flagged")


# ------------------------------------------------------------ company figures
@pytest.fixture
def yahoo(monkeypatch, tmp_path):
    """A fake Yahoo that can refuse service; returns the list of companies asked for."""
    asked, refuse, naps = [], set(), []

    class Ticker:
        def __init__(self, name):
            self.name = name.removesuffix(settings.YF_SUFFIX)

        def get_info(self):
            asked.append(self.name)
            if self.name in refuse:
                raise RuntimeError("401 Unauthorized")
            return {"marketCap": 5.0, "trailingPE": 20.0, "beta": None, "unused": 1}

    def sleep(seconds):
        naps.append(seconds)
        refuse.clear()  # Yahoo relents after a pause

    import yfinance
    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    monkeypatch.setattr(settings, "COMPANY_CACHE", tmp_path / "company.json")
    monkeypatch.setattr(company.time, "sleep", sleep)
    return asked, refuse, naps


def test_company_answers_are_saved_and_reused(yahoo):
    asked, _, _ = yahoo
    first = company.get(["A", "B"], ("info",))
    assert first["A"]["info"] == {"marketCap": 5.0, "trailingPE": 20.0}
    assert company.get(["A", "B", "C"], ("info",))["B"] == first["B"]
    assert asked == ["A", "B", "C"]


def test_refusals_pause_then_recover_every_company(yahoo):
    asked, refuse, naps = yahoo
    names = [f"N{i}" for i in range(20)]
    refuse.update(names[8:])
    got = company.get(names, ("info",))
    assert all("info" in r for r in got.values()) and len(naps) == 1
    assert len(asked) == 25  # five refused companies were asked again, nothing else


def test_companies_yahoo_does_not_know_are_skipped(yahoo, monkeypatch):
    asked, refuse, _ = yahoo
    unknown = [f"X{i}" for i in range(5)]
    refuse.update(unknown)
    monkeypatch.setattr(company.time, "sleep", lambda _: None)
    got = company.get(["A", *unknown, "B"], ("info",))
    assert "info" in got["B"] and not any(got[x] for x in unknown)
    assert len(asked) == 12  # each unknown company was asked for twice, then left


# ----------------------------------------------------------------- whole run
@pytest.fixture
def faked(monkeypatch, tmp_path, trending):
    """Fake NSE lists, Yahoo prices and company accounts around the generated market."""
    names = list(trending["Close"].columns)
    lists = {"ind_nifty100list": names[:100], "ind_niftymidcap150list": names[100:250],
             "ind_niftysmallcap250list": names[250:500], "EQUITY_L": names}

    class Reply:
        def __init__(self, url):
            syms = lists[Path(url).stem]
            self.text = pd.DataFrame({"Company Name": syms, "Industry": [f"Ind{i % 8}" for i in range(len(syms))],
                                      "Symbol": syms, " SERIES": "EQ"}).to_csv(index=False)

        def raise_for_status(self):
            pass

    missing = set()

    def download(tickers, **_):
        syms = [s for s in (t.removesuffix(settings.YF_SUFFIX) for t in tickers) if s not in missing]
        out = pd.concat({f: df[syms] for f, df in trending.items()}, axis=1)
        out.columns = out.columns.set_levels([s + settings.YF_SUFFIX for s in out.columns.levels[1]], level=1)
        return out

    import yfinance
    monkeypatch.setattr(prices.requests, "get", lambda url, **_: Reply(url))
    monkeypatch.setattr(yfinance, "download", download)
    monkeypatch.setattr(prices.time, "sleep", lambda _: None)
    monkeypatch.setattr(session, "now_ist", lambda: datetime(2026, 12, 23, 11, tzinfo=session.IST))
    monkeypatch.setattr(settings, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["longterm"])
    # Every fifth company is weak: it may be picked, but must be marked.
    monkeypatch.setattr(company, "get", lambda syms: {s: record(0.4 if int(s[1:]) % 5 == 0 else 1.3) for s in syms})
    return tmp_path, missing


def test_whole_run_writes_ten_stocks_of_each_size(faked, capsys):
    out, _ = faked
    cli.main()
    printed = capsys.readouterr().out
    sheets = pd.read_excel(out / "longterm_2026-12-22.xlsx", sheet_name=None)
    top = sheets["Top 30"]
    assert top["Size"].value_counts().to_dict() == {"Large": 10, "Mid": 10, "Small": 10}
    weak = top["Symbol"].str[1:].astype(int) % 5 == 0
    assert weak.any() and (top["What could go wrong"].str.contains("health checks") == weak).all()
    assert top[["Main reason", "Confidence", "Evidence", "Company checks passed"]].notna().all().all()
    assert set(sheets["Price Factors"]["Factor"]) == set(technical.FACTORS)
    assert set(sheets["Company Factors"]["Factor"]) <= set(fundamental.FACTORS)
    assert "Works" not in set(sheets["Company Factors"]["Result"])
    assert len(sheets["10-Year Winners"]) == 30
    checked = sheets["Company Figures"]["Data check"]  # weak companies' accounts disagree with the fake Yahoo figure
    assert (checked[~weak] == "Complete").all() and checked[weak].str.contains("but 19% on Yahoo").all()
    assert "SUPPORTED" in printed and "9 health checks" in printed and "WARNING" not in printed
    assert all(s in printed for s in top["Symbol"])


def test_no_list_is_written_when_yahoo_mostly_fails(faked):
    out, missing = faked
    missing.update(f"S{i:03d}" for i in range(0, 520, 2))
    with pytest.raises(SystemExit, match="no report written"):
        cli.main()
    assert not list(out.glob("*.xlsx"))
