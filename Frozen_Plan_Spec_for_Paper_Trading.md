# Frozen plan spec (8 Dec 2026) - input for the paper-trading tool

Code: `momentum_v4_FINAL_frozen.py` (same as `momentum_v4_colab.py`, 2393 lines). Default settings ARE the frozen plan. Do not change them.

## Frozen settings (CFG)
| Setting | Value |
|---|---|
| Universe | Nifty 500, top 250 by traded value, price >= Rs 50, median traded >= Rs 5 cr |
| Score | RANK="nse_6_12" (6m and 12m return / 1-year volatility, Z-scored, no month skipped) |
| Stocks | N=10, EXIT_RANK=20, SECTOR_CAP=3, equal weight, STOCK_CAP 10%, TRIM_CAP 13% |
| Buy filters | above 200-day EMA, beat Nifty 500 over 126 days (buy only), drop most volatile 10%, circuit days <= 5 |
| Stock exit | weekly: close below 200-day EMA (STOCK_EXIT_CHECK="W") |
| Market gate | GATE="ma200", checked weekly; OFF = all to liquid fund |
| Volatility target | 20% |
| Rebalance | ranks reviewed every month end; full reweight Mar/Jun/Sep/Dec |
| Idle money | liquid fund (GOLD_MODE="none", PARK=None) |
| Fills | next close (EXEC_DELAY=0) |
| Cost | COST=0.004 per side; tax on (STCG 20%, LTCG 12.5%, Rs 1.25 lakh free, slab 30%) |
| Account | ACCOUNT=50,000 |
| Switched off | HIGH_NEAR=None, quality filter, MAX_BETA, TRAIL_STOP, PARK |

## Tested results (point-in-time membership, 2008 to 8 Dec 2026, after cost 0.4% and tax)
16.39% a year, worst fall -23.08%, Sharpe 0.65, longest below a peak 2.6 yrs, 551 trades, win rate 50.8%.
Planning range: 10% to 14% a year; falls of 25%+ possible. Survivorship bias reduced, not removed.

## How the tool should call the code
- Daily signal: `MODE="review"`, `MEMBERSHIP_CSV=None`, `HOLDINGS=` paper holdings (dict or CSV: symbol,qty,avg_price).
- Output the tool must log: action, symbol, qty, price, rank, reason, gate state, vol scale.
- Act on SELL / gate-OFF checks at week end; ranking at month end; otherwise only if the gate turned OFF.
- Paper fills: next close after the signal (same rule as the backtest).
- Stop rules: see `Pause_Stop_Rules_and_Monthly_Checklist.md`.

## Known limits
Surveillance (ESM) not checked; fractional vs whole-share rounding on Rs 5,000 slots; DP fee on small sales; a fill 2 days late deepens the worst fall to about -29% in the earlier test.

## Added 10 Dec 2026
New switches `MAX_PRICE`, `RANDOM_SEED`, `N_RANDOM` and `MODE="munger"` (attack tests). All default off; the plan's results are unchanged (checked: max difference 0.0).
New in round two: `MODE="munger2"` (lean-plan test and extra controls). Default results unchanged.
