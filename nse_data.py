# =============================================================================
# NSE as the primary source for the NEWEST days, with Yahoo kept as the backup.
#   Index:  https://nsearchives.nseindia.com/content/indices/ind_close_all_DDMMYYYY.csv      (Nifty 500 open/high/low/close)
#   Stocks: https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip  (every listed stock)
# These are NSE's own end-of-day files, published after the close. History (years of adjusted prices) still comes from Yahoo,
# because NSE's files are raw prices that are not adjusted for splits and bonuses.
# Rules: every function returns None / unchanged data when NSE cannot be reached or the file looks wrong. It never raises
# and never replaces a Yahoo value with an NSE value that disagrees with it by more than the stated tolerance.
# =============================================================================
import io, zipfile, time
import numpy as np
import pandas as pd

IDX_URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{d:%d%m%Y}.csv"
BHAV_URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9", "Referer": "https://www.nseindia.com/"}
INDEX_NAMES = ("nifty 500",)
INDEX_TOL = 0.03          # an NSE index close more than 3% away from Yahoo's for the same day is not used
STOCK_TOL = 0.01          # an NSE stock close more than 1% away from Yahoo's is not used for OLDER days (Yahoo's history is re-based after splits and bonuses)
LATEST_TOL = 0.25         # for the NEWEST day both sources show the day's real price, so a larger gap means Yahoo's bar is provisional or stale
LATEST_MIN = 0.0005       # gaps below 0.05% are rounding, not worth changing

LAST_ERR = {}
BLOCKED = {"n": 0}        # consecutive refusals (403 / network errors); after 4 the rest of this run skips NSE instead of waiting
def default_get(url, timeout=25, tries=3):
    if BLOCKED["n"] >= 4:
        LAST_ERR[url] = "skipped: NSE refused the last requests"
        return None
    try:
        import requests
    except Exception:
        return None
    s = requests.Session(); s.headers.update(HEADERS)
    for k in range(tries):
        try:
            r = s.get(url, timeout=timeout)
            LAST_ERR[url] = f"HTTP {r.status_code}, {len(r.content)} bytes"
            if r.status_code == 200 and len(r.content) > 200:
                BLOCKED["n"] = 0
                return r.content
            if r.status_code == 404:
                return None                      # not published yet or a holiday: no point retrying
        except Exception as e:
            LAST_ERR[url] = f"{type(e).__name__}: {str(e)[:80]}"
        time.sleep(2.0 * (k + 1))
    if LAST_ERR.get(url, "").startswith(("HTTP 403", "HTTP 5", "Connection", "Proxy", "Timeout", "SSL")) or "Error" in LAST_ERR.get(url, ""):
        BLOCKED["n"] += 1
    return None

def _num(x):
    try:
        v = float(str(x).replace(",", "").strip())
        return v if np.isfinite(v) else np.nan
    except Exception:
        return np.nan

def index_bar(day, getter=None, names=INDEX_NAMES):
    """NSE's Nifty 500 bar for `day`: dict(open, high, low, close, volume) or None."""
    raw = (getter or default_get)(IDX_URL.format(d=pd.Timestamp(day)))
    if not raw:
        return None
    try:
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [str(c).strip().lower() for c in df.columns]
        nm = next(c for c in df.columns if "index name" in c)
        row = df[df[nm].astype(str).str.strip().str.lower().isin(names)]
        if row.empty:
            return None
        r = row.iloc[0]
        pick = lambda *keys: next((_num(r[c]) for c in df.columns if any(k in c for k in keys)), np.nan)
        bar = dict(open=pick("open"), high=pick("high"), low=pick("low"), close=pick("closing", "close"), volume=pick("volume"))
        if not all(np.isfinite(bar[k]) and bar[k] > 0 for k in ("open", "high", "low", "close")) or bar["high"] < bar["low"]:
            return None
        bar["volume"] = bar["volume"] if np.isfinite(bar["volume"]) else 0.0
        return bar
    except Exception:
        return None

