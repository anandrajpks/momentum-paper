# Project map (paste this, not the code, into a new chat)

Momentum paper-trading book on GitHub Actions. Repo: anandrajpks/momentum-paper. Dashboard: anandrajpks.github.io/momentum-paper. Not investment advice.
Real plan: Rs 50,000, 10 stocks, Zerodha. Rules are frozen (fingerprint 2683b59d4a321221); backtest 16.39%/yr, worst fall -23.08%, Sharpe 0.65.

## The rules (what the strategy really uses)
- Market gate: Nifty 500 close above its 200-day simple average, checked weekly. Off = all stocks sold, money in liquid fund.
- Stock trend: adjusted close above its 200-day EMA (ewm span 200, adjust=False). Held stock closing below it at week end is sold.
- Relative strength: stock 126-day return minus Nifty 500 126-day return > 0 (to buy).
- Score (nse_6_12): 0.5*z(12m return / 12m vol) + 0.5*z(6m return / 12m vol). Buy top 10, keep a holding while rank <= 20. Sector cap 3. Equal weight, trim 13%.
- Screens: price >= 50, 63-day median traded value >= Rs 5 crore, top 250 by 126-day traded value, not most volatile 10%, <= 5 circuit days. Live: ASM/GSM, pledge, loss-making.
- Volatility target 20% (exposure = min(1, 20% / portfolio vol)). Quarterly full reweight, monthly rank review. Fills at next close. Cost 0.4% per side in the model.
- NOT rules (reference only on charts): Supertrend(10,3), 50/150-day averages, weekly Supertrend gate (all switched off in the frozen config).

## Files and data flow
momentum_v4_FINAL_frozen.py (strategy, never edited) <- momentum_paper_tool.py (paper book: state, ledger, dashboard.json) <- nse_data.py (NSE end-of-day files for the newest days, Yahoo is the backup)
ohlc_run.py -> ohlc_tools.py (daily OHLC store data/ohlc, EMAs) + analytics_tools.py (MFE/MAE, heat, correlation -> docs/analytics.json)
rank_snapshot.py (daily ranks -> docs/ranks.json) ; evidence_tools.py (datasets + checks + maths -> docs/evidence.json, data/datasets/*.csv)
.github/workflows/daily.yml runs all of it weekdays at about 18:47, 20:13, 21:07 and 22:41 IST (several tries because GitHub drops scheduled runs); docs/index.html is the tabbed dashboard.
Code graph: graphify-out/GRAPH_REPORT.md (open graph.html for the picture). Refresh: copy *.py *.md into an empty folder, run `graphify update .`.

## Data
Dataset A data/datasets/trades.csv (one row per trade). Dataset B data/datasets/snapshots.csv (one row per day) and snapshot_positions.csv (one row per stock per day).
Returns use adjusted prices; trade values use raw prices; corporate actions appear in data/ledger.csv as CORP_ACTION.

## Habits
Never write to main: branch + pull request, user merges. Run workflow mode `run` after 18:00 IST on weekdays. Prices: Yahoo history, NSE for newest days.
