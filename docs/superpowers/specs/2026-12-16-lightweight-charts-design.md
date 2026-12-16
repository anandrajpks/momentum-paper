# Lightweight Charts and UI/UX pass for the dashboard

## Intent
The dashboard should read like a trading chart that also proves each rule. The charts move to TradingView's open-source Lightweight Charts so they look and behave like TradingView, fed only with our own data.

## Goals
- Stock chart: candlesticks and volume, daily / weekly / monthly. Our overlays stay: 200 EMA (adjusted), 50/150 reference averages (toggle), average-cost line, buy and sell markers, Nifty 200-day gate line, relative-strength panel.
- Portfolio value and compare (paper, Nifty 500, equal-weight), gain/loss histogram, drawdown area: all Lightweight Charts, with a range selector and a crosshair readout.
- UI/UX pass (ui-ux-pro-max): 44 px touch targets, visible focus, reserved chart heights, text summary under each chart, reduced motion, colour never the only signal.
- Chart.js removed once every chart is moved.

## Non-goals
Live data, TradingView drawing tools or indicator menus, scraping TradingView, any change to data files, strategy rules or the paper book. The portfolio treemap stays as it is.

## Constraints
Single static page on GitHub Pages. Library pinned to an exact version from cdnjs. Works at phone width and in light and dark mode. Data comes from docs/dashboard.json, docs/ohlc.json, docs/evidence.json.

## Approaches
1. Lightweight Charts for everything (chosen). One look, one library, Chart.js dropped.
2. Lightweight Charts for stock charts only, Chart.js for the rest. Less work, but two chart looks and two libraries.
3. TradingView embeddable widgets. Cannot show our markers, adjusted EMAs or gate line. Rejected.

## Left to the builder
Exact colours (reuse the slate tokens), marker shapes, range-button set, and how the crosshair readout is laid out.