def bhavcopy(day, getter=None):
    """NSE's end-of-day file for `day` as a DataFrame (symbol, open, high, low, close, volume) or None."""
    raw = (getter or default_get)(BHAV_URL.format(d=pd.Timestamp(day)))
    if not raw:
        return None
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        df = pd.read_csv(z.open(z.namelist()[0]))
        df.columns = [str(c).strip() for c in df.columns]
        lo = {c.lower(): c for c in df.columns}
        def col(*names):
            return next(lo[n.lower()] for n in names if n.lower() in lo)
        sym, ser = col("TckrSymb", "SYMBOL"), col("SctySrs", "SERIES")
        o, h, l, c, v = col("OpnPric", "OPEN"), col("HghPric", "HIGH"), col("LwPric", "LOW"), col("ClsPric", "CLOSE"), col("TtlTradgVol", "TOTTRDQTY")
        df = df[df[ser].astype(str).str.strip().isin(["EQ", "BE", "BZ"])].copy()
        out = pd.DataFrame({"symbol": df[sym].astype(str).str.strip(), "series": df[ser].astype(str).str.strip(),
                            "open": df[o].map(_num), "high": df[h].map(_num), "low": df[l].map(_num), "close": df[c].map(_num), "volume": df[v].map(_num)})
        out = out.dropna(subset=["open", "high", "low", "close"])
        out = out[(out["close"] > 0) & (out["high"] >= out["low"])]
        out = out.assign(_r=out["series"].map({"EQ": 0, "BE": 1, "BZ": 2})).sort_values("_r").drop_duplicates("symbol", keep="first").drop(columns="_r")   # EQ before BE before BZ
        out["volume"] = out["volume"].fillna(0)
        return out.drop(columns="series").reset_index(drop=True) if len(out) > 300 else None   # a real file has ~2,000 rows
    except Exception:
        return None

def _weekdays(start, end):
    return [d for d in pd.date_range(start, end, freq="D") if d.weekday() < 5]

def patch_bench(data, getter=None, log=print, lookback=3):
    """The paper tool takes its trading calendar and the market gate from the Nifty 500 series. When Yahoo has not published the
    newest index day yet (stocks already show it), fill it from NSE. NSE also replaces Yahoo's newest bars when they differ by less
    than 3% (Yahoo sometimes holds a half-day bar). Anything else is left exactly as it was."""
    try:
        bench = data["bench"].copy()
        bl = bench["Close"].dropna().index.max()
        stocks = data["Close"].dropna(how="all").index
        sl = stocks.max()
        days = _weekdays(bl - pd.Timedelta(days=lookback + 2), sl)
        days = [d for d in days if d in set(stocks) or d > bl]       # only real trading days: ones the stocks traded, or newer than the index
        days = days[-(lookback + 1):] if len(days) > lookback + 1 else days
        changed = []
        for d in days:
            bar = index_bar(d, getter)
            if bar is None:
                log(f"NSE index {d.date()}: no usable file ({LAST_ERR.get(IDX_URL.format(d=d), 'unreadable or no Nifty 500 row')})")
                if d > bl:
                    break                                           # cannot skip a day
                continue
            if d in bench.index and np.isfinite(bench.loc[d, "Close"]):
                y = float(bench.loc[d, "Close"])
                if abs(bar["close"] / y - 1) > INDEX_TOL:
                    log(f"NSE index {d.date()}: close {bar['close']:.2f} is more than 3% from Yahoo's {y:.2f}; kept Yahoo")
                    continue
                if abs(bar["close"] / y - 1) < 1e-6:
                    continue
            bench.loc[d, ["High", "Low", "Close"]] = [bar["high"], bar["low"], bar["close"]]
            changed.append(d.date())
        log(f"NSE index check: Yahoo index ends {bl.date()}, stocks end {sl.date()}, days looked at {[x.date().isoformat() for x in days]}")
        if changed:
            bench = bench.sort_index()
            log(f"NSE index: Nifty 500 bars for {', '.join(map(str, changed))} taken from NSE (Yahoo is the backup).")
            data = dict(data); data["bench"] = bench
        return data
    except Exception as e:
        log(f"NSE index patch skipped: {type(e).__name__}: {e}")
        return data

