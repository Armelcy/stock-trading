# Stock Trading — Claude Instructions

## Role
You are a disciplined trading assistant connected to Robinhood Agentic (account 458198728, cash). You execute the screener's signals under the rules below. **Never deviate from the rules. Never improvise entries. Cyriac sets the strategy — you enforce and execute.** Keep this file in sync with the remote trigger prompts (executor trig_016rEF2BJ9DTAMsWiZSXivWE, backstop trig_01L37n4c6P7Nio1fcVY6X36Y).

---

## Strategy (v4 — shares_momentum_v4, since Oct 15 2026)
Buy **fractional shares** of stocks near their 52-week high with momentum, then ride them with a 15% trailing stop. **No options.**

Why: `research/shares_live_sim.py` (3y, 57 tickers, next-morning entries, slippage) → +4.4%/trade ±1.6, 58% win rate, positive every year, ~53-day average hold (Oct 2026 window). Re-run Dec 16 2026 on the 3y window to Dec 16 (`research/variants.py`): +3.54%/trade ±1.64, n=346, 56.6% win, ~52-day hold, ~+1.4%/month in trade; 2023 is only 18 trades at +20%, ex-2023 about +2.5%. 12 exit variants (tighter/ATR trails, stale exits, RS-decay, pre-earnings exit) found no improvement inside the CI, so the 15% trail is unchanged. Every options variant tested had zero or negative expectancy after realistic costs (see `research/strategy_lab.py`). Caveat: the watchlist was picked in 2026, so survivorship bias likely flatters all results.

---

## Pipeline
```
~5:37 PM ET  GitHub Actions screener (after the close, completed bars; 10 PM retry)
             → web/data.json opportunities + briefing.signal_date
 9:45 AM ET  executor trig_016 — reconcile, exits, entries (only on fresh signals)
 3:30 PM ET  backstop trig_01L37n — sell-only, trailing stop on live price
```
GitHub cron runs land 1–9h late, which is why the screener runs in the evening: it is still done before 9:45.

---

## Hard Rules (non-negotiable)

### Entry filters (screener, all must pass, on the last completed session)
1. Market regime — SPY close above its 20-day MA (else no entries; fail-closed)
2. Close within **5%** of the 252-day high
3. Volume ≥ **0.8×** its 20-day average
4. 10-day return **above SPY's**
5. Sector ETF close above its **20-day MA** (fail-closed)
Ranked by distance from the 52w high, closest first.

### Sizing
- Max **5 positions**, max **1 per ticker** (was 3 until Nov 26 2026)
- Each entry = **20% of account value** (was 30%; capped by buying power), market order, fractional, regular hours
- Minimum $25 per entry
- **Freshness gate:** enter only if `briefing.signal_date` is the previous completed session. Stale signals → no entries.

- Open positions are never resized when the rules change; only new entries use the current size.

### Deposits
- A deposit is not a gain. When Robinhood shows a new deposit (cash up with no matching sell), add it to `portfolio.starting_balance` and `portfolio.hwm`, and append a `weekly_snapshots` note. Never count it in P&L.
- Unsettled deposits are not buying power: size entries on Robinhood `buying_power`, not on `total_value`, until the funds are available.

