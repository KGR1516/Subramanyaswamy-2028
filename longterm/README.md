# Long-term stock list

Lists 10 large, 10 mid and 10 small caps for holding 6-12 months, with the evidence for
each. Separate from the dashboard in this repository. Day-to-day scanning is in
[srikanth-stock-2](https://github.com/KGR1516/srikanth-stock-2).

```bash
pip install -r requirements-longterm.txt
python -m longterm
```

The report goes to `output/`. `.github/workflows/longterm.yml` emails it on the 1st of each
month, using the `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` and `RECIPIENT_EMAIL` secrets.

## How stocks are picked

1. 12 price factors are tested every month over 10 years, on all listed NSE shares.
2. Factors that passed in the first 5 years make up a score. The last 5 years, which played
   no part in that choice, show how well the score worked. The report opens with the verdict.
3. Index members are ranked on the score within their size group.
4. Company health is shown for each pick but does not decide the list, because leaving out
   weak companies did not help in the years it could be tested. Each report repeats that test.

## Limits

- Company factors can only be tested on about 3 years, because Yahoo gives 4 yearly reports.
- Delisted companies are missing, so past results look better than real life.
- Reasons are tagged Likely or Guessing. They are not proof.
- Not investment advice.

## Files

| File | Role |
|---|---|
| `prices.py` | index members and 13 years of daily prices |
| `company.py` | yearly accounts and key figures, saved between runs |
| `technical.py`, `fundamental.py` | the factors, with what each one means |
| `study.py` | tests factors and the combined score |
| `figures.py` | 32 checked figures per company |
| `reasons.py`, `report.py` | explanations, workbook and email |