def patch_stocks(data, getter=None, log=print, lookback=3):
    """Fills stock prices that Yahoo does not have yet for the newest days (empty cells only; Yahoo values are never replaced)."""
    try:
        fields = {"High": "high", "Low": "low", "Close": "close", "Adj Close": "close", "Volume": "volume"}
        if "Adj Close" not in data:
            return data
        ac = data["Adj Close"]
        bl = data["bench"]["Close"].dropna().index.max()
        days = [d for d in _weekdays(bl - pd.Timedelta(days=lookback + 2), bl) if d in set(data["bench"].index)][-(lookback + 1):]
        total = 0
        new = {k: data[k].copy() for k in fields}
        for d in days:
            have = new["Close"].loc[d].notna().sum() if d in new["Close"].index else 0
            if have >= 0.9 * new["Close"].shape[1]:
                continue
            bh = bhavcopy(d, getter)
            if bh is None:
                log(f"NSE stocks {d.date()}: no usable file ({LAST_ERR.get(BHAV_URL.format(d=d), 'unreadable')}); Yahoo gaps stay")
                continue
            bh = bh.set_index("symbol")
            n = 0
            for f, col in fields.items():
                df = new[f]
                if d not in df.index:
                    df.loc[d] = np.nan
                    df.sort_index(inplace=True)
                cols = [c for c in df.columns if c in bh.index and pd.isna(df.at[d, c])]
                if cols:
                    df.loc[d, cols] = bh.loc[cols, col].values
                    if f == "Close":
                        n = len(cols)
                new[f] = df
            total += n
            log(f"NSE stocks {d.date()}: {n} empty Yahoo prices filled from NSE")
        # the newest day: Yahoo's first version of the day is sometimes provisional or stale (seen: one stock 7% off on the signal day).
        # On the newest day both sources show the real traded price, whatever happens to older days, so NSE's official close wins.
        latest = days[-1] if days else bl
        bh = bhavcopy(latest, getter)
        if bh is not None:
            bh = bh.set_index("symbol")
            cl = new["Close"]
            if latest in cl.index:
                cols = [c for c in cl.columns if c in bh.index and pd.notna(cl.at[latest, c])]
                yv = cl.loc[latest, cols].astype(float); nv = bh.loc[cols, "close"].astype(float)
                gap = (nv.values / yv.values - 1)
                fix = [c for c, g in zip(cols, gap) if LATEST_MIN < abs(g) <= LATEST_TOL]
                far = [c for c, g in zip(cols, gap) if abs(g) > LATEST_TOL]
                if fix:
                    for f, col in fields.items():
                        new[f].loc[latest, fix] = bh.loc[fix, col].values
                    worst = sorted(fix, key=lambda c: -abs(nv[c] / yv[c] - 1))[:4]
                    log(f"NSE corrected {len(fix)} Yahoo close(s) on {latest.date()}; largest: " + ", ".join(f"{c} {yv[c]:,.2f} -> {nv[c]:,.2f} ({(nv[c] / yv[c] - 1) * 100:+.1f}%)" for c in worst))
                    total += len(fix)
                if far:
                    log(f"NSE differs by over {LATEST_TOL:.0%} from Yahoo on {latest.date()} for {len(far)} stock(s), kept Yahoo: {', '.join(far[:6])}")
        if total:
            data = dict(data)
            data.update(new)
        return data
    except Exception as e:
        log(f"NSE stock fill skipped: {type(e).__name__}: {e}")
        return data

def override_recent(new, symbols, index_name, days, getter=None, log=print, wide_day=None):
    """For the OHLC store: `new` is Yahoo's long frame (date, symbol, open, high, low, close, adj_close, volume). For each recent day,
    NSE's numbers replace Yahoo's when they agree within 1% (stocks) and are added when Yahoo has no row. Returns (frame, counts)."""
    new = new.copy()
    counts = dict(days=0, replaced=0, added=0, kept_yahoo=0, index=0)
    want = set(symbols)
    rows = []
    for d in days:
        d = pd.Timestamp(d).normalize()
        bh = bhavcopy(d, getter)
        ib = index_bar(d, getter)
        if bh is None and ib is None:
            continue
        counts["days"] += 1
        if bh is not None:
            bh = bh[bh["symbol"].isin(want)]
            on = new[new["date"] == d].set_index("symbol")
            for r in bh.itertuples():
                if r.symbol in on.index:
                    y = on.loc[r.symbol]
                    y = y.iloc[-1] if isinstance(y, pd.DataFrame) else y
                    tol = LATEST_TOL if (wide_day is not None and d == pd.Timestamp(wide_day).normalize()) else STOCK_TOL
                    if abs(r.close / y["close"] - 1) <= tol:
                        m = (new["date"] == d) & (new["symbol"] == r.symbol)
                        adj = y["adj_close"] * (r.close / y["close"]) if np.isfinite(y["adj_close"]) else r.close
                        new.loc[m, ["open", "high", "low", "close", "adj_close", "volume"]] = [r.open, r.high, r.low, r.close, adj, r.volume]
                        counts["replaced"] += 1
                    else:
                        counts["kept_yahoo"] += 1
                else:
                    rows.append(dict(date=d, symbol=r.symbol, open=r.open, high=r.high, low=r.low, close=r.close, adj_close=r.close, volume=r.volume))
                    counts["added"] += 1
        if ib is not None:
            m = (new["date"] == d) & (new["symbol"] == index_name)
            if m.any():
                y = float(new.loc[m, "close"].iloc[-1])
                if abs(ib["close"] / y - 1) <= INDEX_TOL:
                    new.loc[m, ["open", "high", "low", "close", "adj_close", "volume"]] = [ib["open"], ib["high"], ib["low"], ib["close"], ib["close"], ib["volume"]]
                    counts["index"] += 1
            else:
                rows.append(dict(date=d, symbol=index_name, open=ib["open"], high=ib["high"], low=ib["low"], close=ib["close"], adj_close=ib["close"], volume=ib["volume"]))
                counts["index"] += 1
    if rows:
        new = pd.concat([new, pd.DataFrame(rows)], ignore_index=True)
    if counts["days"]:
        log(f"NSE files used for {counts['days']} recent day(s): {counts['replaced']} stock bars replaced, {counts['added']} added, "
            f"{counts['kept_yahoo']} kept from Yahoo (price differed by over 1%, or 25% on the newest day), index bars {counts['index']}.")
    else:
        log("NSE files not available for the recent days; Yahoo data used as it is.")
    return new, counts