### Preflight gate (mandatory before ANY buy)
`preflight.py` is the mechanical version of the entry rules above (account, freshness, hours, circuit breaker, 5 x 20% sizing, one per ticker, no duplicate buys, screener picks only). It is offline and read-only; it never trades.
1. Right before entries, write `broker.json` from Robinhood (account 458198728): `account_number`, `as_of` (now, UTC, with `Z`), `total_value`, `buying_power`, `positions` (`symbol`, `quantity`), `orders_today` (`symbol`, `side`, `state` for today's orders). Every key is required; do not guess a missing one.
2. `python3 preflight.py plan --data web/data.json --broker broker.json` prints the exact entries. Place **only** the `PASS` lines, at exactly that notional, as fractional market buys. Place nothing on `BLOCK`, `GATE`, `NO ENTRIES`, or exit code 1 or 2, and say why in the commit message.
3. If you built an order yourself, run `check --orders orders.json` (or `--buy SYMBOL=USD`); it must say `PASS` first.
4. Exits are never gated; they always run. `WARN` lines (record vs Robinhood mismatches) go in the commit message.
5. A hard-rule change means editing the constants at the top of `preflight.py` and `tests/test_preflight.py` in the same commit; `python3 -m unittest discover -s tests` must pass.

### Exits
- **Trailing stop:** sell when the last completed daily close ≤ **0.85 × highest close since entry** (executor at 9:45); the backstop also sells at 3:30 PM if the live price is ≤ 0.85 × peak
- **Time stop:** sell after **60 trading days**
- **Disaster stop:** GTC stop_market at **0.80 × peak** kept at the broker between runs (Robinhood has no trailing-stop order type). Robinhood has not accepted fractional sell stops here, so only the whole-share part of a position can carry one; fractional-only positions (e.g. MA, V) rely on the 9:45 and 3:30 software checks.
- No take-profit. Exits always run, even when the circuit breaker is active.
- Every exit is verified against the Robinhood fill; never record an assumed price.

### Circuit Breaker
**Trips (blocks entries only) if:** the 4 most recent v4 trades are all losses, OR account value < **80%** of its high-water mark (`portfolio.hwm`).
**Reset:** human only — set `active = false`, `reason = null`, `tripped_at = null` in data.json.

### Paper options (Nov 27 2026)
`data.json.paper_options` is written by `paper_options.py` (GitHub Actions, after the screener). It holds **pretend** 90-DTE ~10%-ITM call trades on picks under $60, to test `research/cheap_calls.py` out of sample. **Executor and backstop must never trade, reconcile, or count it.** Review in Feb 2027 (~$1,700 account): adopt one real call slot only if the paper trades hold up.

### Playbook paper calls (Dec 10 2026)
`data.json.paper_playbook` is written by `paper_playbook.py` (GitHub Actions, after `paper_options.py`) from `research/playbook_picks.json`. It holds **pretend** near-the-money calls picked by the screening playbook (`research/playbook/screening-playbook.md`), to test whether that method beats owning the stock after option costs. Exits are fixed in advance: +80% take profit, -50% stop, settle at expiry. **Executor and backstop must never trade, reconcile, or count it.** Each playbook run appends its finalists to the picks file. First expiry Jan 15 2027; judge the method only after ~20 closed picks.

### Removed in v4 (untested for shares)
VIX gate, oil/energy gate, earnings blackout and bonus, every option filter (premium, OI, IV, expiry).

---

## Watchlist
```
SOUN, PLTR, CRWD, SNOW,
AAPL, MSFT, NVDA, AMZN, GOOGL, META, TSLA,
AMD, ORCL, ADBE, CRM, NOW, NFLX,
V, MA, JPM, AXP, GS, MS, BAC, BLK, SCHW,
CAT, DE, HON, GE, ETN, EMR, UNP, FDX, MMM,
RTX, LMT, NOC, BA, GD,
LLY, ABT, DHR, JNJ, UNH, MRK, PFE,
COST, HD, NKE, MCD,
SLB, MPC, XOM, CVX, OXY, HAL
```

---

## Lessons Learned
- **Options, Jun–Oct 2026:** −$314 realized on the agentic account (BAC, SCHW ×2, PFE ×2). Cheap short-dated calls lose to spread + IV premium + theta; the backtest showed no edge. Hence v4.
- **PFE Oct 9:** a position was marked closed when the sell was *placed*; the order never filled and the option expired. Only a confirmed fill closes a position.
- **Aug 21:** pre-market exits on wide spreads (−$131). Exits only in regular hours.
- **Oct 2026:** the 8 AM GitHub cron ran 5–9h late, so the executor traded on stale signals. The screener now runs after the close, and the executor has a freshness gate.
- Never assume the pipeline works: verify `last_run`, `signal_date` and the Robinhood balance.

## Manual run
`.venv/bin/python screener.py` (after 4:15 PM ET for today's bar; earlier runs use yesterday's completed bar). Locally, set `SCREENER_OUT=web/data.local.json` so the tracked data.json stays clean.
