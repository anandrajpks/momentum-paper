# Momentum Strategy: Pause and Stop Rules, and Monthly Checklist

**Date:** 8 December 2026 (levels updated after the point-in-time rerun). **Money in this strategy:** ₹50,000 (your cap, kept apart from everything else).

These are **my proposed numbers, not yours yet.** Edit them, then write your final version down before the first order. Once you are live, change them only at a month end, never in the middle of a fall.

Where the levels come from:
- The point-in-time backtest's worst fall was −25.7%, and −29.1% when every fill was 2 days late. The longest time below a peak was 2.93 years.
- The Monte Carlo gave a 65% chance of a fall worse than 20% in five years, and 18% (25% with a 3-point haircut) for worse than 30%.
- About 10% to 21% of early index weight could not be priced, so real falls may still be deeper.

---

## Part 1: Fall-from-peak levels (measured on the strategy's own value, including cash)

| Fall from the highest value | What it means | What you do |
|---|---|---|
| 0% to −15% | Normal. Happens often | Nothing. Follow the rules |
| −15% to −30% | Inside or near the tested range (worst −25.7%; −29.1% with late fills) | Nothing changes. Write one line in the log: date, value, what the gate says |
| Below −30% (₹35,000 left) | Deeper than the tested worst. Roughly 18% to 25% likely over five years even if the strategy behaves as tested | **Review** (see Part 3). Keep following the rules unless the review finds a data or execution fault |
| Below −35% (₹32,500 left) | Well outside the tested range | **Stop buying.** Move everything to the liquid fund. Restart only under the restart rule below |
| Below −40% (₹30,000 left) | Far outside the tested range | **Hard stop.** Strategy closed. Withdraw. Do not restart for at least 6 months |

A fall alone does not prove the strategy is broken, and a recovery alone does not prove it works.

## Part 2: Other triggers

| Trigger | Action |
|---|---|
| Below a previous peak for more than 3.5 years (the backtest's longest was 2.93) | Review |
| Two calendar years in a row with a loss | Review. Do not change rules |
| Average fill is more than 0.5% worse than the signal-day close over the last 20 trades | Review costs and order timing. Costs may be higher than modelled |
| Total costs in a year exceed the 0.5% per side model | Review the flat fees on ₹5,000 positions |
| A held stock moves more than 50% in one day, or its price is missing | Do not trade that stock until you check for a split, bonus or demerger on NSE |
| A new stock appears on ASM or GSM, or its pledge rises above 20% | Do not buy it. If held, check the review output and decide at the next review |
| After 24 months live, return is below the liquid fund while the Nifty 500 is higher | Retirement review (see below) |

**Retirement review:** compare your live return, after real costs, with the 10% to 14% a year range I gave as a planning range (point-in-time backtest: 16.5% before realistic costs). Do not judge sooner than 18 to 24 months. Before that, there are too few trades. About 29 trades a year means 100 trades takes over 3 years.

## Part 3: What a review means

1. Rerun the review and the backtest with the newest prices. Check the data for jumps, missing stocks and splits.
2. Compare your actual fills with the model's prices.
3. Check whether the market gate and the weekly 200-day exit fired as designed.
4. Write down the finding and your decision.
5. **No rule changes in the same review.** Changing rules is a separate decision, tested on its own with a pass mark set in advance.

## Part 4: Restart rule (after a stop)

Restart only when all of these are true:
- The Nifty 500 gate is on.
- You have written down why the stop happened.
- You have checked that the cause was not a data or execution fault you can still fix.
- You are starting again with the same ₹50,000 cap, not more.

---

## Monthly and weekly checklist

### Every Friday evening (or the last trading day of the week), about 5 minutes
1. Run `MODE="review"` after the market closes.
2. Read: "Last trading day of the week: yes". Look at the gate (ON or OFF).
3. If the gate is OFF: sell everything and hold the liquid fund.
4. If a held stock closed below its 200-day EMA: it shows as SELL.
5. Place the orders at the **next trading day's close**, as in the backtest.

### Last trading day of each month, about 15 minutes
1. Fill in `HOLDINGS` with what you really own (quantity and average price).
2. Run `MODE="review"`. Wait for the Screener and NSE steps to finish.
3. Read the BUY, HOLD, SELL list and the skipped list.
4. Check by hand on NSE: results or news in the next few days, and the ESM list (the code does not check it).
5. Check Zerodha's charges calculator for the actual cost of the orders.
6. Place orders at the next trading day's close.
7. In March, June, September and December the rules reweight the full list, so expect more trades.

### Log after every order (a simple sheet is enough)
| Date | Symbol | Signal-day close | Fill price | Quantity | Charges paid | Reason (buy, rank exit, 200 EMA exit, gate off) |
|---|---|---|---|---|---|---|

### Log at every month end
- Strategy value (stocks plus liquid fund) and the highest value so far.
- Fall from the highest value (use Part 1).
- Backtest value for the same period, if you have it, and the difference.
- Total costs paid so far.

### Never
- Do not add top-ups on a falling month to "average down".
- Do not override the list with your own picks.
- Do not use leverage or margin.
- Do not change a rule during a fall.

---

*Proposed rules for a research strategy. Not investment advice. The levels use backtest figures on a survivor-biased universe and are not forecasts.*
