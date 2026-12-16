# Lightweight Charts and UI/UX Pass Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Draw every dashboard chart with TradingView's Lightweight Charts, fed only by our own data, and apply the ui-ux-pro-max fixes.

**Architecture:** Chart builders live in a new `docs/charts.js` (global `DashCharts`); `docs/index.html` calls them where it called Chart.js and drops Chart.js. A registry `window.__charts` (id -> chart) lets a headless smoke test check what was drawn. Data files are not touched.

**Tech Stack:** lightweight-charts 4.2.0 (exact pin, cdnjs; npm copy for tests), plain JS, Playwright for the smoke test.

**Spec:** `docs/superpowers/specs/2026-12-16-lightweight-charts-design.md`

## Global Constraints
- Library pinned to an exact version on `cdnjs.cloudflare.com`; no other new host.
- Colours come from the existing CSS tokens (`--accent --gain --loss --warn --muted --line --card --text`), re-read on every draw so light/dark both work.
- Touch targets at least 44x44 px; visible keyboard focus; colour never the only signal (text readout or marker shape too).
- Charts reserve their height before drawing (no layout jump); honour `prefers-reduced-motion`.
- Data files (`docs/*.json`, `data/`), strategy rules and the paper book are not changed.
- Light and dark mode and phone width (390 px) must render with no console errors and no "undefined"/"NaN" text.

## Review Focus
- Series with 0, 1 or 2 points (new book, 12-08 start): draws without error and shows a plain-words note.
- Stock with no stored OHLC: modal says so, no chart error.
- Dates must be strictly ascending and unique for the library: weekly/monthly bar dates and duplicate rows are de-duplicated and sorted before `setData`.
- Null EMA/SMA entries: skipped, never passed as numbers.
- Buy/sell marker whose date is not a bar date: snapped to the next bar, dropped if after the last bar.
- Theme change and resize: charts re-colour and resize; old charts are removed so none leak.

---

### Task 1: Library, theme helper and registry
**Files:** Create `docs/charts.js`, `tests/dashboard_smoke.js`; Modify `docs/index.html` (script tags only).
**Interfaces:** Produces `DashCharts.theme(): {text, muted, line, card, accent, gain, loss, warn}`; `DashCharts.make(id, el, opts): IChartApi` (removes any chart already registered under `id`, registers in `window.__charts`, resizes with its container); `DashCharts.clear(id)`; `DashCharts.series(data): [{time, value}]` returning ascending, unique, non-null points.
- [ ] Write `tests/dashboard_smoke.js`: serves `docs/` on a free port, opens each of the 8 tabs at 1280 px light, 1280 px dark and 390 px; fails on any console error, any `undefined|NaN` in the visible pane, or horizontal scroll. Add test `series() sorts, de-duplicates and drops nulls` as an in-page `evaluate` assertion.
- [ ] Run it: expect the series test FAIL (`DashCharts` undefined).
- [ ] Implement `docs/charts.js` as above; add `<script src="https://cdnjs.cloudflare.com/ajax/libs/lightweight-charts/4.2.0/lightweight-charts.standalone.production.js">` and `<script src="charts.js">` before the page script. Tests load the library from `node_modules/lightweight-charts@4.2.0` through a route on the cdnjs URL.
- [ ] Run: expect PASS. Commit.

### Task 2: Portfolio value, compare, gain/loss and drawdown
**Files:** Modify `docs/index.html` (`drawValue`, `drawCompare`, `drawPlain`, `drawPnl`, `drawDD`, and the `#cValue #cPnl #cDD` canvases become `div`s with fixed heights).
**Interfaces:** Consumes Task 1's `make`, `series`, `theme`. Produces nothing new.
- [ ] Add smoke assertions: after the Overview tab loads, `__charts.cValue`, `cPnl`, `cDD` exist; with the compare box ticked `cValue` has 3 line series (paper, Nifty 500, equal-weight) and the note text still shows the three percentages; range buttons Day/Week/Month change the point count.
- [ ] Run: FAIL. Implement: value = area series for paper plus line series for model/Nifty/equal-weight; gain/loss = histogram series coloured by sign; drawdown = area series with one dashed price line per level in `DATA.levels.config`. Keep the range selector and the "Compare with Nifty 500" checkbox behaviour. Add a crosshair readout line under each chart (date and values in words).
- [ ] Run: PASS. Commit.

### Task 3: Stock chart (modal)
**Files:** Modify `docs/index.html` (`drawOhlc`, `paintOhlc`, `paintRS`, `readout`, `#oc` and `#orsc` canvases).
**Interfaces:** Consumes Task 1. Produces `paintOhlc()` building one chart with a candlestick series, a volume histogram on its own price scale, line series for the stored average, the Nifty 200-day gate line (index only), the optional 50/150/200 reference averages, a dashed average-cost price line, buy/sell markers, and a second pane chart `orsc` for relative strength linked by `timeScale().subscribeVisibleLogicalRangeChange`.
- [ ] Add smoke assertions: open the chart for a held stock: `__charts.oc` has a candlestick and a volume series; the reference-averages box adds three line series; the markers count equals buys plus sells for that symbol; RS panel exists only for stocks in Daily view; a symbol without OHLC shows the "No OHLC stored yet" text and no chart; period buttons D/W/M reload data and keep working with the keyboard.
- [ ] Run: FAIL. Implement per the interface; keep the text readout (`readout(i)`) driven by `subscribeCrosshairMove`; keep the bars table under the chart unchanged.
- [ ] Run: PASS. Commit.

### Task 4: Mini charts
**Files:** Modify `docs/index.html` (`drawMinis`, `.mini canvas` markup).
- [ ] Add smoke assertion: Charts tab shows one `mc-<symbol>` chart per holding plus the index, each with a price line, a 200-day line and, for held stocks, a buy marker.
- [ ] Run: FAIL. Implement with `DashCharts.make` (no axes labels clutter on phone; crosshair off). Click still opens the modal.
- [ ] Run: PASS. Commit.

### Task 5: UI/UX pass and Chart.js removal
**Files:** Modify `docs/index.html`, `PROJECT_MAP.md`.
- [ ] Run the ui-ux-pro-max searches for: chart accessibility, touch targets, focus visibility, reduced motion (domains `ux`, `chart`; stack `html-tailwind` for the CSS part). Apply only findings that fit a static page; list each applied rule in the PR body.
- [ ] Add smoke assertions: every button and tab is at least 44x44 px at 390 px; each chart container has `role="img"` and an `aria-label`/text summary; `prefers-reduced-motion` emulation leaves no running CSS animation.
- [ ] Run: FAIL. Implement; remove the Chart.js script tag and `mkChart`/`axisOpts`; update `PROJECT_MAP.md` (charts now Lightweight Charts, `docs/charts.js`).
- [ ] Run the full smoke test: PASS; `grep -c "Chart(" docs/index.html` returns 0. Commit.

### Task 6: Review, verify, PR
- [ ] Use superpowers:requesting-code-review on the branch; fix findings.
- [ ] Use superpowers:verification-before-completion: run the smoke test, `node --check` on the page script, screenshots of Overview, Holdings, Charts, stock modal in light, dark and phone, and look at them.
- [ ] Push the branch and open one PR (data files unchanged, frozen file unchanged).
