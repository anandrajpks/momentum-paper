# External repos reviewed for the momentum book (2026-12-17)

Both repos are MIT licensed, so ideas and small formulas can be reused with credit. Nothing here changes the frozen rules (fingerprint 2683b59d4a321221). Not investment advice.

Method: each repo was cloned, mapped with graphify (code graph, no LLM cost), then the relevant files were read. Graph sizes: quant-formulas-trading 235 nodes and 544 edges; indian-day-trader 1,849 nodes and 4,671 edges, after removing its bundled web build.

## 1. DipperPol/quant-formulas-trading — worth using in part

A small Python library (`quantdesk`, 539 lines, tested) of textbook formulas: sizing, portfolio, risk, volatility, execution, options, stat-arb, market making.

What our dashboard already matches (checked line by line against `evidence_tools.py`): Sharpe, Sortino, max drawdown, Calmar, historical VaR, CVaR 95%. Same formulas, same 252-day annualisation. No change needed.

What we can use:

| Idea | From | Why it helps us | Use |
|---|---|---|---|
| Deflated Sharpe ratio (DSR) and probabilistic Sharpe ratio (PSR) | `risk.py` (Bailey and Lopez de Prado) | We tested many variants this month (cap 2 vs 3, four sector-first versions, three gate-off versions). The best of many tries looks better than it is. DSR says how likely the frozen strategy's Sharpe 0.76 is to be luck after that many tries. | Research script only. Inputs: daily returns of the frozen backtest from the runner cache, number of variants tried. Report one number. |
| Parametric (normal) VaR next to historical VaR | `risk.py` | With under 60 days of data the historical 5th percentile is unstable. The normal version is smoother. | Optional extra row on the Risk page. Label it clearly. |
| Risk contribution per stock | `portfolio.py` `risk_contributions` | Shows which holding drives the book's risk. Display only, no change to equal weight. | Optional dashboard item once there is enough history for a covariance matrix. |
| EWMA volatility (RiskMetrics, lambda 0.94) | `risk.py` | A second view of current volatility next to the 20% target. | Reference only. The frozen vol target stays as is. |

Not useful for us: Kelly and fractional Kelly, risk parity, min-variance and Black-Litterman (all conflict with frozen equal weight), GARCH, options, market making, pairs trading, Hurst and OU half-life, execution models (our orders are small).

## 2. iamsanaur/indian-day-trader — little value

An intraday and F&O toolkit: option chains, spreads, opening range, VWAP, risk gate, order tickets, Dhan API, web and phone apps. Different horizon and instruments from a weekly delivery momentum book. Its own README says about 9 in 10 individual F&O traders lose money.

One useful check: `charges.py` holds a full Indian charge schedule. Compared with ours for equity delivery:

| Item | Ours | Theirs | Same? |
|---|---|---|---|
| STT on delivery | 0.1% both sides | 0.1% both sides | yes |
| Stamp duty | 0.015% buy | 0.015% buy | yes |
| SEBI fee | Rs 10 per crore | Rs 10 per crore | yes |
| GST | 18% on brokerage, SEBI, exchange | 18% on the same | yes |
| NSE transaction charge | 0.00322% | 0.00297% | no, differs by 0.00025% |

The exchange charge gap is about Rs 0.25 per Rs 1 lakh traded. Tiny, but our code comment says "check the current figure". To do: compare with Zerodha's charge calculator and update `EXCH` in `momentum_paper_tool.py` if ours is stale. Do not copy their number without checking, since their rates come from one source and the repo is a month old.

Everything else (intraday indicators, option strategies, Dhan data client, apps) is out of scope. We have our own NSE and ASM/GSM data path.

## Suggested next steps, in order

1. Verify the NSE exchange charge on Zerodha's calculator and fix `EXCH` if needed. A one-line change; it affects paper results slightly, so record it in the rulebook.
2. Add a research script that computes PSR and DSR for the frozen backtest. Read-only, no rule change.
3. Optional: parametric VaR row and per-stock risk contribution on the dashboard after 60 or more trading days.

Sources: https://github.com/DipperPol/quant-formulas-trading and https://github.com/iamsanaur/indian-day-trader
