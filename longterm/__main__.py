"""Long-term stock list: 10 large, 10 mid and 10 small caps, checked on 10 years of data.

Run:
    python -m longterm           # write the report and print the list
    python -m longterm --email   # also email it

How stocks are picked:
    1. Price factors are tested on 10 years. Those that passed in the first half make up a
       score, and the second half shows how well that score worked.
    2. Index members are ranked on the score within their size group.
    3. Company health is shown for each pick but does not decide the list: leaving out weak
       companies did not help in the years it could be tested. The report repeats that test.
"""
from __future__ import annotations

import argparse
import logging

import pandas as pd

from longterm import company, figures, fundamental, prices, reasons, report, session, settings, study, technical
from longterm.settings import log

STYLE = study.LONG_TERM
TEST_YEARS, COMPANY_MONTHS = 10, 42
MIN_COVERAGE = 0.8  # of index members; below this Yahoo has failed and a list would mislead
HEALTHY = 0.5


def analyse(members: pd.DataFrame, history: dict[str, pd.DataFrame]) -> dict:
    """Test every factor, then pick and describe today's stocks."""
    close = history["Close"]
    turnover = (close * history["Volume"]).rolling(126, min_periods=60).mean()
    eligible = close.shift(252).notna() & close.ffill(limit=5).notna()
    months = study.month_ends(close.index)
    months = months[months >= close.index[-1] - pd.DateOffset(years=TEST_YEARS)]
    ahead = {h: study.forward_returns(history, days, STYLE.next_open) for h, days in STYLE.holds.items()}

    values = technical.values(history)
    results = study.run(values, ahead, turnover, eligible, months)
    chosen = study.choose(results, STYLE, STYLE.main_hold, months)
    if not chosen:
        raise SystemExit("No price factor passed the test, so there is nothing to pick stocks with")
    log.info(f"Price factors in the score: {', '.join(chosen)}")
    later = months[len(months) // 2:]
    score = study.combine(values, chosen, turnover, eligible, later)
    odds = study.odds(study.test_picks(score, ahead, turnover, eligible, later), STYLE)

    listed = [s for s in members.index if s in close.columns]
    recent = later[later >= close.index[-1] - pd.DateOffset(months=COMPANY_MONTHS)]
    # Company factors are tested on the stocks that were big enough at the time. Testing only
    # today's index members would flatter weak companies that happened to recover.
    then = {s for day in recent for s in study.size_groups(turnover.loc[day].where(eligible.loc[day])).index}
    records = company.get([*listed, *sorted(then - set(listed))])
    lenders = {s for s, r in records.items() if r.get("info", {}).get("sector") == "Financial Services"}
    accounts = fundamental.history(records, close, recent)
    company_tests = study.summarise(study.run(accounts, ahead, turnover, eligible, recent), STYLE.overlap(), True)
    share = fundamental.health(accounts, lenders)
    plain = score.loc[recent].where(share.notna())
    main = {STYLE.main_hold: ahead[STYLE.main_hold]}
    row = (study.TOGETHER, STYLE.main_hold)
    unfiltered, filtered = (study.odds(study.test_picks(s, main, turnover, eligible, recent), STYLE).loc[row]
                            for s in (plain, plain.where(share > HEALTHY)))

    perf = reasons.performance(close[listed])
    industries = reasons.industry_strength(perf, members)
    today = {name: table.iloc[-1] for name, table in values.items()}
    now = study.score_now(today, chosen, members.loc[listed, "size"].where(eligible.iloc[-1][listed]).dropna())
    on = session.now_ist().date()
    table = members.loc[listed].join(now.rename("score")).join(perf).dropna(subset=["score"])
    checked = pd.DataFrame({s: figures.calculate(records[s], table.loc[s, "price"], on) for s in table.index}).T
    table = table.join(checked.drop(columns=["sector", "industry"]))
    health = fundamental.health(fundamental.history(records, close, close.index[-1:]), lenders).iloc[0]
    table["weak"] = health.reindex(table.index) <= HEALTHY
    picks = pd.concat([
        g.nlargest(study.PICKS, "score").assign(rank=range(1, study.PICKS + 1))
        for _, g in table.groupby("size", sort=False)]).rename_axis("symbol")
    picks = picks.join(pd.DataFrame({s: reasons.biggest_day(close[s], history["Volume"][s]) for s in picks.index}).T)
    picks = picks.join(pd.DataFrame({s: reasons.explain(p, industries) for s, p in picks.iterrows()}).T)

    return {
        "as_of": f"{close.index[-1]:%Y-%m-%d}", "note": session.stale_note(close.index[-1].date()),
        "picks": picks, "odds": odds, "industries": industries,
        "winners": report.winners(perf, members, picks),
        "filter_note": report.filter_text(unfiltered, filtered),
        "price_factors": report.factor_table(study.summarise(results, STYLE.overlap()), report.MEANINGS, chosen),
        "company_factors": report.factor_table(company_tests, report.MEANINGS, {}),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the long-term stock list")
    parser.add_argument("--email", action="store_true", help="email the report as well")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)  # failures are counted and logged here instead

    members = prices.index_members()
    history = prices.price_history([*members.index, *prices.listed_symbols()])
    found = members.index.isin(history["Close"].columns).mean()
    if found < MIN_COVERAGE:
        raise SystemExit(f"Prices found for only {found:.0%} of index stocks; no report written")
    result = analyse(members, history)
    path = report.write(settings.OUTPUT_DIR / f"longterm_{result['as_of']}.xlsx", result)
    body = report.text(result)
    print(body)
    log.info(f"Report written to {path}")
    if args.email:
        report.send(body, path, result["as_of"])
        log.info("Report emailed")


if __name__ == "__main__":
    main()
