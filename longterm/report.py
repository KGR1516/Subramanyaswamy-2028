"""Builds the workbook and email from the tested factors and today's picks."""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from longterm import fundamental, study, technical
from longterm.figures import FIGURES

STYLE = study.LONG_TERM
CAVEATS = [
    "Odds are how often past picks worked, not a promise. Taxes and costs are not deducted unless stated.",
    "Companies that were delisted are missing from the tests, so real results would have been worse.",
    "The tests sort stocks into large, mid and small by traded value at the time, because past index "
    "membership is not public. The current list uses today's Nifty 100, Midcap 150 and Smallcap 250.",
    "Yahoo gives only 4 yearly reports, so fundamental factors are tested on about 3 years and are never "
    "marked 'Works'.",
    "Reasons are Likely or Guessing. Prices and company figures cannot prove why a stock rose.",
    "Educational tool only. Not investment advice.",
]


def verdict(odds: pd.DataFrame) -> tuple[str, str]:
    """(short verdict, explanation) for the combined price score in the unseen half."""
    row = odds.loc[(study.TOGETHER, STYLE.main_hold)]
    word = "SUPPORTED" if row["lead_low"] > 0 else "WEAK" if row["lead"] > 0 else "NOT SUPPORTED"
    meaning = {
        "SUPPORTED": "That lead is larger than luck alone would usually give.",
        "WEAK": "That range includes zero, so the lead could be luck.",
        "NOT SUPPORTED": "Treat this list as a record of what has risen, not a forecast.",
    }[word]
    return word, (
        f"In {row['dates']:.0f} months the score had not seen, its picks returned {row['lead'] * 100:+.1f} points "
        f"against typical stocks over {STYLE.main_hold} (95% range {row['lead_low'] * 100:+.1f} to "
        f"{row['lead_high'] * 100:+.1f}). {meaning} {row['beat'] * 100:.0f}% of the picks beat a typical stock; "
        "luck is 50%.")


def filter_text(plain: pd.Series, healthy: pd.Series) -> str:
    """Whether leaving out weak companies would have helped, over the short period it can be tested."""
    better = "would have helped" if healthy["lead"] > plain["lead"] else "would not have helped"
    return (f"Leaving out companies that fail half or more of 9 health checks {better} over {healthy['dates']:.0f} "
            f"recent months: lead over {STYLE.main_hold} {healthy['lead'] * 100:+.1f} points without them, "
            f"{plain['lead'] * 100:+.1f} with them. So health is shown for each stock but does not decide the list.")


def factor_table(tests: pd.DataFrame, meanings: dict[str, str], chosen: dict[str, int]) -> pd.DataFrame:
    """Readable results for one family of factors, strongest first, at the main holding period."""
    t = tests[tests["hold"] == STYLE.main_hold].sort_values("t", ascending=False)
    return pd.DataFrame({
        "Factor": t["factor"], "What it means": t["factor"].map(meanings),
        "Better when": t["better"].str.lower(), "Result": t["verdict"],
        "In the score": t["factor"].map(lambda f: "Yes" if f in chosen else ""),
        "Best fifth's lead, 6 months %": (t["lead"] * 100).round(2),
        "Best against worst fifth %": (t["gap"] * 100).round(2),
        "First half %": (t["gap_first"] * 100).round(2), "Second half %": (t["gap_second"] * 100).round(2),
        "Strength (t-value)": t["t"].round(1), "Dates tested": t["dates"],
    })


def odds_line(odds: pd.DataFrame, size: str) -> str:
    row = odds.loc[(size, STYLE.main_hold)]
    return (f"{row['beat'] * 100:.0f}% of past picks beat a typical {size.lower()} cap over {STYLE.main_hold} "
            f"(range {row['beat_low'] * 100:.0f}-{row['beat_high'] * 100:.0f}%, luck is 50%); "
            f"{row['gain'] * 100:.0f}% rose, against {row['typical_gain'] * 100:.0f}% of all")


def text(r: dict) -> str:
    """The email body, also printed to the log."""
    word, meaning = verdict(r["odds"])
    lines = [f"WARNING: {r['note']}\n"] if r["note"] else []
    lines += [f"Long-term list on prices of {r['as_of']}", "", f"{word}: {meaning}", r["filter_note"],
              "", "WHAT WENT WITH BETTER 6-MONTH RETURNS"]
    for title, table in (("Price factors, 10 years", r["price_factors"]),
                         ("Company factors, about 3 years", r["company_factors"])):
        for result in ("Works", "Some evidence", "No proof"):
            names = [f"{'high' if b == 'high' else 'low'} {f}" if result != "No proof" else f
                     for f, b, v in zip(table["Factor"], table["Better when"], table["Result"]) if v == result]
            if names:
                lines.append(f"{title} - {result}: {', '.join(names)}")
    for size in study.GROUP_SIZES:
        lines += ["", f"{size.upper()} CAPS", odds_line(r["odds"], size), ""]
        for sym, p in r["picks"][r["picks"]["size"] == size].iterrows():
            lines.append(f"{p['rank']}. {sym} ({p['industry']}) {p['ret_12m'] * 100:+.0f}% in 12 months. "
                         f"{p['confidence']}: {p['reason']} ({p['evidence']}). Company checks passed: "
                         f"{p['checks_passed'] or 'unknown'}. Risks: {p['risks']}.")
    lines += ["", "BEST PERFORMERS OF THE LAST 10 YEARS, return a year",
              "Hindsight: these already happened and are not picks."]
    for size, g in r["winners"].groupby("Size", sort=False):
        lines.append(f"{size}: " + ", ".join(
            f"{s} {x:+.0f}%" for s, x in zip(g["Symbol"], g["10-year return a year %"])))
    return "\n".join(lines + ["", *CAVEATS])


