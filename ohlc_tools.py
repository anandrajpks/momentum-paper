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
OUTCOLS = COLS + ["ema200"]                    # ema200 = 200-day exponential average of the close, stored with each daily bar
EMA_D, EMA_W, EMA_M = 200, 50, 10              # daily chart: 200-day, weekly chart: 50-week, monthly chart: 10-month (all exponential)
HISTORY_DAYS = 1000                            # long enough that the exponential averages have settled before the bars you look at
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

def phantom_dates(df, share=0.9, min_rows=100):
    """Days on which (almost) every stock has zero volume: a market holiday or a Yahoo glitch day where the stocks are a frozen copy
    of the day before. Their bars carry no information and would flatten averages and traded-value medians."""
    st = df[df["symbol"] != INDEX_NAME]
    if st.empty:
        return []
    g = st.groupby("date").agg(n=("symbol", "count"), z=("volume", lambda v: (v.fillna(0) == 0).mean()))
    return list(g[(g["n"] >= min_rows) & (g["z"] >= share)].index)

def purge_phantom(folder, log=print):
    """One-off and then on every run: remove the stock rows of phantom days from the stored months."""
    allb = read_all(folder)
    if allb.empty:
        return 0
    allb["date"] = pd.to_datetime(allb["date"])
    bad = phantom_dates(allb)
    if not bad:
        return 0
    drop = allb["date"].isin(bad) & (allb["symbol"] != INDEX_NAME)
    n = int(drop.sum())
    keep = allb[~drop]
    for ym in sorted({d.strftime("%Y-%m") for d in bad}):
        part = keep[keep["date"].dt.strftime("%Y-%m") == ym].sort_values(["date", "symbol"])
        path = os.path.join(_odir(folder), f"daily_{ym}.csv"); tmp = path + ".tmp"
        part.assign(date=part["date"].dt.strftime("%Y-%m-%d")).to_csv(tmp, index=False, float_format="%.4f")
        os.replace(tmp, path)
    log(f"OHLC: removed {n} stock bars on {len(bad)} phantom day(s) with no real trading: {', '.join(str(d.date()) for d in bad)}")
    return n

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
    bad = phantom_dates(df)
    if bad:
        df = df[~(df["date"].isin(bad) & (df["symbol"] != INDEX_NAME))]
    return df[COLS]

def write_months(folder, new):
    """Upsert `new` into the monthly daily-files. Later rows win. Returns the list of months touched."""
    d = _odir(folder)
    new = new.copy(); new["ym"] = new["date"].dt.strftime("%Y-%m")
    touched = []
    for ym, part in new.groupby("ym"):
        path = os.path.join(d, f"daily_{ym}.csv")
        part = part[COLS]
        if os.path.exists(path):
            old = pd.read_csv(path, dtype={"symbol": str}); old["date"] = pd.to_datetime(old["date"])
            part = pd.concat([old, part], ignore_index=True)
        part = part.drop_duplicates(["date", "symbol"], keep="last").sort_values(["date", "symbol"])
        part = part.reindex(columns=OUTCOLS)                 # ema200 is (re)filled by fill_ema right after
        tmp = path + ".tmp"
        part.assign(date=part["date"].dt.strftime("%Y-%m-%d")).to_csv(tmp, index=False, float_format="%.4f")
        os.replace(tmp, path); touched.append(ym)
    return touched

EMA_BASIS = "adjusted-v1"      # the averages are computed on dividend/split-adjusted closes, as the plan does, then shown on the raw price scale

def _plan_clean(base, sym):
    """price series rebuilt from daily returns with moves above 50% set to zero, scaled to end on the same last price per stock"""
    r = base.groupby(sym).pct_change(fill_method=None)
    big = r.abs() > 0.5
    if not big.any():
        return base
    r = r.mask(big, 0.0).fillna(0.0)
    idx = (1 + r).groupby(sym).cumprod()
    last_b = base.groupby(sym).transform("last"); last_i = idx.groupby(sym).transform("last")
    return idx * last_b / last_i

def _ema_adj(df, span, key="symbol"):
    """EMA of the adjusted close per stock, multiplied by close/adjusted close of the same bar so it sits on the raw-price scale
    (the % a stock is above its average is then exactly the plan's)."""
    base = df["adj_close"].where(df["adj_close"] > 0).fillna(df["close"])
    if span >= 100:        # daily series only: the plan's clean-up of one-day moves above +/-50% (demergers, bad ticks) so the line matches its own
        base = _plan_clean(base, df[key])
    e = base.groupby(df[key]).transform(lambda x: x.ewm(span=span, adjust=False, min_periods=span).mean())
    return e * df["close"] / base

def _basis_path(folder):
    return os.path.join(_odir(folder), "ema_basis.txt")

