# =============================================================================
# OHLC capture for every stock in the universe (daily), plus weekly and monthly calendars built from it.
# Used by momentum_paper_tool.py. It is a RECORD only: it never touches the paper book or the frozen rules.
#   data/ohlc/daily_YYYY-MM.csv   one row per stock per day: date,symbol,open,high,low,close,adj_close,volume
#   data/ohlc/weekly.csv          weeks ending Friday, built from the daily files (rewritten every run)
#   data/ohlc/monthly.csv         calendar months, built from the daily files (rewritten every run)
#   docs/ohlc.json                last ~300 daily bars for the stocks the dashboard can click on
# Prices are as Yahoo reports them (close = raw close, adj_close = adjusted for splits and dividends).
# =============================================================================
import os, json, glob
import numpy as np
import pandas as pd

COLS = ["date", "symbol", "open", "high", "low", "close", "adj_close", "volume"]
INDEX_NAME = "NIFTY500"
INDEX_TICKERS = ["^CRSLDX", "^NSEI"]          # Nifty 500, then Nifty 50 if Yahoo has no data for the first

def _odir(folder):
    d = os.path.join(folder, "ohlc"); os.makedirs(d, exist_ok=True); return d

def read_all(folder, months=None):
    files = sorted(glob.glob(os.path.join(folder, "ohlc", "daily_*.csv")))
    if months:
        files = files[-months:]
    parts = [pd.read_csv(f, dtype={"symbol": str}) for f in files]
    if not parts:
        return pd.DataFrame(columns=COLS)
    return pd.concat(parts, ignore_index=True)

def last_stored_date(folder):
    files = sorted(glob.glob(os.path.join(folder, "ohlc", "daily_*.csv")))
    if not files:
        return None
    return pd.to_datetime(pd.read_csv(files[-1], usecols=["date"])["date"]).max()

def default_download(tickers, start, end=None):
    """Yahoo daily bars for many tickers. Returns a long DataFrame in COLS (symbol without the suffix), or empty."""
    import yfinance as yf
    x = yf.download(list(tickers), start=str(pd.Timestamp(start).date()), end=end, auto_adjust=False, progress=False,
                    threads=True, group_by="ticker")
    out = []
    if x is None or len(x) == 0:
        return pd.DataFrame(columns=COLS)
    for t in tickers:
        try:
            sub = x[t] if isinstance(x.columns, pd.MultiIndex) else x
            sub = sub.dropna(subset=["Close"])
        except Exception:
            continue
        if sub.empty:
            continue
        df = pd.DataFrame({"date": pd.to_datetime(sub.index).tz_localize(None).normalize(), "symbol": t,
                           "open": sub["Open"].values, "high": sub["High"].values, "low": sub["Low"].values,
                           "close": sub["Close"].values, "adj_close": sub["Adj Close"].values if "Adj Close" in sub else sub["Close"].values,
                           "volume": sub["Volume"].values})
        out.append(df)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=COLS)

def _clean(df, last_ok):
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    if last_ok is not None:
        df = df[df["date"] <= pd.Timestamp(last_ok)]          # drop a half-finished same-day candle
    df = df.dropna(subset=["open", "high", "low", "close"])
    df = df[(df["open"] > 0) & (df["high"] > 0) & (df["low"] > 0) & (df["close"] > 0)]
    # a bar must be internally consistent; Yahoo glitches are kept out of the record rather than fixed
    ok = (df["high"] >= df[["open", "close", "low"]].max(axis=1) * 0.999) & (df["low"] <= df[["open", "close", "high"]].min(axis=1) * 1.001)
    df = df[ok]
    return df[COLS]

def write_months(folder, new):
    """Upsert `new` into the monthly daily-files. Later rows win. Returns number of rows now stored for those months."""
    d = _odir(folder)
    new = new.copy(); new["ym"] = new["date"].dt.strftime("%Y-%m")
    n = 0
    for ym, part in new.groupby("ym"):
        path = os.path.join(d, f"daily_{ym}.csv")
        if os.path.exists(path):
            old = pd.read_csv(path, dtype={"symbol": str}); old["date"] = pd.to_datetime(old["date"])
            part = pd.concat([old, part[COLS]], ignore_index=True)
        part = part[COLS].drop_duplicates(["date", "symbol"], keep="last").sort_values(["date", "symbol"])
        tmp = path + ".tmp"
        part.assign(date=part["date"].dt.strftime("%Y-%m-%d")).to_csv(tmp, index=False, float_format="%.4f")
        os.replace(tmp, path); n += len(part)
    return n

