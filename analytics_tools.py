# =============================================================================
# Analytics for the dashboard, built from the stored daily OHLC, the ledger and dashboard.json. Record only.
#   MFE / MAE per position:  best price (max High) and worst price (min Low) after the buy, as price, % and date
#   Stock heat:              size of each position x how much that stock moves in a day (14-day ATR %)
#   Portfolio heat:          the sum of those, the portfolio's own daily volatility and 1-day 95% loss, concentration
#   Correlation map:         how alike the holdings move (last 60 days)
# Output: docs/analytics.json
# =============================================================================
import os, json
import numpy as np
import pandas as pd
import ohlc_tools

def _f(x, d=4):
    try:
        x = float(x)
        return round(x, d) if np.isfinite(x) else None
    except Exception:
        return None

def trips_from_ledger(folder):
    p = os.path.join(folder, "ledger.csv")
    if not os.path.exists(p):
        return []
    led = pd.read_csv(p)
    led = led[led["type"] == "FILL"].copy()
    if led.empty:
        return []
    led["date"] = pd.to_datetime(led["date"])
    led = led.sort_values("date", kind="stable")
    trips, cur = [], {}
    for _, r in led.iterrows():
        s, q, px = r["symbol"], float(r["qty"]), float(r["fill_price"])
        t = cur.get(s)
        if r["side"] == "BUY":
            if t is None:
                t = cur[s] = dict(symbol=s, entry_date=r["date"], qty=0.0, cost=0.0)
            t["qty"] += q; t["cost"] += q * px
        elif t is not None:
            t.setdefault("sold", 0.0); t.setdefault("proceeds", 0.0)
            t["sold"] += q; t["proceeds"] += q * px
            if t["sold"] >= t["qty"] - 1e-9:
                trips.append(dict(symbol=s, entry_date=t["entry_date"], entry_price=t["cost"] / t["qty"], exit_date=r["date"],
                                  exit_price=t["proceeds"] / t["sold"], status="closed"))
                del cur[s]
    for s, t in cur.items():
        trips.append(dict(symbol=s, entry_date=t["entry_date"], entry_price=t["cost"] / t["qty"], exit_date=None, exit_price=None, status="open"))
    return trips

def excursions(folder, bars):
    out = []
    for t in trips_from_ledger(folder):
        b = bars.get(t["symbol"])
        row = dict(symbol=t["symbol"], status=t["status"], entry_date=str(t["entry_date"].date()), entry_price=_f(t["entry_price"], 2),
                   exit_date=str(t["exit_date"].date()) if t["exit_date"] is not None else None, exit_price=_f(t["exit_price"], 2) if t["exit_price"] else None)
        if b is None or b.empty:
            row.update(note="no OHLC stored for this stock"); out.append(row); continue
        end = t["exit_date"] if t["exit_date"] is not None else b["date"].max()
        w = b[(b["date"] > t["entry_date"]) & (b["date"] <= end)]            # bought at the close, so the buy day itself is excluded
        last_px = t["exit_price"] if t["exit_price"] else float(b["close"].iloc[-1])
        e = t["entry_price"]
        row.update(now_price=_f(last_px, 2), now_pct=_f((last_px / e - 1) * 100, 2), days=int((end - t["entry_date"]).days))
        if w.empty:
            row.update(note="bought on the latest day; excursions start tomorrow")
        else:
            hi, lo = w.loc[w["high"].idxmax()], w.loc[w["low"].idxmin()]
            mfe, mae = (hi["high"] / e - 1) * 100, (lo["low"] / e - 1) * 100
            row.update(mfe_price=_f(hi["high"], 2), mfe_pct=_f(max(mfe, 0), 2), mfe_date=str(hi["date"].date()),
                       mae_price=_f(lo["low"], 2), mae_pct=_f(min(mae, 0), 2), mae_date=str(lo["date"].date()),
                       giveback_pct=_f((hi["high"] - last_px) / hi["high"] * 100, 2),
                       capture=_f(min(1.0, max(0.0, (last_px / e - 1) / (hi["high"] / e - 1))) if hi["high"] > e * 1.01 else None, 2))
            if b["date"].min() > t["entry_date"] + pd.Timedelta(days=5):
                row["note"] = "OHLC history starts after the buy; excursions are partial"
        out.append(row)
    out.sort(key=lambda r: (r["status"] != "open", r["entry_date"]), reverse=False)
    return out