def fill_ema(folder, months):
    """Compute the 200-day exponential average (same formula as the plan: span 200, adjust=False) over the full stored history
    and save it with the bars of the given months."""
    allb = read_all(folder)
    if allb.empty:
        return
    allb["date"] = pd.to_datetime(allb["date"])
    allb = allb.sort_values(["symbol", "date"])
    allb["ema200"] = _ema_adj(allb, EMA_D)
    allb["ym"] = allb["date"].dt.strftime("%Y-%m")
    try:       # one time: the averages used to be computed on raw closes, so rewrite every month once
        if not os.path.exists(_basis_path(folder)) or open(_basis_path(folder)).read().strip() != EMA_BASIS:
            months = sorted(set(allb["ym"]))
            open(_basis_path(folder), "w").write(EMA_BASIS)
    except Exception:
        pass
    for ym in months:
        part = allb[allb["ym"] == ym].sort_values(["date", "symbol"])[OUTCOLS]
        path = os.path.join(_odir(folder), f"daily_{ym}.csv"); tmp = path + ".tmp"
        part.assign(date=part["date"].dt.strftime("%Y-%m-%d")).to_csv(tmp, index=False, float_format="%.4f")
        os.replace(tmp, path)

def revised_symbols(folder, new, skip_last=3, tol=0.001):
    """Stocks whose OLD prices changed since we stored them (a split, bonus or dividend adjustment re-bases Yahoo's history).
    Compares the adjusted close on the overlapping days, leaving out the newest days (they may still be provisional)."""
    try:
        files = sorted(glob.glob(os.path.join(folder, "ohlc", "daily_*.csv")))[-2:]
        if not files or new.empty:
            return []
        old = pd.concat([pd.read_csv(f, dtype={"symbol": str}) for f in files], ignore_index=True)
        old["date"] = pd.to_datetime(old["date"])
        cut = sorted(old["date"].unique())[-skip_last] if old["date"].nunique() > skip_last else old["date"].max()
        old = old[old["date"] < cut]
        m = old.merge(new[["date", "symbol", "adj_close"]], on=["date", "symbol"], suffixes=("_old", "_new"))
        m = m[(m["adj_close_old"] > 0) & (m["adj_close_new"] > 0)]
        if m.empty:
            return []
        r = (m["adj_close_new"] / m["adj_close_old"] - 1).abs().groupby(m["symbol"]).median()
        return sorted(r[r > tol].index)
    except Exception:
        return []

