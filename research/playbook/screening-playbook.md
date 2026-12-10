# Stock Screening Playbook (v2)

Method and record, not financial advice. Nothing in this process places, changes or cancels an order.
v1 written Dec 9 2026 with the first run ("Energy, AI Chips and Utilities: Side-by-Side Picks"). v2 (Dec 10 2026) adds the fit check, fixed cutoffs and a results log. Changes are listed at the bottom.

## How this playbook is used

It narrows where to look. It is not a forecast. Every idea ends in one of two places:
1. **Shares candidates**: names near their highs that the shares screener (`screener.py`, v4) may pick once its regime filter allows entries.
2. **Paper calls**: pretend option trades logged in `research/playbook_picks.json` and scored by `paper_playbook.py`. No real option money until the paper results justify it (see Step 0).

## Step 0: Fit check (v2, new)

Run before any research. If a check fails, say so up front and still allow research, but do not size a real trade.
- **Regime**: where is SPY against its 20-day MA? The tested shares edge needs SPY above it. Note the state at the top of the run.
- **Cash**: contract cost must fit available cash after reserving 20% of account value for each open share slot. Cash is the constraint, not the table's example limit.
- **Structure**: the tested structures say near-the-money calls with 30 to 60 days left lose after costs (-1.5% and -0.5% per trade in the Oct 2026 strategy lab). Shares with the 15% trailing stop are the only structure with a measured edge (+4.4% per trade). Any option idea must beat owning the stock.
- **Real money gate**: no real options until the paper log has at least 20 closed picks, the average call return beats the average stock return over the same days, and the account is near $1,700 (Feb 2027 review).

## Step 1: Start from a pattern, not a ticker

1. Name the event in one line and its date (example: first rate hike of a cycle).
2. List past cases of the same event and confirm exact dates by search each time (2004, 2015, 2022 for rate hikes).
3. Use the same windows for every case: first 6 months and first 12 months. Rank sectors by return in each.
4. Keep sectors that led in more than one cycle. Mark single-cycle leaders as one-offs.
5. For every run, ask what caused it. Separate the event from other shocks at the same time (the 2022 oil shock is the example). A run with an outside cause does not count as evidence.
6. Compare past cases with today: rates, oil, inflation, earnings. Note what differs.
7. Check the last two or three months of each shortlisted sector. Do not assume it still leads (chips were down more than 10% for two months before the early-December bounce).
8. Write a short list of sectors, one line of reason each.

Caveat to state every time: three cycles is a sample of three.

## Step 2: The three-test screen (fixed cutoffs, v2)

All three must pass, and the stock must trade on Robinhood. These are starting values. Tune them from paper results, one change at a time, and log each change below.

| Test | Cutoff |
|---|---|
| A. Analysts | at least 70% Buy, at least 15 analysts, rating data no older than 60 days (stale data is flagged and cannot pass) |
| B. Trend | within 10% of the 52-week high |
| C. Options | listed on Robinhood; near-the-money call open interest at least 500 and bid-ask gap at most 15% of the mid price |

Cost gate (v2, new): the break-even move must be at most 0.6 x (implied vol x sqrt(days to expiry / 365)). Calls that need more than that are priced to lose.

## Step 3: Run it sector by sector

- Build a list of 18 or more names in the sector.
- Pull fundamentals, analyst ratings and quotes for each.
- Drop names that fail the tests. Keep the closest few.
- Confirm the options chain exists for the survivors.
- Covered so far: energy, AI chips, utilities. Suggested but not run: financials, health care.

## Step 4: Price the options and test their quality

For each survivor, price near-the-money calls at two expiries and record:
- Break-even (strike plus price paid) and the move it needs.
- Bid-ask gap as a share of price (a cost you pay immediately).
- Open interest (liquidity).
- Implied volatility.
- Stale-quote check: say when the quotes were taken and any later moves (example: Broadcom after-hours jump). A stale quote cannot be a paper entry.
- Sizing view: contracts that fit the real cash limit from Step 0.

## Step 5: Credibility and headline check

- Check news for each finalist before ranking.
- A name can pass the options test and still be dropped for credibility. Keep the two questions separate.
- Treat single-source reports as unconfirmed.

## Step 6: Technical details before deciding

- Delta (move per $1 of stock, roughly the chance of finishing in the money) and theta (daily decay).
- Implied versus realized volatility (realized = annualized standard deviation of daily log returns, last 22 trading days). Short and noisy; one-off jumps distort it.
- Earnings dates against the expiry. Robinhood marks dates tentative, so confirm.
- Ex-dividend dates (not pulled in run 1). A call holder gets no dividend and the stock usually drops by it on the ex-date.
- Next expiry cycle: more time costs more but decays more slowly.

## Step 7: Rank and write it up

One side-by-side doc: stocks table, options table, what each has going for it and its main risk, what to avoid, backdrop, decision checklist, gaps and sources. Give a direct ranking with the reason, not a menu.

## Step 8: Before buying anything

- How much can I lose entirely on each contract? A long call can go to zero.
- What is the exit plan: profit target and loss cut, written before entry?
- What events fall before expiry: Fed meetings, earnings, oil headlines?
- Would owning the stock be better than the option, given the bid-ask gap?
- How many picks move together? (Run 1: WMB, LNG, TRGP and ET are one gas and pipeline bet.)

## Step 9: Log the run (v2, new)

1. Append each ranked finalist you would consider to `research/playbook_picks.json`: id, ticker, strike, expiry, opened, entry (the ask at the quote time), stock_entry, rank.
2. Only quotes that are current at logging time can be entries.
3. `paper_playbook.py` marks every pick each evening and closes it at +80%, -50% or expiry. It records the call return and the stock return side by side.
4. Fill in the run log below when the picks close.

## Quality checks that caught errors in run 1

- Recheck every claim against the data before it goes in the doc ("-0.0%" display, a wrong in-the-money label, contract counts in the $1,000 table).
- Read the doc back after writing and update "Gaps and sources" to match what was checked.
- Label anything thin or noisy (one month of volatility, tentative dates, differing analyst counts by source).

## Run log

| Run | Event | Sectors | Picks logged | Scored | Result |
|---|---|---|---|---|---|
| 2026-12-09 | Fed first hike of cycle (4.00 to 4.25%, more signaled for 2027) | energy, AI chips, utilities | WMB Jan75C, LNG Jan330C, CVX Jan210C (all expire 2027-01-15) | pending | pending |

First read: Jan 15 2027. Day-one marks show the spread cost directly (calls were 10 to 16% down with the stocks flat).

## Open improvements (ordered)

1. After the Jan 15 picks close, compare call return to stock return and decide which cutoffs to tighten.
2. Pull ex-dividend dates and the Greeks for every finalist, not just some.
3. Run financials and health care.
4. Test the three-test screen on history: did names passing A, B and C beat the sector ETF over the next 60 days? Needs historical analyst data; check what is available before promising this.
5. Run the playbook for shares only and compare with the v4 screener picks over the same weeks.

## Changelog

- v1 (Dec 9 2026): first run, eight steps and the next-time checklist.
- v2 (Dec 10 2026): added Step 0 fit check, fixed cutoffs and the cost gate, Step 9 logging, run log, open improvements. WMB, LNG and TRGP added to the screener watchlist and backtest universe.