def heat(folder, bars, dash):
    hs = dash.get("holdings", [])
    if not hs:
        return dict(stocks=[], portfolio=None), dict(symbols=[], matrix=[]), []
    total = float(dash["series"][-1]["value"]) if dash.get("series") else sum(h["value"] for h in hs)
    closes, rets, atr = {}, {}, {}
    for h in hs:
        b = bars.get(h["symbol"])
        if b is None or len(b) < 16:
            continue
        b = b.sort_values("date").tail(80).reset_index(drop=True)
        pc = b["close"].shift(1)
        tr = pd.concat([b["high"] - b["low"], (b["high"] - pc).abs(), (b["low"] - pc).abs()], axis=1).max(axis=1)
        atr[h["symbol"]] = float(tr.tail(14).mean() / b["close"].iloc[-1] * 100)
        r = pd.Series(np.log(b["close"].values[1:] / b["close"].values[:-1]), index=b["date"].values[1:])
        rets[h["symbol"]] = r
    stocks = []
    for h in hs:
        s = h["symbol"]; w = h["value"] / total * 100
        a = atr.get(s)
        v20 = float(rets[s].tail(20).std() * 100) if s in rets and len(rets[s]) >= 10 else None
        stocks.append(dict(symbol=s, sector=h.get("sector"), weight=_f(w, 2), atr_pct=_f(a, 2), vol20_pct=_f(v20, 2),
                           heat=_f(w * a / 100, 3) if a is not None else None, total_pct=h.get("total_pct")))
    tot = sum(x["heat"] for x in stocks if x["heat"] is not None)
    for x in stocks:
        x["share"] = _f(x["heat"] / tot * 100, 1) if (x["heat"] is not None and tot) else None
    port = dict(heat_pct=_f(tot, 3), heat_rs=_f(tot / 100 * total, 0), equity=_f(total, 0), cash_pct=_f(dash["meta"]["cash"] / total * 100, 1),
                top3_weight=_f(sum(sorted([x["weight"] for x in stocks], reverse=True)[:3]), 1), n=len(stocks))
    R = pd.DataFrame(rets).tail(60)
    corr = dict(symbols=[], matrix=[])
    if R.shape[1] >= 2 and R.dropna().shape[0] >= 15:
        R = R.dropna()
        syms = list(R.columns)
        w = np.array([next(x["weight"] for x in stocks if x["symbol"] == s) / 100 for s in syms])
        cov = np.cov(R.values.T)
        sd = float(np.sqrt(w @ cov @ w))
        C = np.corrcoef(R.values.T)
        port.update(daily_vol_pct=_f(sd * 100, 2), var95_pct=_f(1.645 * sd * 100, 2), var95_rs=_f(1.645 * sd * total, 0),
                    avg_corr=_f((C.sum() - len(syms)) / (len(syms) * (len(syms) - 1)), 2), corr_days=int(R.shape[0]),
                    diversification=_f(float((w * np.sqrt(np.diag(cov))).sum() / sd), 2) if sd > 0 else None)
        corr = dict(symbols=syms, matrix=[[_f(v, 2) for v in row] for row in C])
    sec = {}
    for x in stocks:
        k = sec.setdefault(x["sector"] or "NA", dict(sector=x["sector"], weight=0.0, n=0, heat=0.0))
        k["weight"] += x["weight"]; k["n"] += 1; k["heat"] += x["heat"] or 0
    sectors = sorted([dict(sector=k["sector"], weight=_f(k["weight"], 1), n=k["n"], heat=_f(k["heat"], 3)) for k in sec.values()], key=lambda r: -r["weight"])
    port["max_sector_weight"] = sectors[0]["weight"] if sectors else None
    return dict(stocks=sorted(stocks, key=lambda r: -(r["heat"] or 0)), portfolio=port), corr, sectors

def build(folder, docs_dir, log=print):
    """Write docs/analytics.json. Never raises."""
    try:
        if not os.path.isdir(docs_dir):
            return False
        df = ohlc_tools.read_all(folder)
        if df.empty:
            return False
        df["date"] = pd.to_datetime(df["date"])
        bars = {s: g.sort_values("date").reset_index(drop=True) for s, g in df.groupby("symbol")}
        dash = json.load(open(os.path.join(folder, "dashboard.json")))
        h, corr, sectors = heat(folder, bars, dash)
        trend = []
        try:
            L = pd.read_csv(os.path.join(folder, "ohlc", "ema_latest.csv")).set_index("symbol")
            for hh in dash.get("holdings", []):
                if hh["symbol"] in L.index:
                    r = L.loc[hh["symbol"]]
                    trend.append({k: _f(r[k], 2) for k in ("close", "ema200d", "vs_ema200d_pct", "ema50w", "vs_ema50w_pct", "ema10m", "vs_ema10m_pct")} | {"symbol": hh["symbol"]})
            if "NIFTY500" in L.index:
                r = L.loc["NIFTY500"]; trend.append({k: _f(r[k], 2) for k in ("close", "ema200d", "vs_ema200d_pct", "ema50w", "vs_ema50w_pct", "ema10m", "vs_ema10m_pct")} | {"symbol": "NIFTY500"})
        except Exception:
            pass
        payload = dict(trend=trend, asof=str(df["date"].max().date()), updated_at=pd.Timestamp.now(tz="Asia/Kolkata").strftime("%Y-%m-%d %H:%M IST"),
                       excursions=excursions(folder, bars), heat=h, corr=corr, sectors=sectors)
        path = os.path.join(docs_dir, "analytics.json"); tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(payload, fh, allow_nan=False, separators=(",", ":"))
        os.replace(tmp, path)
        log(f"Analytics written: {path} ({len(payload['excursions'])} positions, {len(h['stocks'])} holdings)")
        return True
    except Exception as e:
        import traceback; traceback.print_exc()
        log(f"Analytics skipped: {type(e).__name__}: {e}")
        return False