def capture(folder, symbols, last_ok, download=None, backfill_days=HISTORY_DAYS, batch=100, now=None, log=print):
    """Fetch and store daily OHLC for `symbols` and the index. Never raises: returns a summary dict."""
    download = download or default_download
    folder = os.path.abspath(folder)
    res = {"ok": False, "rows": 0, "missing": [], "start": None}
    try:
        try:
            purge_phantom(folder, log)
        except Exception as e:
            log(f"phantom-day purge skipped: {type(e).__name__}: {e}")
        last = last_stored_date(folder)
        end_ref = pd.Timestamp(last_ok) if last_ok is not None else pd.Timestamp.now().normalize()
        start = (last - pd.Timedelta(days=7)) if last is not None else end_ref - pd.Timedelta(days=backfill_days)
        files = sorted(glob.glob(os.path.join(folder, "ohlc", "daily_*.csv")))
        if last is not None and files:
            first = pd.to_datetime(pd.read_csv(files[0], usecols=["date"])["date"]).min()
            if first > end_ref - pd.Timedelta(days=backfill_days - 40):       # history too short for the long averages: fetch it once
                start = end_ref - pd.Timedelta(days=backfill_days)
                log(f"OHLC: stored history starts {first.date()}, fetching back to {start.date()} (one time)")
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
        got = set(pd.concat(frames, ignore_index=True)["symbol"].str.replace(r"\.NS$", "", regex=True)) if frames else set()
        lost = [x for x in syms if x not in got]
        if frames and lost:                    # Yahoo sometimes returns an empty column for a stock that exists: ask again, in smaller groups
            import time as _t
            _t.sleep(3)
            for i in range(0, len(lost), 25):
                try:
                    df = download([x + ".NS" for x in lost[i:i + 25]], start)
                except Exception:
                    df = None
                if df is not None and len(df):
                    df = df.copy(); df["symbol"] = df["symbol"].str.replace(r"\.NS$", "", regex=True); frames.append(df)
            got2 = set(pd.concat(frames, ignore_index=True)["symbol"])
            still = [x for x in syms if x not in got2]
            log(f"OHLC: {len(lost)} stocks had no data at first; {len(lost) - len(still)} came back on the retry" + (f"; still missing: {', '.join(still[:12])}" if still else ""))
            if len(still) > max(5, 0.05 * len(syms)):
                log(f"OHLC WARNING: {len(still)} of {len(syms)} stocks have no data today. Yahoo is probably returning partial data; check the run log.")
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
        redo = [x for x in revised_symbols(folder, new) if x != INDEX_NAME and x in set(syms)]
        if redo and len(redo) <= 60:
            log(f"OHLC: old prices changed for {len(redo)} stock(s) (split, bonus or dividend): downloading their history again: {', '.join(redo[:10])}")
            full_start = end_ref - pd.Timedelta(days=backfill_days)
            try:                                # start no later than the oldest stored day, so no old row is left on the old basis
                fs_ = sorted(glob.glob(os.path.join(folder, "ohlc", "daily_*.csv")))
                if fs_:
                    full_start = min(full_start, pd.to_datetime(pd.read_csv(fs_[0], usecols=["date"])["date"]).min())
            except Exception:
                pass
            fr = []
            for i in range(0, len(redo), 25):
                try:
                    d2 = download([x + ".NS" for x in redo[i:i + 25]], full_start)
                except Exception:
                    d2 = None
                if d2 is not None and len(d2):
                    d2 = d2.copy(); d2["symbol"] = d2["symbol"].str.replace(r"\.NS$", "", regex=True); fr.append(d2)
            if fr:
                full = _clean(pd.concat(fr, ignore_index=True), last_ok)
                new = pd.concat([new[~new["symbol"].isin(set(full["symbol"]))], full], ignore_index=True)
        elif redo:
            log(f"OHLC WARNING: old prices changed for {len(redo)} stocks at once. Not downloading them all again; check the run log.")
        try:                                   # NSE's own end-of-day files for the newest days; Yahoo stays the backup
            import nse_data
            recent = [d for d in pd.date_range(end_ref - pd.Timedelta(days=7), end_ref, freq="D") if d.weekday() < 5]
            new, _ = nse_data.override_recent(new, syms, INDEX_NAME, recent, log=log, wide_day=new['date'].max())
            new = _clean(new, last_ok)
        except Exception as e:
            log(f"NSE step skipped: {type(e).__name__}: {e}")
        res["missing"] = sorted(set(syms) - set(new["symbol"]))
        res["rows"] = len(new)
        if new.empty:
            log("OHLC: no usable rows."); return res
        fill_ema(folder, write_months(folder, new))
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

def calendar_frames(folder):
    """Weekly (week ending Friday) and monthly bars built from the stored daily bars, each with its exponential average
    (50-week, 10-month), plus a one-row-per-stock snapshot. Includes the still-running week and month (complete=False)."""
    df = read_all(folder)
    if df.empty:
        return None, None, None
    df["date"] = pd.to_datetime(df["date"])
    df["week"] = df["date"].dt.to_period("W-FRI").astype(str)
    df["month"] = df["date"].dt.to_period("M").astype(str)
    last = df["date"].max()
    w = _agg(df, "week"); w["week_end"] = w["week"].str.split("/").str[1]
    w["complete"] = pd.to_datetime(w["week_end"]) <= last.normalize()
    w = w.drop(columns=["week"]).rename(columns={"week_end": "week_ending"}).sort_values(["symbol", "week_ending"])
    w["ema50"] = _ema_adj(w, EMA_W)
    w = w[["week_ending", "symbol", "open", "high", "low", "close", "adj_close", "volume", "ema50", "first_day", "last_day", "days", "complete"]]
    m = _agg(df, "month").sort_values(["symbol", "month"])
    m["complete"] = (pd.PeriodIndex(m["month"], freq="M").end_time.normalize() < last)
    m["ema10"] = _ema_adj(m, EMA_M)
    m = m[["month", "symbol", "open", "high", "low", "close", "adj_close", "volume", "ema10", "first_day", "last_day", "days", "complete"]]
    dd = df.sort_values(["symbol", "date"])
    dd["ema200"] = _ema_adj(dd, EMA_D)
    L = dd.groupby("symbol").tail(1).set_index("symbol")[["date", "close", "ema200"]]
    L["ema50w"] = w.groupby("symbol")["ema50"].last()
    L["ema10m"] = m.groupby("symbol")["ema10"].last()
    for col, nm in (("ema200", "vs_ema200d_pct"), ("ema50w", "vs_ema50w_pct"), ("ema10m", "vs_ema10m_pct")):
        L[nm] = (L["close"] / L[col] - 1) * 100
    L = L.rename(columns={"ema200": "ema200d"}).reset_index()
    L["date"] = L["date"].dt.strftime("%Y-%m-%d")
    return w, m, L