def capture(folder, symbols, last_ok, download=None, backfill_days=120, batch=100, now=None, log=print):
    """Fetch and store daily OHLC for `symbols` and the index. Never raises: returns a summary dict."""
    download = download or default_download
    folder = os.path.abspath(folder)
    res = {"ok": False, "rows": 0, "missing": [], "start": None}
    try:
        last = last_stored_date(folder)
        end_ref = pd.Timestamp(last_ok) if last_ok is not None else pd.Timestamp.now().normalize()
        start = (last - pd.Timedelta(days=7)) if last is not None else end_ref - pd.Timedelta(days=backfill_days)
        res["start"] = str(start.date())
        syms = sorted(set(symbols))
        frames = []
        for i in range(0, len(syms), batch):
            chunk = [s + ".NS" for s in syms[i:i + batch]]
            df = None
            for attempt in range(2):
                try:
                    df = download(chunk, start); break
                except Exception as e:
                    log(f"OHLC batch {i // batch + 1} failed ({type(e).__name__}: {e})" + ("; retrying" if attempt == 0 else ""))
            if df is not None and len(df):
                df = df.copy(); df["symbol"] = df["symbol"].str.replace(r"\.NS$", "", regex=True); frames.append(df)
        for t in INDEX_TICKERS:
            try:
                df = download([t], start)
            except Exception:
                df = None
            if df is not None and len(df):
                df = df.copy(); df["symbol"] = INDEX_NAME; frames.append(df); break
        if not frames:
            log("OHLC: nothing downloaded (Yahoo unreachable?). The paper book is not affected."); return res
        new = _clean(pd.concat(frames, ignore_index=True), last_ok)
        res["missing"] = sorted(set(syms) - set(new["symbol"]))
        res["rows"] = len(new)
        if new.empty:
            log("OHLC: no usable rows."); return res
        write_months(folder, new)
        build_calendars(folder)
        res.update(ok=True, last=str(new["date"].max().date()), n_symbols=int(new["symbol"].nunique()))
        log(f"OHLC: {len(new)} bars stored for {res['n_symbols']} symbols up to {res['last']}"
            + (f"; no data for {len(res['missing'])} (e.g. {', '.join(res['missing'][:5])})" if res["missing"] else ""))
    except Exception as e:
        log(f"OHLC capture skipped: {type(e).__name__}: {e}")
    return res

def _agg(df, key):
    g = df.sort_values("date").groupby(["symbol", key], sort=True)
    out = g.agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"),
                adj_close=("adj_close", "last"), volume=("volume", "sum"), first_day=("date", "min"), last_day=("date", "max"),
                days=("date", "count")).reset_index()
    return out

def build_calendars(folder):
    """Weekly (week ending Friday) and monthly bars from the stored daily bars."""
    df = read_all(folder)
    if df.empty:
        return
    df["date"] = pd.to_datetime(df["date"])
    df["week"] = df["date"].dt.to_period("W-FRI").astype(str)
    df["month"] = df["date"].dt.to_period("M").astype(str)
    last = df["date"].max()
    w = _agg(df, "week"); w["week_end"] = w["week"].str.split("/").str[1]
    w["complete"] = pd.to_datetime(w["week_end"]) <= last.normalize()
    w = w.drop(columns=["week"]).rename(columns={"week_end": "week_ending"})
    w = w[["week_ending", "symbol", "open", "high", "low", "close", "adj_close", "volume", "first_day", "last_day", "days", "complete"]]
    m = _agg(df, "month")
    m["complete"] = (pd.PeriodIndex(m["month"], freq="M").end_time.normalize() < last)
    m = m[["month", "symbol", "open", "high", "low", "close", "adj_close", "volume", "first_day", "last_day", "days", "complete"]]
    d = _odir(folder)
    for name, t in (("weekly.csv", w), ("monthly.csv", m)):
        t = t.copy()
        for c in ("first_day", "last_day"):
            t[c] = t[c].dt.strftime("%Y-%m-%d")
        t.sort_values([t.columns[0], "symbol"]).to_csv(os.path.join(d, name), index=False, float_format="%.4f")

def focus_symbols(folder):
    """Stocks the dashboard lets you click on: holdings, anything ever traded, the latest picks, and the index."""
    s = {INDEX_NAME}
    try:
        st = json.load(open(os.path.join(folder, "state.json")))
        for k in ("positions", "holdings"):
            v = st.get(k)
            if isinstance(v, dict):
                s |= set(v.keys())
    except Exception:
        pass
    try:
        led = pd.read_csv(os.path.join(folder, "ledger.csv"), usecols=["symbol"])
        s |= set(led["symbol"].dropna().astype(str))
    except Exception:
        pass
    try:
        pk = pd.read_csv(os.path.join(folder, "signal_picks.csv"))
        last = pk[pk["signal_date"] == pk["signal_date"].max()]
        s |= set(last["symbol"].astype(str))
    except Exception:
        pass
    try:
        dash = json.load(open(os.path.join(folder, "dashboard.json")))
        s |= {h["symbol"] for h in dash.get("holdings", [])}
        s |= {o["symbol"] for o in dash.get("pending", [])}
    except Exception:
        pass
    return s

def export_json(folder, docs_dir, extra=(), bars=300, log=print):
    """Write docs/ohlc.json (compact: [date,o,h,l,c,v]) for the clickable stocks. Never raises."""
    try:
        if not os.path.isdir(docs_dir):
            return False
        df = read_all(folder, months=18)
        if df.empty:
            return False
        want = focus_symbols(folder) | set(extra)
        df = df[df["symbol"].isin(want)]
        df["date"] = pd.to_datetime(df["date"])
        out = {}
        for s, g in df.sort_values("date").groupby("symbol"):
            g = g.tail(bars)
            out[s] = [[d.strftime("%Y-%m-%d"), round(o, 2), round(h, 2), round(l, 2), round(c, 2), int(v) if np.isfinite(v) else 0]
                      for d, o, h, l, c, v in zip(g["date"], g["open"], g["high"], g["low"], g["close"], g["volume"])]
        payload = {"asof": str(df["date"].max().date()), "updated_at": pd.Timestamp.now(tz="Asia/Kolkata").strftime("%Y-%m-%d %H:%M IST"),
                   "index": INDEX_NAME, "symbols": out}
        path = os.path.join(docs_dir, "ohlc.json"); tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(payload, fh, allow_nan=False, separators=(",", ":"))
        os.replace(tmp, path)
        log(f"OHLC dashboard data written: {path} ({len(out)} symbols)")
        return True
    except Exception as e:
        log(f"OHLC export skipped: {type(e).__name__}: {e}")
        return False