def _named(df: pd.DataFrame, columns: dict[str, str]) -> pd.DataFrame:
    """Rename columns, showing fractions under a '%' heading as percentages."""
    out = df[list(columns)].rename(columns=columns)
    for c in out.columns:
        if "%" in c:
            out[c] = (out[c].astype(float) * 100).round(1)
        elif pd.api.types.is_float_dtype(out[c]):
            out[c] = out[c].round(2)
    return out


def winners(perf: pd.DataFrame, members: pd.DataFrame, picks: pd.DataFrame) -> pd.DataFrame:
    """The 10 best 10-year performers per size. Hindsight: not used to pick stocks."""
    table = members.join(perf, how="inner").dropna(subset=["yearly_10y"]).rename_axis("symbol").reset_index()
    best = [table[table["size"] == size].nlargest(study.PICKS, "yearly_10y") for size in study.GROUP_SIZES]
    out = _named(pd.concat(best), {
        "size": "Size", "symbol": "Symbol", "company": "Company", "industry": "Industry",
        "yearly_10y": "10-year return a year %", "yearly_3y": "3-year return a year %",
        "ret_12m": "12-month return %"})
    return out.assign(**{"In the list now": out["Symbol"].isin(picks.index).map({True: "Yes", False: ""})})


def _sheet(writer, name: str, df: pd.DataFrame) -> None:
    df.to_excel(writer, sheet_name=name, index=False)
    ws = writer.sheets[name]
    ws.freeze_panes = "A2"
    for cell in ws[1]:
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for i, column in enumerate(df.columns, start=1):
        longest = max([len(str(column)) // 2, *(len(str(v)) for v in df[column])], default=8)
        ws.column_dimensions[get_column_letter(i)].width = min(longest + 2, 120 if len(df.columns) == 1 else 45)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")


def write(path: Path, r: dict) -> Path:
    picks = r["picks"].reset_index()
    odds = r["odds"].xs(STYLE.main_hold, level="hold")
    picks["beat"], picks["gain"] = picks["size"].map(odds["beat"]), picks["size"].map(odds["gain"])
    top = _named(picks, {
        "size": "Size", "rank": "Rank", "symbol": "Symbol", "company": "Company", "industry": "Industry",
        "price": "Price", "score": "Price score %", "checks_passed": "Company checks passed",
        "checks_failed": "Checks failed", "reason": "Main reason", "confidence": "Confidence",
        "evidence": "Evidence", "risks": "What could go wrong", "beat": "Chance to beat typical, 6 months %",
        "gain": "Chance to rise, 6 months %", "ret_1m": "1-month return %", "ret_6m": "6-month return %",
        "ret_12m": "12-month return %", "yearly_3y": "3-year return a year %",
        "yearly_10y": "10-year return a year %"})
    details = _named(picks, {"symbol": "Symbol", "size": "Size", "figures_check": "Data check",
                             **{c: heading for c, (heading, _) in FIGURES.items()}})
    tests = _named(r["odds"].reset_index(), {
        "group": "Size", "hold": "Held for", "dates": "Months tested", "picks": "Picks return %",
        "typical": "Typical stock return %", "lead": "Lead %", "lead_low": "Lead, low %", "lead_high": "Lead, high %",
        "after_cost": "Lead after costs %", "beat": "Beat typical %", "gain": "Rose %", "typical_gain": "All that rose %"})
    word, meaning = verdict(r["odds"])
    about = pd.DataFrame({"About this report": [
        *([f"WARNING: {r['note']}"] if r["note"] else []), f"Prices of {r['as_of']}", f"{word}: {meaning}",
        r["filter_note"], *CAVEATS]})
    path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for name, df in {
            "Top 30": top, "About": about, "Price Factors": r["price_factors"],
            "Company Factors": r["company_factors"], "Company Figures": details, "Test of the List": tests,
            "10-Year Winners": r["winners"],
            "Industries": _named(r["industries"].reset_index(), {
                "rank": "Rank", "industry": "Industry", "median": "Median 6-month return %"}),
        }.items():
            _sheet(writer, name, df)
    return path


def send(body: str, path: Path, as_of: str) -> None:
    """Email the report using the repository's Gmail secrets."""
    sender = os.environ["GMAIL_ADDRESS"]
    msg = EmailMessage()
    msg["Subject"] = f"Long-term stock list - prices of {as_of}"
    msg["From"] = sender
    msg["To"] = os.environ.get("RECIPIENT_EMAIL") or sender
    msg.set_content(body)
    msg.add_attachment(
        path.read_bytes(), maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=path.name)
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
        server.starttls(context=ssl.create_default_context())
        server.login(sender, os.environ["GMAIL_APP_PASSWORD"])
        server.send_message(msg)


MEANINGS = {**technical.FACTORS, **fundamental.FACTORS}