def _write_if_changed(path, t):
    csv = t.to_csv(index=False, float_format="%.4f")
    if os.path.exists(path):
        with open(path) as fh:
            if fh.read() == csv:
                return False
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        fh.write(csv)
    os.replace(tmp, path)
    return True

def build_calendars(folder):
    """Store the finished weeks (one file per quarter: weekly_2026Q4.csv) and finished months (one file per year:
    monthly_2026.csv) with their exponential averages, plus ema_latest.csv. A file is only rewritten when a new week or
    month has finished, so the repository does not grow every day."""
    w, m, L = calendar_frames(folder)
    if w is None:
        return
    d = _odir(folder)
    for name in ("weekly.csv", "monthly.csv", "sma_latest.csv"):          # older layouts
        try:
            os.remove(os.path.join(d, name))
        except OSError:
            pass
    def dates(t):
        t = t.copy()
        for c in ("first_day", "last_day"):
            t[c] = t[c].dt.strftime("%Y-%m-%d")
        return t
    wc = dates(w[w["complete"]]); wc["q"] = pd.PeriodIndex(pd.to_datetime(wc["week_ending"]), freq="Q").astype(str)
    for q, t in wc.groupby("q"):
        _write_if_changed(os.path.join(d, f"weekly_{q}.csv"), t.drop(columns="q").sort_values(["week_ending", "symbol"]))
    mc = dates(m[m["complete"]]); mc["y"] = mc["month"].str[:4]
    for y, t in mc.groupby("y"):
        _write_if_changed(os.path.join(d, f"monthly_{y}.csv"), t.drop(columns="y").sort_values(["month", "symbol"]))
    _write_if_changed(os.path.join(d, "ema_latest.csv"), L)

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

def _num(v, nd=2):
    try:
        v = float(v)
        return round(v, nd) if np.isfinite(v) else None
    except Exception:
        return None

def export_json(folder, docs_dir, extra=(), bars=260, weeks=104, months=36, log=print):
    """Write docs/ohlc.json for the clickable stocks: daily bars with the 200-day EMA, weekly bars with the
    50-week EMA, monthly bars with the 10-month EMA. Rows: [date,o,h,l,c,volume,average]. Never raises."""
    try:
        if not os.path.isdir(docs_dir):
            return False
        df = read_all(folder, months=18)
        if df.empty:
            return False
        want = focus_symbols(folder) | set(extra)
        df = df[df["symbol"].isin(want)].copy()
        df["date"] = pd.to_datetime(df["date"])
        if "ema200" not in df:
            df["ema200"] = np.nan
        wk = mo = None
        try:
            wk, mo, _ = calendar_frames(folder)
            wk = wk[wk["symbol"].isin(want)].copy(); mo = mo[mo["symbol"].isin(want)].copy()
            wk["last_day"] = wk["last_day"].dt.strftime("%Y-%m-%d"); mo["last_day"] = mo["last_day"].dt.strftime("%Y-%m-%d")
        except Exception:
            pass
        out = {}
        for s, g in df.sort_values("date").groupby("symbol"):
            g = g.tail(bars)
            e = {"d": [[d.strftime("%Y-%m-%d"), _num(o), _num(h), _num(l), _num(c), int(v) if np.isfinite(v) else 0, _num(a)]
                       for d, o, h, l, c, v, a in zip(g["date"], g["open"], g["high"], g["low"], g["close"], g["volume"], g["ema200"])]}
            if wk is not None:
                x = wk[wk["symbol"] == s].sort_values("last_day").tail(weeks)
                e["w"] = [[r.last_day, _num(r.open), _num(r.high), _num(r.low), _num(r.close), int(r.volume) if np.isfinite(r.volume) else 0, _num(r.ema50)] for r in x.itertuples()]
            if mo is not None:
                x = mo[mo["symbol"] == s].sort_values("month").tail(months)
                e["m"] = [[r.last_day, _num(r.open), _num(r.high), _num(r.low), _num(r.close), int(r.volume) if np.isfinite(r.volume) else 0, _num(r.ema10)] for r in x.itertuples()]
            out[s] = e
        payload = {"asof": str(df["date"].max().date()), "updated_at": pd.Timestamp.now(tz="Asia/Kolkata").strftime("%Y-%m-%d %H:%M IST"),
                   "index": INDEX_NAME, "avg": {"D": "EMA 200 (days)", "W": "EMA 50 (weeks)", "M": "EMA 10 (months)"}, "symbols": out}
        path = os.path.join(docs_dir, "ohlc.json"); tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(payload, fh, allow_nan=False, separators=(",", ":"))
        os.replace(tmp, path)
        log(f"OHLC dashboard data written: {path} ({len(out)} symbols)")
        return True
    except Exception as e:
        log(f"OHLC export skipped: {type(e).__name__}: {e}")
        return False