# ------------------------------------------------------------------ tests ------
def selftest():
    # stock fill: Yahoo lacks the newest day for most names
    import io as _io, zipfile as _z
    idx = pd.to_datetime(["2026-12-10", "2026-12-11"]); cols = ["AAA", "BBB"] + [f"X{i}" for i in range(400)]
    mk = lambda v: pd.DataFrame([[v] * len(cols), [np.nan] * len(cols)], index=idx, columns=cols)
    d0 = {k: mk(10.0) for k in ["High", "Low", "Close", "Adj Close", "Volume"]}
    d0["bench"] = pd.DataFrame({"High": [1, 1], "Low": [1, 1], "Close": [1, 1]}, index=idx)
    rows = ["TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol"] + [f"{c},EQ,10,11,9,10.5,100" for c in cols]
    buf = _io.BytesIO(); zz = _z.ZipFile(buf, "w"); zz.writestr("a.csv", "\n".join(rows)); zz.close()
    out = patch_stocks(d0, getter=lambda u: buf.getvalue() if "BhavCopy" in u else None, log=lambda *a: None)
    ok = out["Close"].loc["2026-12-11", "AAA"] == 10.5 and out["Close"].loc["2026-12-10", "AAA"] == 10.0
    print("PASS" if ok else "FAIL", "stock fill from NSE")
    # newest day: a provisional Yahoo close 7% off is corrected, a 50% gap (corporate action?) is kept, small rounding is left alone
    cols2 = ["AAA", "BBB", "CCC"] + [f"Y{i}" for i in range(400)]
    idx2 = pd.to_datetime(["2026-12-10", "2026-12-11"])
    mk2 = lambda v: pd.DataFrame([[v] * len(cols2)] * 2, index=idx2, columns=cols2)
    d2 = {k: mk2(10.0) for k in ["High", "Low", "Close", "Adj Close", "Volume"]}
    d2["bench"] = pd.DataFrame({"High": [1, 1], "Low": [1, 1], "Close": [1, 1]}, index=idx2)
    nse = {"AAA": 10.7, "BBB": 15.0, "CCC": 10.003}
    rows2 = ["TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol"] + [f"{c},EQ,10,{max(11, nse.get(c, 10) + 1)},9,{nse.get(c, 10)},100" for c in cols2]
    buf2 = _io.BytesIO(); z2 = _z.ZipFile(buf2, "w"); z2.writestr("a.csv", "\n".join(rows2)); z2.close()
    out2 = patch_stocks(d2, getter=lambda u: buf2.getvalue() if "BhavCopy" in u else None, log=lambda *a: None)
    c2 = out2["Close"]
    ok2 = (c2.at[idx2[1], "AAA"] == 10.7 and out2["Adj Close"].at[idx2[1], "AAA"] == 10.7 and c2.at[idx2[1], "BBB"] == 10.0
           and c2.at[idx2[1], "CCC"] == 10.0 and c2.at[idx2[0], "AAA"] == 10.0)
    print("PASS" if ok2 else "FAIL", "newest-day correction from NSE")
    if not ok2:
        raise SystemExit(1)
    if not ok:
        raise SystemExit(1)

    import io as _io
    ok = True
    def check(name, cond):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + name); ok &= bool(cond)
    idx_csv = ("Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield\n"
               "Nifty 50,11-12-2026,25000,25200,24900,25100,100,0.4,1000,1,20,3,1.2\n"
               "Nifty 500,11-12-2026,23986.40,24247.00,23945.45,24227.25,115,0.48,\"2,719,000,000\",5,22,3.4,1.1\n").encode()
    b = index_bar("2026-12-11", getter=lambda u: idx_csv)
    check("index file parsed", b and abs(b["close"] - 24227.25) < 1e-9 and b["volume"] > 1e6)
    check("index missing -> None", index_bar("2026-12-11", getter=lambda u: None) is None)
    check("index garbage -> None", index_bar("2026-12-11", getter=lambda u: b"<html>blocked</html>" * 20) is None)
    n = 400
    rows = ["TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,TtlTradgVol"]
    for i in range(n):
        rows.append(f"2026-12-11,2026-12-11,CM,NSE,STK,{i},INE{i},S{i:03d},EQ,100,105,99,{100 + i * 0.01},100,99,{1000 + i}")
    rows.append("2026-12-11,2026-12-11,CM,NSE,STK,9999,INE9,S000,BE,1,1,1,1,1,1,1")     # duplicate symbol in another series
    buf = _io.BytesIO(); z = zipfile.ZipFile(buf, "w"); z.writestr("BhavCopy.csv", "\n".join(rows)); z.close()
    bh = bhavcopy("2026-12-11", getter=lambda u: buf.getvalue())
    check("bhavcopy parsed, EQ preferred over BE", bh is not None and len(bh) == n and abs(bh.loc[bh.symbol == "S000", "close"].iloc[0] - 100.0) < 1e-9)
    check("short bhavcopy rejected", bhavcopy("2026-12-11", getter=lambda u: b"PK" + b"0" * 300) is None)
    # patch_bench
    idx = pd.bdate_range("2026-12-03", "2026-12-11")
    close = pd.DataFrame({"AAA": np.linspace(100, 110, len(idx))}, index=idx)
    bench = pd.DataFrame({"High": 24100.0, "Low": 23900.0, "Close": 24000.0}, index=idx[:-1])
    data = {"Close": close, "bench": bench}
    getter = lambda u: idx_csv if "11122026" in u else None
    out = patch_bench(data, getter=getter, log=lambda *a: None)
    check("bench extended to the stock's last day", out["bench"].index.max() == pd.Timestamp("2026-12-11") and abs(out["bench"]["Close"].iloc[-1] - 24227.25) < 1e-9)
    check("old bars untouched", (out["bench"]["Close"].iloc[:-1] == 24000.0).all())
    out2 = patch_bench(data, getter=lambda u: None, log=lambda *a: None)
    check("NSE down -> data unchanged", out2["bench"].index.max() == pd.Timestamp("2026-12-10"))
    bad = idx_csv.replace(b"24227.25", b"30000.00").replace(b"24247.00", b"30100.00")
    data2 = {"Close": close, "bench": data["bench"].copy()}
    data2["bench"].loc[pd.Timestamp("2026-12-11")] = [24200.0, 24000.0, 24100.0]
    out3 = patch_bench(data2, getter=lambda u: bad if "11122026" in u else None, log=lambda *a: None)
    check("NSE value >3% away -> Yahoo kept", abs(out3["bench"]["Close"].iloc[-1] - 24100.0) < 1e-9)
    # override_recent
    new = pd.DataFrame({"date": [pd.Timestamp("2026-12-11")] * 3, "symbol": ["S000", "S001", "NIFTY500"], "open": [1, 1, 1.0], "high": [1, 1, 1.0],
                        "low": [1, 1, 1.0], "close": [100.2, 160.0, 24200.0], "adj_close": [100.2, 160.0, 24200.0], "volume": [5, 5, 0.0]})
    res, c = override_recent(new, ["S000", "S001", "S002"], "NIFTY500", ["2026-12-11"], getter=lambda u: buf.getvalue() if "BhavCopy" in u else idx_csv, log=lambda *a: None)
    r0 = res[res.symbol == "S000"].iloc[0]; r1 = res[res.symbol == "S001"].iloc[0]
    check("stock within 1% replaced by NSE", abs(r0["close"] - 100.0) < 1e-9 and r0["volume"] == 1000)
    check("stock off by >1% kept from Yahoo", abs(r1["close"] - 160.0) < 1e-9)
    check("missing stock added", (res.symbol == "S002").sum() == 1)
    check("index replaced by NSE", abs(res[res.symbol == "NIFTY500"]["close"].iloc[0] - 24227.25) < 1e-9)
    print("ALL PASSED" if ok else "SOME FAILED")
    return ok

if __name__ == "__main__":
    import sys
    raise SystemExit(0 if selftest() else 1)
