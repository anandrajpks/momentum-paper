# Graph Report - gsrc  (2026-12-12)

## Corpus Check
- 12 files · ~40,817 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 351 nodes · 760 edges · 19 communities (15 shown, 4 thin omitted)
- Extraction: 97% EXTRACTED · 3% INFERRED · 0% AMBIGUOUS · INFERRED: 25 edges (avg confidence: 0.86)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- momentum_paper_tool.py
- pandas
- Engine
- nse_data.py
- momentum_v4_FINAL_frozen.py
- simulate
- review_today
- run
- Momentum Paper Tool on GitHub: Setup From Scratch
- Momentum Strategy: Pause and Stop Rules, and Monthly Checklist
- bootstrap_report
- Prices
- checks_report
- Frozen plan spec (8 Dec 2026) - input for the paper-trading tool
- load_data
- load_surveillance
- prepare
- Prices
- README.md

## God Nodes (most connected - your core abstractions)
1. `Engine` - 37 edges
2. `selftest()` - 21 edges
3. `run_book()` - 19 edges
4. `D()` - 16 edges
5. `run()` - 16 edges
6. `simulate()` - 14 edges
7. `review_today()` - 14 edges
8. `build()` - 13 edges
9. `Store` - 13 edges
10. `paper_run()` - 13 edges

## Surprising Connections (you probably didn't know these)
- `8. Step 6: After that, it runs itself` --references--> `run()`  [INFERRED]
  GitHub_Setup_Guide.md → momentum_v4_FINAL_frozen.py
- `8. Step 6: After that, it runs itself` --references--> `report()`  [INFERRED]
  GitHub_Setup_Guide.md → momentum_paper_tool.py
- `8. Step 6: After that, it runs itself` --references--> `resume()`  [INFERRED]
  GitHub_Setup_Guide.md → momentum_paper_tool.py
- `build()` --calls--> `read_all()`  [EXTRACTED]
  analytics_tools.py → ohlc_tools.py

## Import Cycles
- None detected.

## Communities (19 total, 4 thin omitted)

### Community 0 - "momentum_paper_tool.py"
Cohesion: 0.05
Nodes (32): 8. Step 6: After that, it runs itself, backup(), build_dashboard(), chart(), check_supported(), _clean(), comparison(), cut() (+24 more)

### Community 1 - "pandas"
Cohesion: 0.09
Nodes (35): build(), excursions(), _f(), heat(), trips_from_ledger(), build(), dataset_a(), dataset_b() (+27 more)

### Community 2 - "Engine"
Cohesion: 0.13
Nodes (5): charges(), D(), Engine, r2(), run_book()

### Community 3 - "nse_data.py"
Cohesion: 0.16
Nodes (8): bhavcopy(), index_bar(), _num(), override_recent(), patch_bench(), patch_stocks(), selftest(), _weekdays()

### Community 4 - "momentum_v4_FINAL_frozen.py"
Cohesion: 0.18
Nodes (11): attach_quality(), _clean_label(), _eps_growth(), fetch_screener(), _find_row(), load_fundamentals(), load_screener_csv(), _num() (+3 more)

### Community 5 - "simulate"
Cohesion: 0.17
Nodes (12): bond_series(), _cagr(), _line(), munger2_report(), go(), table(), munger_report(), go() (+4 more)

### Community 6 - "review_today"
Cohesion: 0.12
Nodes (10): fund_flags(), _is_month_end(), _is_week_end(), quality_percentile(), read_holdings(), review_today(), scores(), select() (+2 more)

### Community 7 - "run"
Cohesion: 0.17
Nodes (10): against_investing_less(), blend(), eligible(), metrics(), print_verdicts(), quality_common_period(), relative_strength(), run() (+2 more)

### Community 8 - "Momentum Paper Tool on GitHub: Setup From Scratch"
Cohesion: 0.15
Nodes (12): 10. What could go wrong, 11. The files, 12. Moving to private later, 1. How it works, 2. One decision first: public or private repository, 3. Step 1: Create the GitHub account (5 minutes), 4. Step 2: Create the repository (2 minutes), 5. Step 3: Upload the files (10 minutes) (+4 more)

### Community 9 - "Momentum Strategy: Pause and Stop Rules, and Monthly Checklist"
Cohesion: 0.17
Nodes (11): Every Friday evening (or the last trading day of the week), about 5 minutes, Last trading day of each month, about 15 minutes, Log after every order (a simple sheet is enough), Log at every month end, Momentum Strategy: Pause and Stop Rules, and Monthly Checklist, Monthly and weekly checklist, Never, Part 1: Fall-from-peak levels (measured on the strategy's own value, including cash) (+3 more)

### Community 10 - "bootstrap_report"
Cohesion: 0.20
Nodes (8): bootstrap_report(), full_analysis(), _path_stats(), performance_report(), small_account_check(), _stationary_indices(), _streaks(), trade_frame()

### Community 12 - "checks_report"
Cohesion: 0.25
Nodes (4): checks_report(), deflated_sharpe(), jump_audit(), tri_proxy()

### Community 13 - "Frozen plan spec (8 Dec 2026) - input for the paper-trading tool"
Cohesion: 0.29
Nodes (6): Added 10 Dec 2026, Frozen plan spec (8 Dec 2026) - input for the paper-trading tool, Frozen settings (CFG), How the tool should call the code, Known limits, Tested results (point-in-time membership, 2008 to 8 Dec 2026, after cost 0.4% and tax)

### Community 14 - "load_data"
Cohesion: 0.29
Nodes (4): _ensure(), load_data(), load_universe(), refresh_prices()

### Community 15 - "load_surveillance"
Cohesion: 0.40
Nodes (3): load_surveillance(), _read_surv_file(), _walk_surv()

## Knowledge Gaps
- **4 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Engine` connect `Engine` to `momentum_paper_tool.py`, `Prices`?**
  _High betweenness centrality (0.134) - this node is a cross-community bridge._
- **Are the 3 inferred relationships involving `selftest()` (e.g. with `.load()` and `.read()`) actually correct?**
  _`selftest()` has 3 INFERRED edges - model-reasoned connections that need verification._
- **Should `momentum_paper_tool.py` be split into smaller, more focused modules?**
  _Cohesion score 0.05093167701863354 - nodes in this community are weakly interconnected._
- **Why does `8. Step 6: After that, it runs itself` connect `momentum_paper_tool.py` to `Momentum Paper Tool on GitHub: Setup From Scratch`, `run`?**
  _High betweenness centrality (0.074) - this node is a cross-community bridge._
- **Are the 9 inferred relationships involving `run_book()` (e.g. with `.alert()` and `.corporate_actions()`) actually correct?**
  _`run_book()` has 9 INFERRED edges - model-reasoned connections that need verification._
- **Should `pandas` be split into smaller, more focused modules?**
  _Cohesion score 0.09344262295081968 - nodes in this community are weakly interconnected._
- **Why does `Momentum Paper Tool on GitHub: Setup From Scratch` connect `Momentum Paper Tool on GitHub: Setup From Scratch` to `momentum_paper_tool.py`?**
  _High betweenness centrality (0.063) - this node is a cross-community bridge._