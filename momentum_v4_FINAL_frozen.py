# =============================================================================
# NIFTY 500 MOMENTUM v4: backtest + trade statistics + Monte Carlo + daily/monthly REVIEW (paste into ONE Colab cell)
# =============================================================================
# MODE='review'  -> refresh prices, check holdings, list BUY / HOLD / SELL for your account (run daily or monthly)
# MODE='checks'  -> robustness checks (big winners, late fills, benchmark, price jumps, deflated Sharpe) and the gold/bond/liquid test
# MODE='munger'  -> the Munger attack: random-pick control, remove-one-rule, nearby settings, 3x costs, Rs 50k affordability, rolling windows
# MODE='munger2' -> second round: the lean plan (3 rules removed), simple-momentum and weighting controls, regimes, correlation, entry quality, deflated Sharpe
# MODE='full'    -> backtest, variants with pass/fail marks, trade statistics, bootstrap Monte Carlo
# HOW TO RUN (change values in CFG only, never delete lines):
#   Step 1:       MODE="selftest" -> checks that Screener pages can be read (takes seconds).
#   Step 2:       MODE="full"  -> backtest, pass marks, trade statistics, Monte Carlo (first run fetches Screener
#                 company pages for the quality test: about 10 minutes, then cached). Run screener_selftest() first.
#   Every month:  MODE="review" + put your holdings in HOLDINGS -> BUY / HOLD / SELL list for the account.
#   Every week:   same, to check the market gate and stocks that closed below their 200-day average.
# What it does: downloads prices (Yahoo Finance), filters and ranks stocks,
# applies a market gate (when to hold cash / gold), simulates the portfolio with
# costs and an estimate of tax, compares variants, and prints today's list.
#
# READ BEFORE TRUSTING THE NUMBERS
#  1. Survivorship bias: by default the universe is TODAY'S Nifty 500 applied to
#     the past. Companies that failed or dropped out are missing, so returns will
#     look much better than reality. Compare against the "universe equal weight"
#     line (it has the same bias), or supply MEMBERSHIP_CSV (point-in-time).
#  2. No history for ASM/GSM lists, promoter pledge or past fundamentals, so they
#     are not backtested. EXCLUDE only removes names you type in.
#  3. Large/mid cap is approximated by the most traded stocks, not market cap.
#  4. Nifty 500 benchmark is the PRICE index (no dividends).
#  5. Signals use the close of day t; trades happen at the close of day t+1.
# =============================================================================

import io, os, sys, subprocess, warnings
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

warnings.filterwarnings("ignore")

CFG = dict(
    # ---- data ----
    DATA_START="2006-01-01",      # extra years are needed to warm up 252-day signals
    BACKTEST_START="2008-01-01",
    END=None,                     # None = latest
    UNIVERSE_CSV=None,            # path to ind_nifty500list.csv if auto download fails
    MEMBERSHIP_CSV=None,          # optional point-in-time file with columns: date,symbol
    BENCHMARK="^CRSLDX",          # Nifty 500 (falls back to ^NSEI)
    GOLD="GOLDBEES.NS",
    CACHE="momentum_prices.pkl",  # delete this file to re-download
    EXCLUDE=[],                   # e.g. ["ABC","XYZ"]: current ASM/GSM/red-flag names

    # ---- universe and filters ----
    LIQUID_TOP=250,               # keep the 250 most traded (large/mid proxy)
    DROP_ILLIQUID_PCT=0.10,
    MIN_TRADED_CR=5.0,            # median daily traded value, Rs crore (3 months)
    MIN_PRICE=50.0,               # on split-adjusted price
    MAX_VOL_PCTILE=0.90,          # drop the most volatile 10%
    MAX_CIRCUIT_DAYS=5,           # in last 63 days (estimated from OHLC)
    F_ABOVE_200=True,             # stock must be in an up-trend, as defined by STOCK_TREND
    STOCK_TREND="ema_d",          # ema_d = 200-day EMA, ema_w = 50-week EMA, ema_m = 10-month EMA,
                                  # ema_all = all three, sma_d = old 200-day simple average
    STOCK_EXIT_CHECK="W",         # W = sell a holding that closes below its average at week end,
                                  # M = check only at month end
    F_ABSOLUTE=False,             # stock 12m return > cash rate
    F_REL_STRENGTH=True,          # buy only if the stock beat the Nifty 500 over RS_DAYS
    RS_DAYS=126,                  # 63 = 3 months, 126 = 6 months, 252 = 12 months
    RS_BUY_ONLY=True,             # False: a holding is also sold when it stops beating the index
    F_TREND_STACK=False,          # close>50>150>200 DMA and above Supertrend(10,3)

    # ---- ranking ----
    RANK="nse_6_12",              # nse_6_12, risk_adj_6_12, ret_12m, ret_12_1, ret_6m,
                                  # ma_ratio, high_52w, fip, podcast

    # ---- portfolio ----
    N=10,                         # 10 stocks for a Rs 50k account (v3 tested 15)
    EXIT_RANK=20,                 # keep the same 2 x N ratio that was tested (15 stocks -> rank 30)                 # a holding is sold only if its rank falls below this
    WEIGHTING="equal",            # inv_vol or equal
    STOCK_CAP=0.10,
    TRIM_CAP=0.13,
    SECTOR_CAP=3,                 # max stocks per industry (tested 4 of 15; 3 of 10 keeps a similar share)
    FULL_REWEIGHT_MONTHS=(3, 6, 9, 12),
    MAX_PRICE=None,               # e.g. 5000 = never buy a stock priced above this (one share must fit the slot)
    RANDOM_SEED=0,                # used only by RANK="random" (the control test in MODE="munger")
    HIGH_NEAR=None,               # e.g. 0.15 = buy only stocks within 15% of their 52-week high
    MAX_BETA=None,                # e.g. 1.0 = only buy stocks that move less than the market
    TRAIL_STOP=None,              # e.g. 0.15 = sell if 15% below its high since purchase
    REVIEW_MONTHS=(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12),  # month-ends when ranks are re-checked

    # ---- when to hold cash ----
    GATE="ma200",                 # none, ma200, absolute, stepped, supertrend_w, trend_stack
    GATE_CHECK="W",               # W = check the gate weekly, M = only at month end
    BUY_FILTERS_ONLY=True,        # True: liquidity/price/volatility/circuit screens apply to new buys only
    VOL_TARGET=0.20,              # None to switch off
    GOLD_MODE="none",             # none, half, full (share of idle money, only if gold beats cash)
    ST_WEEKLY=(1, 2.5),           # weekly Supertrend (ATR length, multiplier)

    # ---- money ----
    CAPITAL=1_000_000,
    CASH_RATE=0.065,              # liquid fund / hurdle rate
    COST=0.004,                   # per side: brokerage, STT, charges, slippage
    APPLY_TAX=True,
    STCG=0.20, LTCG=0.125, LTCG_FREE=125_000, SLAB=0.30,

    RUN_VARIANTS=True,

    # ---- v4: your account and the review ----
    MODE="review",                # "selftest" (Screener check only), "review" (daily/monthly), "full" (backtest + Monte Carlo) or "checks"
    SELFTEST_SYMBOLS=["DIVISLAB", "TATAMOTORS"],   # companies read in selftest mode
    ACCOUNT=50_000,               # money you will put in this strategy, Rs
    HOLDINGS=None,                # what you own now: {"SYMBOL": {"qty": 10, "avg": 123.4}} or a CSV path
                                  # with columns symbol,qty,avg_price
    SURV_SOURCE="nse",            # ASM/GSM lists: "nse" (NSE website, cookies), "file" (downloaded by you), "none"
    ASM_FILE=None, GSM_FILE=None, # paths of CSV/Excel files from NSE when SURV_SOURCE="file" (or as fallback)
    SURV_CACHE="surveillance_cache.json",   # the lists are reused for the rest of the same day
    MAX_PLEDGE=20.0,              # NSE rule: skip promoter pledge above this %
    SHORTLIST=40,                 # how many top-ranked names get a fundamentals check in review

    # ---- v4: fundamentals from Screener ----
    FUND_SOURCE="web",            # "web" = read company pages from screener.in (polite, cached),
                                  # "csv" = a Screener export you upload, "none" = skip fundamentals
    FUND_CSV=None,                # path of the exported file when FUND_SOURCE="csv"
    FUND_CACHE="fundamentals_cache.pkl",
    FUND_MAX_AGE_DAYS=30,         # fetch a company again when its saved page is older than this
    FUND_PAUSE=1.5,               # seconds between page requests
    FUND_UNIVERSE=350,            # full mode: how many of the most traded stocks to fetch for the quality test
    QUALITY_LAG_DAYS=120,         # annual results are used only this many days after the year end
    F_QUALITY_DROP=0.0,           # e.g. 0.3 = drop the worst 30% on quality (needs fundamentals)

    # ---- v4: Monte Carlo ----
    MC_PATHS=5000, MC_BLOCK=21, MC_YEARS=5, MC_HAIRCUT=0.03, SEED=42,
    SMALL_ACCOUNT_COSTS=(0.005, 0.008),   # extra cost cases per side: fixed brokerage/DP fees hurt Rs 5k positions

    # ---- v5: robustness checks (MODE="checks") and parking of idle money ----
    EXEC_DELAY=0,                 # extra trading days between the signal and the fill (0 = next close, as always)
    JUMP_CLEAN="both",            # one-day moves above 50%: "both" = set to zero (as before), "up_only" = zero only the
                                  # jumps up and keep the falls (adverse), "none" = leave the data as downloaded
    PARK=None,                    # None = idle money in the liquid fund (or GOLD_MODE). (g, b) = share of the IDLE money
                                  # held in gold and in corporate bonds at all times; the rest stays in the liquid fund
    PARK_TREND=False,             # True: the gold share is held only while gold's 6-month trend beats cash
    BOND_RATE=0.075,              # corporate-bond fund stand-in, a year before tax (an assumption: no free long history)
    BOND_SHOCK=None,              # e.g. ("2020-03-23", -0.10): one-off loss in the bond fund (credit event stress)
    BENCH_DIV=0.012,              # dividend yield added to the Nifty 500 price index to make a total-return proxy
    SECTOR_FROM_PIT=True,         # with MEMBERSHIP_CSV: use the file's industry labels for every stock it lists (one label
                                  # set for old and new members). False = keep NSE list labels where they exist
    TRI_CSV=None,                 # optional: file with columns date,level of the real Nifty 500 total return index
                                  # (made by pit_tools_colab.py); replaces the dividend stand-in in the checks
    N_RANDOM=20,                  # MODE="munger": how many random-pick runs (each is a full backtest)
    TRIALS=20,                    # about how many variants were tried in total (for the deflated Sharpe ratio)
)

# ---------------------------------------------------------------- data --------
def _ensure(pkg):
    try:
        __import__(pkg)
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", pkg])

def load_universe(cfg):
    if cfg["UNIVERSE_CSV"]:
        df = pd.read_csv(cfg["UNIVERSE_CSV"])
    else:
        import requests
        urls = ["https://niftyindices.com/IndexConstituent/ind_nifty500list.csv",
                "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
                "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"]
        df = None
        for u in urls:
            try:
                r = requests.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
                r.raise_for_status()
                tmp = pd.read_csv(io.StringIO(r.text))
                if "Symbol" in tmp.columns:
                    df = tmp
                    break
            except Exception as e:
                print("Could not fetch", u, "-", type(e).__name__)
        if df is None:
            try:
                from google.colab import files
                print("Upload ind_nifty500list.csv (download it from niftyindices.com)")
                up = files.upload()
                df = pd.read_csv(io.BytesIO(next(iter(up.values()))))
            except ImportError:
                raise RuntimeError("Set CFG['UNIVERSE_CSV'] to the Nifty 500 list file.")
    sector = dict(zip(df["Symbol"].str.strip(), df.get("Industry", pd.Series("NA", index=df.index))))
    return list(sector), sector

def load_data(cfg):
    symbols, sector = load_universe(cfg)
    members = None
    if cfg["MEMBERSHIP_CSV"]:
        members = pd.read_csv(cfg["MEMBERSHIP_CSV"], parse_dates=["date"])
        symbols = sorted(set(symbols) | set(members["symbol"]))
        if "industry" in members.columns:
            lab = (members.dropna(subset=["industry"]).sort_values("date").groupby("symbol")["industry"].last())
            lab = lab.astype(str).str.strip()
            known = set(sector)
            for sy, ind in lab.items():
                if cfg.get("SECTOR_FROM_PIT", True) or sy not in known:
                    sector[sy] = ind
            print(f"Industry labels: {len(lab)} stocks labelled from the membership file; "
                  f"{len(set(symbols) - set(sector))} stocks have no label (they are not limited by the industry cap).")
        else:
            print("WARNING: the membership file has no 'industry' column; stocks outside today's list get no label and "
                  "escape the 3-per-industry cap. Re-run the converter.")
    if cfg["CACHE"] and os.path.exists(cfg["CACHE"]):
        print("Using cached prices:", cfg["CACHE"])
        data = pd.read_pickle(cfg["CACHE"])
    else:
        _ensure("yfinance")
        import yfinance as yf

        def dl(tickers):
            x = yf.download(tickers, start=cfg["DATA_START"], end=cfg["END"], auto_adjust=False,
                            progress=False, threads=True, group_by="column")
            if not isinstance(x.columns, pd.MultiIndex):
                x.columns = pd.MultiIndex.from_product([x.columns, tickers])
            return x

        tickers = [s + ".NS" for s in symbols]
        parts = []
        for i in range(0, len(tickers), 50):
            parts.append(dl(tickers[i:i + 50]))
            print(f"downloaded {min(i + 50, len(tickers))}/{len(tickers)}")
        raw = pd.concat(parts, axis=1)
        data = {}
        for field in ["High", "Low", "Close", "Adj Close", "Volume"]:
            t = raw[field].copy()
            t.columns = [c[:-3] if c.endswith(".NS") else c for c in t.columns]
            data[field] = t.dropna(axis=1, how="all")
        bench = dl([cfg["BENCHMARK"]]).dropna(how="all")
        days = (data["Close"].notna().sum(axis=1) > 0.2 * data["Close"].shape[1]).sum()
        if len(bench) < max(1000, 0.95 * days):
            print("WARNING: Nifty 500 history is missing or patchy, using Nifty 50 (^NSEI) as benchmark")
            bench = dl(["^NSEI"]).dropna(how="all")
        data["bench"] = pd.DataFrame({f: bench[f].iloc[:, 0] for f in ["High", "Low", "Close"]})
        gold = dl([cfg["GOLD"]])
        data["gold"] = gold["Adj Close"].iloc[:, 0]
        got = data["Adj Close"].shape[1]
        if got < 0.8 * len(symbols):
            print(f"WARNING: only {got} of {len(symbols)} stocks downloaded (Yahoo may be rate limiting). "
                  "Not cached; run again later.")
        elif cfg["CACHE"]:
            pd.to_pickle(data, cfg["CACHE"])
    missing = sorted(set(symbols) - set(data["Adj Close"].columns))
    if missing:
        print(f"No price data for {len(missing)} symbols, e.g. {missing[:8]}")
    data["sector"], data["members"] = sector, members
    return data

# ---------------------------------------------------------- indicators --------
def supertrend_up(high, low, close, n, mult):
    """True where close is in a Supertrend up-trend. Wilder-smoothed ATR."""
    h, l, c = (np.asarray(x, float) for x in (high, low, close))
    prev = np.r_[np.nan, c[:-1]]
    tr = np.fmax(h - l, np.fmax(np.abs(h - prev), np.abs(l - prev)))
    atr = pd.Series(tr).ewm(alpha=1 / n, adjust=False).mean().values
    mid = (h + l) / 2
    ub, lb = mid + mult * atr, mid - mult * atr
    out = np.zeros(len(c), bool)
    fu = fl = np.nan
    up, pc = False, np.nan
    for i in range(len(c)):
        if np.isnan(c[i]) or np.isnan(ub[i]):
            continue
        if np.isnan(fu):
            fu, fl = ub[i], lb[i]
        else:
            pu, pl = fu, fl
            fu = ub[i] if (ub[i] < pu or pc > pu) else pu
            fl = lb[i] if (lb[i] > pl or pc < pl) else pl
            if c[i] > pu:
                up = True
            elif c[i] < pl:
                up = False
        out[i], pc = up, c[i]
    return out

def prepare(data, cfg):
    bench = data["bench"].dropna(subset=["Close"]).sort_index()
    idx = bench.index
    bench = bench.assign(High=bench["High"].fillna(bench["Close"]), Low=bench["Low"].fillna(bench["Close"]))
    raw = {k: data[k].reindex(idx) for k in ["High", "Low", "Close", "Adj Close", "Volume"]}
    cols = raw["Adj Close"].columns
    raw = {k: v.reindex(columns=cols) for k, v in raw.items()}

    # clean obvious data errors: a one-day move above +/-50% is treated as zero
    adj_f = raw["Adj Close"].where(raw["Adj Close"] > 0).ffill()
    ret = adj_f.pct_change(fill_method=None)
    bad = ret.abs() > 0.5
    if bad.values.sum():
        names = bad.sum()[bad.sum() > 0].sort_values(ascending=False)
        print(f"Data check: {int(bad.values.sum())} daily moves above 50% set to zero "
              f"({list(names.index[:8])})")
    jumps = adj_f.pct_change(fill_method=None).where(bad).stack().dropna()
    jumps.rename("one_day_move").to_csv("momentum_price_jumps.csv")
    mode = cfg.get("JUMP_CLEAN", "both")
    drop = bad if mode == "both" else (bad & (ret > 0) if mode == "up_only" else bad & False)
    ret = ret.mask(drop, 0.0)
    listed = adj_f.notna()
    p = (1 + ret.fillna(0)).cumprod().where(listed)          # clean price index

    f = {"idx": idx, "cols": cols, "ret": ret, "p": p}
    close = raw["Close"]
    f["close"] = close.ffill()
    f["history"] = raw["Adj Close"].notna().cumsum()
    f["fresh"] = raw["Adj Close"].notna().rolling(5, min_periods=1).max().astype(bool)
    traded = (close * raw["Volume"]) / 1e7
    f["tv_long"] = traded.rolling(126, min_periods=60).median()
    f["tv_short"] = traded.rolling(63, min_periods=40).median()

    def back(a, b=0):                       # return from a days ago to b days ago
        return p.shift(b) / p.shift(a) - 1

    f.update(r1=back(21), r6=back(126), r9=back(189), r12=back(252),
             r12_1=back(252, 21), r6_1=back(126, 21))
    for n, w in [("vol3", 63), ("vol6", 126), ("vol12", 252)]:
        f[n] = ret.rolling(w, min_periods=int(w * 0.8)).std() * np.sqrt(252)
    s50, s150, s200 = (p.rolling(w, min_periods=w).mean() for w in (50, 150, 200))
    def higher_tf(freq, span):
        per = idx.to_period(freq)
        ema = p.groupby(per).last().ewm(span=span, adjust=False, min_periods=span).mean().shift(1)
        return p > pd.DataFrame(ema.reindex(per).values, index=idx, columns=cols)

    trend = {"sma_d": p > s200,
             "ema_d": p > p.ewm(span=200, adjust=False, min_periods=200).mean(),
             "ema_w": higher_tf("W", 50),
             "ema_m": higher_tf("M", 10)}
    trend["ema_all"] = trend["ema_d"] & trend["ema_w"] & trend["ema_m"]
    f["trend"] = trend
    f["ma_ratio"] = s50 / p.rolling(252, min_periods=252).mean()   # 10-week / 52-week
    f["high_52w"] = p / p.rolling(252, min_periods=252).max()
    pos = (ret > 0).astype(float).shift(21).rolling(231).mean()
    neg = (ret < 0).astype(float).shift(21).rolling(231).mean()
    f["discrete"] = np.sign(f["r12_1"]) * (neg - pos)              # low = smooth path

    # circuit proxy: no range all day, or a 5/10/20% move that closed at the extreme
    rr = close.pct_change(fill_method=None).abs()
    at_band = ((rr - .05).abs() < .002) | ((rr - .10).abs() < .002) | ((rr - .20).abs() < .002)
    at_end = (close >= raw["High"] * 0.9995) | (close <= raw["Low"] * 1.0005)
    hit = ((raw["High"] == raw["Low"]) & (raw["Volume"] > 0)) | (at_band & at_end)
    f["circuits"] = hit.astype(float).rolling(63, min_periods=1).sum()

    # per-stock trend stack
    fac = (p / raw["Close"]).ffill()
    st = pd.DataFrame(False, index=idx, columns=cols)
    for c in cols:
        st[c] = supertrend_up(raw["High"][c] * fac[c], raw["Low"][c] * fac[c], p[c].where(raw["Close"][c].notna()), 10, 3)
    f["stack"] = (p > s50) & (s50 > s150) & (s150 > s200) & st

    # ---- benchmark, gold, gates ----
    bc = bench["Close"]
    b200 = bc.rolling(200).mean()
    f["bench"], f["b_r6"] = bc, bc / bc.shift(126) - 1
    br = bc.pct_change(fill_method=None)
    f["beta"] = f["ret"].rolling(252, min_periods=200).cov(br).div(br.rolling(252, min_periods=200).var(), axis=0)
    ma_ok = bc > b200
    abs_ok = (bc / bc.shift(252) - 1) > cfg["CASH_RATE"]
    week = pd.Series(idx, index=idx).groupby(idx.to_period("W")).last()
    wk = bench.groupby(idx.to_period("W")).agg({"High": "max", "Low": "min", "Close": "last"})
    stw = pd.Series(supertrend_up(wk["High"], wk["Low"], wk["Close"], *cfg["ST_WEEKLY"]).astype(float),
                    index=week.values).reindex(idx).ffill().fillna(0)
    st_d = supertrend_up(bench["High"], bench["Low"], bc, 10, 3)
    full = (bc > bc.rolling(50).mean()) & (bc.rolling(50).mean() > bc.rolling(150).mean()) \
           & (bc.rolling(150).mean() > b200) & st_d
    state, states = False, []
    for i in range(len(idx)):                    # enter on full stack, leave below 200 DMA
        if full.iat[i]:
            state = True
        elif bc.iat[i] < b200.iat[i]:
            state = False
        states.append(float(state))
    f["gates"] = {
        "none": pd.Series(1.0, index=idx),
        "ma200": ma_ok.astype(float),
        "ma100": (bc > bc.rolling(100).mean()).astype(float),
        "absolute": abs_ok.astype(float),
        "stepped": (ma_ok.astype(float) + abs_ok.astype(float)) / 2,
        "supertrend_w": stw,
        "trend_stack": pd.Series(states, index=idx),
    }

    gold = data["gold"].reindex(idx).ffill()
    g_ret = gold.pct_change(fill_method=None)
    g_ret = g_ret.mask(g_ret.abs() > 0.15, 0.0)
    gp = (1 + g_ret.fillna(0)).cumprod().where(gold.notna())
    f["gold"] = gp
    f["gold_ok"] = (gp / gp.shift(126) - 1) > ((1 + cfg["CASH_RATE"]) ** 0.5 - 1)

    nxt_w = pd.Series(idx.to_period("W"), index=idx)
    nxt_m = pd.Series(idx.to_period("M"), index=idx)
    f["week_end"] = (nxt_w != nxt_w.shift(-1))
    f["month_end"] = (nxt_m != nxt_m.shift(-1))

    f["sector"] = np.array([str(data["sector"].get(c, "NA")) for c in cols])
    f["members"] = data.get("members")
    return f

# ------------------------------------------------------------- selection ------
def relative_strength(f, cfg, i):
    """Stock return minus Nifty 500 return over RS_DAYS."""
    j = max(i - cfg["RS_DAYS"], 0)
    return (f["p"].iloc[i] / f["p"].iloc[j] - 1) - (f["bench"].iat[i] / f["bench"].iat[j] - 1)

def eligible(f, cfg, i):
    row = lambda k: f[k].iloc[i]
    ok = (row("history") >= 253) & row("fresh") & row("r12").notna()
    if f["members"] is not None:
        m = f["members"]
        past = m[m["date"] <= f["idx"][i]]
        now = past[past["date"] == past["date"].max()]["symbol"] if len(past) else []
        ok &= pd.Series(f["cols"].isin(now), index=f["cols"])
    tv = row("tv_long").where(ok)
    ok &= tv.rank(pct=True) > cfg["DROP_ILLIQUID_PCT"]
    ok &= tv.where(ok).rank(ascending=False) <= cfg["LIQUID_TOP"]
    ok &= (row("tv_short") >= cfg["MIN_TRADED_CR"]) & (row("close") >= cfg["MIN_PRICE"])
    ok &= row("vol12").where(ok).rank(pct=True) <= cfg["MAX_VOL_PCTILE"]
    ok &= row("circuits") <= cfg["MAX_CIRCUIT_DAYS"]
    if cfg["MAX_BETA"]:
        ok &= row("beta") <= cfg["MAX_BETA"]
    if cfg.get("HIGH_NEAR"):
        ok &= row("high_52w") >= 1 - cfg["HIGH_NEAR"]
    if cfg.get("MAX_PRICE"):
        ok &= row("close") <= cfg["MAX_PRICE"]
    if cfg["F_ABOVE_200"]:
        ok &= f["trend"][cfg["STOCK_TREND"]].iloc[i]
    if cfg["F_ABSOLUTE"]:
        ok &= row("r12") > cfg["CASH_RATE"]
    if cfg["F_REL_STRENGTH"]:
        ok &= relative_strength(f, cfg, i) > 0
    if cfg["F_TREND_STACK"]:
        ok &= row("stack")
    ok &= ~pd.Series(f["cols"].isin(cfg["EXCLUDE"]), index=f["cols"])
    return ok.fillna(False).astype(bool)

def scores(f, cfg, i, held=()):
    ok = eligible(f, cfg, i)
    if cfg["BUY_FILTERS_ONLY"] and len(held):
        loose = dict(cfg, LIQUID_TOP=10 ** 6, DROP_ILLIQUID_PCT=0.0, MIN_TRADED_CR=0.0,
                     MIN_PRICE=0.0, MAX_VOL_PCTILE=1.0, MAX_CIRCUIT_DAYS=63,
                     MAX_BETA=None, HIGH_NEAR=None, MAX_PRICE=None)
        if cfg["RS_BUY_ONLY"]:
            loose["F_REL_STRENGTH"] = False
        ok = ok | (eligible(f, loose, i) & pd.Series(f["cols"].isin(held), index=f["cols"]))
    if cfg["F_QUALITY_DROP"] and "q_roe" in f:
        qp = quality_percentile(f, i, ok)
        ok = ok & ~(qp < cfg["F_QUALITY_DROP"]).reindex(ok.index).fillna(False)
    g = lambda k: f[k].iloc[i][ok]
    pr = lambda s: s.rank(pct=True)
    kind = cfg["RANK"]
    if kind == "risk_adj_6_12":       # return DIVIDED BY volatility (not price / volatility)
        s = 0.5 * pr(g("r12_1") / g("vol12")) + 0.5 * pr(g("r6_1") / g("vol6"))
    elif kind == "nse_6_12":          # NSE momentum index score: 6m and 12m, no month skipped
        z = lambda x: (x - x.mean()) / x.std()
        a = (g("r12") / g("vol12")).replace([np.inf, -np.inf], np.nan)
        b = (g("r6") / g("vol12")).replace([np.inf, -np.inf], np.nan)
        s = 0.5 * z(a) + 0.5 * z(b)
    elif kind == "nse_mq":            # NSE momentum-quality index: 50% momentum percentile + 50% quality percentile
        if "q_roe" not in f:
            raise ValueError("RANK='nse_mq' needs fundamentals (FUND_SOURCE='web' or a history file)")
        z = lambda x: (x - x.mean()) / x.std()
        a = (g("r12") / g("vol12")).replace([np.inf, -np.inf], np.nan)
        b = (g("r6") / g("vol12")).replace([np.inf, -np.inf], np.nan)
        mom = 0.5 * z(a) + 0.5 * z(b)
        qp = quality_percentile(f, i, ok).reindex(mom.index)
        s = 0.5 * pr(mom.where(qp.notna())) + 0.5 * qp
    elif kind == "ret_12m":
        s = g("r12")
    elif kind == "ret_12_1":
        s = g("r12_1")
    elif kind == "ret_6m":
        s = g("r6")
    elif kind in ("ma_ratio", "high_52w"):
        s = g(kind)
    elif kind == "fip":               # strong 12-1 return that arrived smoothly
        s = 0.5 * pr(g("r12_1")) + 0.5 * pr(-g("discrete"))
    elif kind == "podcast":
        s = (g("r1") + g("r6") + g("r9")) / g("vol3")
    elif kind == "random":            # control: same rules, but the picks are random (see MODE="munger")
        base_ = (g("r12") / g("vol12")).replace([np.inf, -np.inf], np.nan).dropna()
        r_ = np.random.default_rng([cfg["RANDOM_SEED"], i // 63]).random(len(f["cols"]))   # reshuffled every ~quarter
        s = pd.Series(r_, index=f["cols"]).reindex(base_.index)
    else:
        raise ValueError("Unknown RANK: " + kind)
    return s.replace([np.inf, -np.inf], np.nan).dropna().sort_values(ascending=False, kind="stable")

def select(f, cfg, i, held):
    s = scores(f, cfg, i, held)
    rank = {c: k + 1 for k, c in enumerate(s.index)}
    pos = {c: j for j, c in enumerate(f["cols"])}
    picks, count = [], {}

    def add(c):
        sec = f["sector"][pos[c]]
        if sec != "NA" and count.get(sec, 0) >= cfg["SECTOR_CAP"]:
            return
        count[sec] = count.get(sec, 0) + 1
        picks.append(c)

    for c in sorted((h for h in held if rank.get(h, 10 ** 9) <= cfg["EXIT_RANK"]), key=rank.get):
        if len(picks) < cfg["N"]:
            add(c)
    for c in s.index:
        if len(picks) >= cfg["N"]:
            break
        if c not in picks:
            add(c)
    return picks, rank, s

def target_weights(f, cfg, i, picks):
    """Weights inside the stock sleeve. Unfilled slots stay in cash."""
    if not picks:
        return pd.Series(dtype=float)
    if cfg["WEIGHTING"] == "equal":
        return pd.Series(1.0 / cfg["N"], index=picks)
    iv = 1 / f["vol6"].iloc[i][picks].clip(lower=0.10)
    iv = iv.fillna(iv.median()).fillna(1.0)
    total = len(picks) / cfg["N"]
    w = iv / iv.sum() * total
    cap = max(cfg["STOCK_CAP"], 1.0 / cfg["N"])
    for _ in range(20):
        over = w > cap + 1e-12
        if not over.any():
            break
        spare = (w[over] - cap).sum()
        w[over] = cap
        under = w < cap - 1e-12
        if not under.any():
            break
        w[under] += spare * w[under] / w[under].sum()
    return w

# ------------------------------------------------------------- simulator ------
def bond_series(idx, cfg):
    """Corporate-bond fund stand-in. It earns BOND_RATE a year (after tax when APPLY_TAX, the same way the liquid fund
    is taxed) and can take one loss (BOND_SHOCK). There is no free long price history for such a fund, so this is an
    assumption, not data."""
    r = cfg["BOND_RATE"] * ((1 - cfg["SLAB"]) if cfg["APPLY_TAX"] else 1.0)
    d = np.full(len(idx), (1 + r) ** (1 / 252) - 1)
    d[0] = 0.0
    if cfg["BOND_SHOCK"]:
        when, loss = cfg["BOND_SHOCK"]
        k = idx.searchsorted(pd.Timestamp(when))
        if 0 < k < len(idx):
            d[k] += loss
    return np.cumprod(1 + d)

def simulate(f, cfg):
    idx, cols = f["idx"], f["cols"]
    n = len(cols)
    pos = {c: j for j, c in enumerate(cols)}
    price = f["p"].ffill().fillna(0).values
    gold = f["gold"].values
    bond = bond_series(idx, cfg)
    gate = f["gates"][cfg["GATE"]].values
    start = max(idx.searchsorted(pd.Timestamp(cfg["BACKTEST_START"])), 260)
    if start >= len(idx) - 30:
        raise RuntimeError("Not enough price history for the chosen start date.")
    daily_cash = (1 + cfg["CASH_RATE"]) ** (1 / 252) - 1

    units = np.zeros(n + 2)                 # slot n = gold, slot n+1 = corporate-bond fund
    cash = float(cfg["CAPITAL"])
    lots = [[] for _ in range(n + 2)]       # FIFO: [date, units, cost per unit]
    book = {"st": 0.0, "lt": 0.0, "gst": 0.0, "glt": 0.0}
    sleeve = pd.Series(dtype=float)         # weights inside the stock sleeve
    exposure, gold_w, bond_w = 0.0, 0.0, 0.0
    queue = []                              # (day the order is filled, target weights)
    equity, expo = [], []
    peak = np.zeros(n)                      # highest close since each holding was bought
    traded = tax_paid = cost_paid = 0.0
    trades = 0
    cyc, tlog = {}, []                      # one trade = a stock from first buy to full sale

    def px(i):
        g = gold[i] if np.isfinite(gold[i]) else 0.0
        return np.r_[price[i], g, bond[i]]

    def execute(i, tw):
        nonlocal cash, traded, cost_paid, trades
        prices = px(i)
        value = cash + units @ prices
        delta = np.where(prices > 0, tw * value - units * prices, 0.0)
        delta[np.abs(delta) < 0.0025 * value] = 0.0          # skip tiny adjustments
        delta = np.where((tw == 0) & (units > 0), -units * prices, delta)
        for j in np.where(delta < 0)[0]:                      # sells first
            q = min(-delta[j] / prices[j], units[j])
            amt = q * prices[j]
            cash += amt * (1 - cfg["COST"])
            cost_paid += amt * cfg["COST"]
            traded += amt
            trades += 1
            units[j] -= q
            if j < n and j in cyc:
                cyc[j]["got"] += amt * (1 - cfg["COST"])
            left = q
            while left > 1e-12 and lots[j]:
                d, u, c = lots[j][0]
                take = min(u, left)
                gain = take * (prices[j] * (1 - cfg["COST"]) - c)
                long_term = (idx[i] - d).days > 365
                key = ("glt" if long_term else "gst") if j == n else ("lt" if long_term else "st")
                book[key] += gain
                lots[j][0][1] -= take
                left -= take
                if lots[j][0][1] <= 1e-12:
                    lots[j].pop(0)
            if units[j] < 1e-9:
                units[j] = 0.0
                lots[j] = []
                if j < n and j in cyc:
                    c_ = cyc.pop(j)
                    tlog.append(dict(symbol=cols[j], entry=c_["entry"], exit=idx[i], spent=c_["spent"],
                                     got=c_["got"], open=False))
        buys = np.where(delta > 0)[0]
        need = delta[buys].sum() * (1 + cfg["COST"])
        scale = min(1.0, max(cash, 0) / need) if need > 0 else 0.0
        for j in buys:
            amt = delta[j] * scale
            if amt <= 0:
                continue
            q = amt / prices[j]
            units[j] += q
            cash -= amt * (1 + cfg["COST"])
            cost_paid += amt * cfg["COST"]
            trades += 1
            if j < n:
                cyc.setdefault(j, dict(entry=idx[i], spent=0.0, got=0.0))["spent"] += amt * (1 + cfg["COST"])
            if j != n + 1:                  # the bond stand-in accrues after tax, so no lots are kept for it
                lots[j].append([idx[i], q, prices[j] * (1 + cfg["COST"])])

    def pay_tax():
        nonlocal cash, tax_paid
        st, lt = book["st"], book["lt"]
        if st < 0:                     # short-term loss offsets long-term gain
            lt, st = lt + st, 0.0
        tax = max(st, 0) * cfg["STCG"] + max(lt - cfg["LTCG_FREE"], 0) * cfg["LTCG"]
        tax += max(book["gst"], 0) * cfg["SLAB"] + max(book["glt"], 0) * cfg["LTCG"]
        cash -= tax
        tax_paid += tax
        for k in book:
            book[k] = 0.0

    for i in range(start, len(idx)):
        if i > start:
            rate = daily_cash
            if cfg["APPLY_TAX"] and cash > 0:
                rate *= 1 - cfg["SLAB"]
            cash *= 1 + rate
            if cfg["APPLY_TAX"] and idx[i - 1].month == 3 and idx[i].month == 4:
                pay_tax()

        for due, tw_ in [q for q in queue if q[0] <= i]:      # signals from earlier days, filled now
            execute(i, tw_)
        queue = [q for q in queue if q[0] > i]

        peak = np.where(units[:n] > 0, np.maximum(peak, price[i]), 0.0)
        value = cash + units @ px(i)
        equity.append(value)
        expo.append((units[:n] @ price[i]) / value)

        month_end = bool(f["month_end"].iat[i]) or i == start
        week_end = bool(f["week_end"].iat[i])
        if cfg["GATE_CHECK"] == "M":
            week_end = False
        if not (month_end or week_end) or i == len(idx) - 1:
            continue

        level = float(gate[i])
        held = [cols[j] for j in np.where(units[:n] > 0)[0]]
        review = month_end and (idx[i].month in cfg["REVIEW_MONTHS"] or i == start)
        reselect = level > 0 and (review or not held)
        forced = False
        stopped = []
        if cfg["TRAIL_STOP"]:
            stopped = [c for c in held if price[i, pos[c]] < peak[pos[c]] * (1 - cfg["TRAIL_STOP"])]
        if reselect:
            picks, _, _ = select(f, cfg, i, [c for c in held if c not in stopped])
            ideal = target_weights(f, cfg, i, picks)
            if stopped:                          # its slot stays in cash until the next review
                picks = [c for c in picks if c not in stopped]
                ideal = ideal.drop(stopped, errors="ignore")
            full = idx[i].month in cfg["FULL_REWEIGHT_MONTHS"] or not held
            if full:
                sleeve = ideal
            else:       # keep winners' size; give freed money to the new names
                now = pd.Series({c: units[pos[c]] * price[i, pos[c]] for c in held}, dtype=float)
                now /= now.sum()
                drift = now * (sleeve.sum() or 1.0)
                keep = drift.reindex([c for c in picks if c in held]).dropna()
                new = ideal.reindex([c for c in picks if c not in held]).dropna()
                free = max(len(picks) / cfg["N"] - keep.sum(), 0)
                if len(new):
                    new = new / new.sum() * min(free, new.sum() * 1.5)
                sleeve = pd.concat([keep, new]).clip(upper=cfg["TRIM_CAP"])
        elif level == 0:
            sleeve = pd.Series(dtype=float)
        elif held:      # weekly check only: keep the same names, current proportions
            now = pd.Series({c: units[pos[c]] * price[i, pos[c]] for c in held}, dtype=float)
            sleeve = now / now.sum() * min(sleeve.sum() or 1.0, 1.0)
            if cfg["STOCK_EXIT_CHECK"] == "W" and cfg["F_ABOVE_200"]:
                up = f["trend"][cfg["STOCK_TREND"]].iloc[i]
                broken = [c for c in held if not up[c]]
                if broken:                       # money stays in the liquid fund until refilled
                    sleeve = sleeve.drop(broken)
                    forced = True
            if any(c in sleeve.index for c in stopped):
                sleeve = sleeve.drop(stopped, errors="ignore")
                forced = True

        new_exp = level
        if cfg["VOL_TARGET"] and new_exp > 0 and len(sleeve):
            js = [pos[c] for c in sleeve.index]
            hist = f["ret"].values[max(i - 125, 0):i + 1][:, js]
            basket = np.nan_to_num(hist) @ (sleeve.values / sleeve.sum())
            vol = basket.std() * np.sqrt(252)
            if vol > 0:
                new_exp *= min(1.0, cfg["VOL_TARGET"] / vol)

        if cfg["PARK"] is not None:
            wg, wb = cfg["PARK"]
            idle = 1 - new_exp
            new_gold = idle * wg if (not cfg["PARK_TREND"] or bool(f["gold_ok"].iat[i])) else 0.0
            new_bond = idle * wb
        else:
            share = {"none": 0.0, "half": 0.5, "full": 1.0}[cfg["GOLD_MODE"]]
            new_gold = (1 - new_exp) * share if bool(f["gold_ok"].iat[i]) else 0.0
            new_bond = 0.0

        changed = abs(new_exp - exposure) > 0.10 or (new_exp == 0) != (exposure == 0) \
            or (new_gold > 0) != (gold_w > 0) or (new_bond > 0) != (bond_w > 0)
        if forced and not changed:
            new_exp = exposure
        if reselect or changed or forced or (month_end and (abs(new_gold - gold_w) > 0.05
                                                            or abs(new_bond - bond_w) > 0.05)):
            exposure, gold_w, bond_w = new_exp, new_gold, new_bond
            tw = np.zeros(n + 2)
            for c, w in sleeve.items():
                tw[pos[c]] = w * exposure
            tw[n] = gold_w
            tw[n + 1] = bond_w
            queue.append((i + 1 + cfg["EXEC_DELAY"], tw))

    for j, c_ in cyc.items():              # still held on the last day: valued at the last close
        tlog.append(dict(symbol=cols[j], entry=c_["entry"], exit=idx[-1], spent=c_["spent"],
                         got=c_["got"] + units[j] * price[-1, j] * (1 - cfg["COST"]), open=True))
    eq = pd.Series(equity, index=idx[start:])
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    info = dict(turnover=traded / eq.mean() / years, exposure=float(np.mean(expo)),
                trades=trades, tax=tax_paid, cost=cost_paid,
                holdings=[cols[j] for j in np.where(units[:n] > 0)[0]], trade_log=tlog)
    return eq, info

# --------------------------------------------------------------- reports ------
def metrics(eq, cash_rate):
    eq = eq.dropna()
    r = eq.pct_change().dropna()
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    cagr = lambda s: (s.iloc[-1] / s.iloc[0]) ** (365.25 / max((s.index[-1] - s.index[0]).days, 1)) - 1
    dd = eq / eq.cummax() - 1
    longest, since = 0, eq.index[0]
    for d, v in dd.items():
        if v >= -1e-12:
            since = d
        longest = max(longest, (d - since).days)
    mid = len(eq) // 2
    vol = r.std() * np.sqrt(252)
    return {"CAGR %": 100 * cagr(eq), "Vol %": 100 * vol,
            "Sharpe": (r.mean() * 252 - cash_rate) / vol if vol > 0 else np.nan,
            "Max DD %": 100 * dd.min(), "Longest under water (yrs)": longest / 365.25,
            "Last 2 yrs %": 100 * (eq.iloc[-1] / eq.loc[:eq.index[-1] - pd.DateOffset(years=2)].iloc[-1] - 1),
            "Below peak now %": 100 * dd.iloc[-1],
            "CAGR 1st half %": 100 * cagr(eq.iloc[:mid]), "CAGR 2nd half %": 100 * cagr(eq.iloc[mid:]),
            "Rs 1 became": eq.iloc[-1] / eq.iloc[0]}

def universe_equal_weight(f, cfg, start_date):
    """All liquid stocks, equal weight, monthly, no costs. Same survivorship bias."""
    base = dict(cfg, F_ABOVE_200=False, F_ABSOLUTE=False, F_REL_STRENGTH=False,
                F_TREND_STACK=False, MAX_VOL_PCTILE=1.0)
    idx = f["idx"]
    first = idx.searchsorted(start_date)
    out = pd.Series(0.0, index=idx[first:])
    members = None
    for i in range(first, len(idx)):
        if i > first and members is not None and members.any():
            out.iat[i - first] = np.nanmean(f["ret"].values[i, members])
        if i == first or f["month_end"].iat[i]:
            members = eligible(f, base, i).values
    return (1 + out.fillna(0)).cumprod()

VARIANTS = [
    ("PLAN (settings above)", {}),
    ("15 stocks (v3 setting)", dict(N=15, EXIT_RANK=30, SECTOR_CAP=4)),
    ("Exit rank 30 (not 20)", dict(EXIT_RANK=30)),
    ("4 per industry (not 3)", dict(SECTOR_CAP=4)),
    ("Old v2 score (skips latest month)", dict(RANK="risk_adj_6_12")),
    # pre-registered 8 Dec 2026: the ONLY candidate is 15%. 25% and 10% are neighbours to
    # show the result is not a lucky cut-off; they cannot be adopted on their own.
    ("Buy only within 15% of 52w high", dict(HIGH_NEAR=0.15)),
    ("  neighbour: within 25%", dict(HIGH_NEAR=0.25)),
    ("  neighbour: within 10%", dict(HIGH_NEAR=0.10)),
]
# added only when fundamentals are loaded:
QUALITY_VARIANTS = [
    ("Momentum + quality 50/50 (NSE MQ style)", dict(RANK="nse_mq")),
    ("Drop worst 30% on quality", dict(F_QUALITY_DROP=0.30)),
]

def blend(eq, share, cfg):
    """Put only `share` of the money in a strategy, the rest in the liquid fund."""
    cash = cfg["CASH_RATE"] / 252 * ((1 - cfg["SLAB"]) if cfg["APPLY_TAX"] else 1.0)
    return (1 + share * eq.pct_change().fillna(0) + (1 - share) * cash).cumprod()

def against_investing_less(curves, names, cfg):
    """For each change: its return minus the return of the plain plan scaled to the SAME worst fall."""
    plan = curves["PLAN (settings above)"]
    line = [metrics(blend(plan, a, cfg), cfg["CASH_RATE"]) for a in np.linspace(0.2, 1.0, 81)]
    fall = np.array([-m["Max DD %"] for m in line])
    ret = np.array([m["CAGR %"] for m in line])
    order = np.argsort(fall)
    out = {}
    for name in names:
        m = metrics(curves[name], cfg["CASH_RATE"])
        d = -m["Max DD %"]
        out[name] = {"CAGR %": m["CAGR %"], "Worst fall %": m["Max DD %"],
                     "Beats investing less by": m["CAGR %"] - np.interp(d, fall[order], ret[order])
                     if fall.min() <= d <= fall.max() else np.nan}
    return pd.DataFrame(out).T

def worst_falls(eq, k=3):
    dd = eq / eq.cummax() - 1
    group = (dd == 0).cumsum()
    rows = []
    for _, g in dd.groupby(group):
        if g.min() < 0:
            rows.append({"fall %": 100 * g.min(), "peak": g.index[0].date(),
                         "bottom": g.idxmin().date()})
    return pd.DataFrame(sorted(rows, key=lambda r: r["fall %"])[:k])

def run(data, cfg=CFG, show=True, fund=None):
    f = prepare(data, cfg)
    if fund:
        attach_quality(f, fund, cfg)
    results, curves = {}, {}
    variants = list(VARIANTS) + (QUALITY_VARIANTS if "q_roe" in f else [])
    if not cfg["RUN_VARIANTS"]:
        variants = variants[:1]
    for name, change in variants:
        c = dict(cfg, **change)
        eq, info = simulate(f, c)
        results[name] = dict(metrics(eq, cfg["CASH_RATE"]), **{
            "Turnover x/yr": info["turnover"], "Avg in stocks %": 100 * info["exposure"]})
        curves[name] = eq
        if name.startswith("PLAN"):
            plan_info = info
            f["_plan_info"] = info
        print("done:", name)
    start = curves["PLAN (settings above)"].index[0]
    pre, _ = simulate(f, dict(cfg, APPLY_TAX=False))
    extra = {"PLAN before tax": pre,
             "Nifty 500 (price index)": f["bench"].loc[start:],
             "Universe equal weight (bias check)": universe_equal_weight(f, cfg, start)}
    for name, s in extra.items():
        results[name] = metrics(s, cfg["CASH_RATE"])
        curves[name] = s
    table = pd.DataFrame(results).T

    plan = curves["PLAN (settings above)"]
    yearly = pd.DataFrame({k: curves[k] for k in
                           ["PLAN (settings above)", "Nifty 500 (price index)",
                            "Universe equal weight (bias check)"]})
    yr = yearly.groupby(yearly.index.year).last()
    yr = (yr / yr.shift(1).fillna(yearly.iloc[0]) - 1) * 100

    # latest signal
    i = len(f["idx"]) - 1
    picks, rank, s = select(f, cfg, i, [])
    w = target_weights(f, cfg, i, picks)
    signal = pd.DataFrame({
        "rank": [rank[c] for c in picks],
        "industry": [data["sector"].get(c, "NA") for c in picks],
        "price": [round(float(f["close"][c].iat[i]), 1) for c in picks],
        "12-1 return %": [round(100 * f["r12_1"][c].iat[i], 1) for c in picks],
        "ahead of Nifty 500 by %": [round(100 * relative_strength(f, cfg, i)[c], 1) for c in picks],
        "volatility %": [round(100 * f["vol6"][c].iat[i], 1) for c in picks],
        "weight in stock part %": [round(100 * w[c], 1) for c in picks]}, index=picks)
    level = float(f["gates"][cfg["GATE"]].iat[i])
    buffer_list = list(s.index[:cfg["EXIT_RANK"]])

    if show:
        pd.set_option("display.width", 250)
        print("\n=== RESULTS", plan.index[0].date(), "to", plan.index[-1].date(), "===")
        print("Variants are after costs" + (" and estimated tax" if cfg["APPLY_TAX"] else ""))
        print(table.round(2).to_string(na_rep="-"))
        names = [v[0] for v in variants]
        print("\n=== DRAWDOWN CHECK ===")
        print("'Beats investing less by' = extra yearly return over simply putting less money in the")
        print("plain plan to get the same worst fall. Zero or below means the change is not worth it.")
        print(against_investing_less(curves, names, cfg).round(2).to_string(na_rep="-"))
        print_verdicts(table, names, curves, cfg)
        if "q_roe" in f:
            quality_common_period(f, curves, cfg, names)
        for share in (0.75, 0.5):
            m = metrics(blend(plan, share, cfg), cfg["CASH_RATE"])
            print(f"Plain plan with {share:.0%} of money, rest liquid fund: "
                  f"{m['CAGR %']:.2f}% a year, worst fall {m['Max DD %']:.1f}%")
        print("\nPLAN's three worst falls:")
        print(worst_falls(plan).round(1).to_string(index=False))
        print("\n=== CALENDAR YEARS (%) ===")
        print(yr.round(1).to_string())
        all_years = pd.DataFrame(curves)
        ay = all_years.groupby(all_years.index.year).last()
        ay = (ay / ay.shift(1).fillna(all_years.iloc[0]) - 1) * 100
        print("\n=== LAST 3 YEARS, EVERY VARIANT (%) ===")
        print(ay.tail(3).T.round(1).to_string())
        print(f"\nPLAN: tax paid Rs {plan_info['tax']:,.0f}, costs Rs {plan_info['cost']:,.0f}, "
              f"{plan_info['trades']} trades on Rs {cfg['CAPITAL']:,} start")

        fig, ax = plt.subplots(2, 1, figsize=(13, 9), sharex=True, height_ratios=[2, 1])
        for name, style in [("PLAN (settings above)", "-"), ("Gate: always invested", "-"),
                            ("Nifty 500 (price index)", "--"),
                            ("Universe equal weight (bias check)", ":")]:
            if name in curves:
                s_ = curves[name] / curves[name].iloc[0]
                ax[0].plot(s_, style, label=name)
                ax[1].plot((s_ / s_.cummax() - 1) * 100, style)
        ax[0].set_yscale("log")
        ax[0].set_title("Growth of Rs 1 (log scale)")
        ax[0].legend()
        ax[1].set_title("Fall from peak (%)")
        for a in ax:
            a.grid(alpha=0.3)
        plt.tight_layout()
        plt.show()

        print(f"\n=== SIGNAL AS OF {f['idx'][i].date()} ===")
        print(f"Market gate '{cfg['GATE']}': hold {level:.0%} in stocks (before volatility target)")
        if len(picks) and cfg["VOL_TARGET"]:
            js = [list(f["cols"]).index(c) for c in picks]
            basket = np.nan_to_num(f["ret"].values[-126:][:, js]) @ (w.values / w.sum())
            vol = basket.std() * np.sqrt(252)
            scale = min(1.0, cfg["VOL_TARGET"] / vol) if vol > 0 else 1.0
            print(f"List volatility {vol:.0%}. TOTAL TO HOLD IN STOCKS: {level * scale:.0%}, rest in a liquid fund")
            signal["% of total money"] = (w * level * scale * 100).round(1).values
        print(signal.to_string() if len(signal) else "No stock passes the filters.")
        print(f"\nIf you already hold a stock, keep it while it is in the top {cfg['EXIT_RANK']}:")
        print(", ".join(buffer_list))
        print("\nCheck ASM/GSM, promoter pledge and results on NSE before buying.")

    table.to_csv("momentum_results.csv")
    signal.to_csv("momentum_signal.csv")
    pd.DataFrame(curves).to_csv("momentum_equity_curves.csv")
    return table, curves, signal, f


# =============================================================================
# v4 PART A: trade statistics, pass/fail marks, bootstrap Monte Carlo
# =============================================================================
def print_verdicts(table, names, curves, cfg):
    """Pre-set pass marks (set before the tests, so the answer is not picked after seeing results)."""
    plan = "PLAN (settings above)"
    ail = against_investing_less(curves, names, cfg)
    p = table.loc[plan]
    rows = []
    for n in names:
        if n == plan:
            continue
        v = table.loc[n]
        d_cagr = v["CAGR %"] - p["CAGR %"]
        d_dd = v["Max DD %"] - p["Max DD %"]               # positive = smaller worst fall
        halves = (v["CAGR 1st half %"] > p["CAGR 1st half %"]) and (v["CAGR 2nd half %"] > p["CAGR 2nd half %"])
        beats = ail.loc[n, "Beats investing less by"]
        ret_pass = d_cagr >= 1.0 and halves and d_dd >= -2.0
        dd_pass = d_dd >= 3.0 and (beats >= 1.0 if pd.notna(beats) else False) and halves
        rows.append({"change": n, "CAGR diff": round(d_cagr, 2), "worst fall diff": round(d_dd, 2),
                     "better in both halves": halves,
                     "RETURN mark": "PASS" if ret_pass else "no", "DRAWDOWN mark": "PASS" if dd_pass else "no"})
    if rows:
        print("\n=== PASS MARKS (set in advance) ===")
        print("RETURN: at least +1 point a year, better in both halves, worst fall no more than 2 points deeper.")
        print("DRAWDOWN: worst fall at least 3 points smaller, 'beats investing less' at least +1, better in both halves.")
        print(pd.DataFrame(rows).set_index("change").to_string())
        print("Note: each extra variant tried makes a lucky result more likely. Treat one PASS as a lead, not proof.")

def quality_common_period(f, curves, cfg, names):
    """Screener keeps only about 12 years, so quality scores exist only from about 2018. Before that the
    quality variants hold little or nothing, which makes the full-period comparison unfair. This compares
    every variant only from the first date with enough quality data."""
    have = f["q_epsvar"].notna().sum(axis=1)
    ok = have[have >= 0.25 * len(f["cols"])]
    if ok.empty:
        print("\nQuality data is too thin for a fair comparison.")
        return
    d0 = ok.index[0]
    keep = [n for n in names if n.startswith("PLAN") or "quality" in n.lower()]
    cur = {n: curves[n].loc[d0:] for n in keep}
    cur["PLAN (settings above)"] = curves["PLAN (settings above)"].loc[d0:]
    tab = pd.DataFrame({n: metrics(c, cfg["CASH_RATE"]) for n, c in cur.items()}).T
    print(f"\n=== QUALITY TESTS, FAIR COMPARISON (only from {d0.date()}, when {int(have.loc[d0])} stocks have quality data) ===")
    print(tab[["CAGR %", "Max DD %", "Sharpe", "CAGR 1st half %", "CAGR 2nd half %"]].round(2).to_string())
    print_verdicts(tab, list(cur), cur, cfg)

def _streaks(wins):
    bw = bl = cw = cl = 0
    for w in wins:
        if w:
            cw, cl = cw + 1, 0
        else:
            cl, cw = cl + 1, 0
        bw, bl = max(bw, cw), max(bl, cl)
    return bw, bl

def trade_frame(tlog, cfg):
    t = pd.DataFrame(tlog)
    if t.empty:
        return t
    scale = cfg["ACCOUNT"] / cfg["CAPITAL"]
    t["pnl_rs"] = (t["got"] - t["spent"]) * scale
    t["ret_pct"] = (t["got"] / t["spent"] - 1) * 100
    t["days"] = (t["exit"] - t["entry"]).dt.days
    return t.sort_values("exit")

def performance_report(eq, tlog, cfg, label="PLAN"):
    scale = cfg["ACCOUNT"] / cfg["CAPITAL"]
    t = trade_frame(tlog, cfg)
    closed = t[~t["open"]] if len(t) else t
    still = t[t["open"]] if len(t) else t
    wins = closed[closed["pnl_rs"] > 0] if len(closed) else closed
    loss = closed[closed["pnl_rs"] <= 0] if len(closed) else closed
    m = metrics(eq, cfg["CASH_RATE"])
    dd = eq / eq.cummax() - 1
    trough = dd.idxmin()
    peak = eq.loc[:trough].idxmax()
    after = eq.loc[trough:]
    back = after[after >= eq.loc[peak]]
    recovered = back.index[0] if len(back) else None
    total = (eq.iloc[-1] - eq.iloc[0]) * scale

    out = {}
    out["Period"] = f"{eq.index[0].date()} to {eq.index[-1].date()} ({(eq.index[-1]-eq.index[0]).days/365.25:.1f} years)"
    out["Start / end value (Rs)"] = f"{cfg['ACCOUNT']:,.0f} -> {eq.iloc[-1] / eq.iloc[0] * cfg['ACCOUNT']:,.0f}"
    out["Total P&L (Rs)"] = f"{total:,.0f}  ({100 * (eq.iloc[-1] / eq.iloc[0] - 1):,.0f}%, {m['CAGR %']:.1f}% a year, after costs and tax)"
    if len(closed):
        wr = len(wins) / len(closed)
        aw = wins["pnl_rs"].mean() if len(wins) else 0.0
        al = loss["pnl_rs"].mean() if len(loss) else 0.0
        aw_p = wins["ret_pct"].mean() if len(wins) else 0.0
        al_p = loss["ret_pct"].mean() if len(loss) else 0.0
        sw, sl = _streaks((closed["pnl_rs"] > 0).tolist())
        out["Total trades (closed)"] = f"{len(closed)}  (+{len(still)} still open)"
        out["Win rate"] = f"{100 * wr:.1f}%"
        out["Median trade P&L"] = f"Rs {closed['pnl_rs'].median():,.0f}  ({closed['ret_pct'].median():.1f}%)"
        out["Average win"] = f"Rs {aw:,.0f}  ({aw_p:.1f}%)"
        out["Average loss"] = f"Rs {al:,.0f}  ({al_p:.1f}%)"
        out["Largest win"] = f"Rs {closed['pnl_rs'].max():,.0f}  ({closed.loc[closed['pnl_rs'].idxmax(), 'symbol']}, {closed['ret_pct'].max():.1f}%)"
        out["Largest loss"] = f"Rs {closed['pnl_rs'].min():,.0f}  ({closed.loc[closed['pnl_rs'].idxmin(), 'symbol']}, {closed['ret_pct'].min():.1f}%)"
        out["Expectancy per trade"] = f"Rs {wr * aw + (1 - wr) * al:,.0f}  ({wr * aw_p + (1 - wr) * al_p:.2f}% of the amount put in)"
        out["Payoff ratio (avg win / avg loss)"] = f"{abs(aw / al):.2f}" if al else "n/a"
        out["Winning streak / losing streak"] = f"{sw} trades / {sl} trades"
        out["Average holding days (wins / losses)"] = f"{wins['days'].mean():.0f} / {loss['days'].mean() if len(loss) else float('nan'):.0f}"
    out["Sharpe ratio (vs liquid fund)"] = f"{m['Sharpe']:.2f}"
    out["Max drawdown"] = f"{100 * dd.min():.1f}%  (Rs {(eq.loc[peak] - eq.loc[trough]) * scale:,.0f})"
    out["Max DD start (peak) / end (bottom)"] = f"{peak.date()} / {trough.date()}"
    out["Duration of max DD"] = (f"{(trough - peak).days} days down; "
                                + (f"recovered {recovered.date()} ({(recovered - peak).days} days from peak)"
                                   if recovered is not None else f"NOT recovered yet ({(eq.index[-1] - peak).days} days from peak)"))
    out["Longest time below a peak (years)"] = f"{m['Longest under water (yrs)']:.1f}"
    print(f"\n=== {label}: KEY NUMBERS (Rs figures scaled to your Rs {cfg['ACCOUNT']:,.0f}) ===")
    print("Trade = one stock from first buy to full sale, after costs, before tax. Total P&L is after tax.")
    for k_, v_ in out.items():
        print(f"{k_:<40}{v_}")

    yr = eq.groupby(eq.index.year).last()
    prev = yr.shift(1).fillna(eq.iloc[0])
    ytab = pd.DataFrame({"P&L Rs": ((yr - prev) * scale).round(0), "Return %": ((yr / prev - 1) * 100).round(1)})
    if len(closed):
        ytab["Trades closed"] = closed.groupby(closed["exit"].dt.year).size().reindex(ytab.index).fillna(0).astype(int)
        ytab["Win rate %"] = (closed.groupby(closed["exit"].dt.year)["pnl_rs"].apply(lambda s: 100 * (s > 0).mean())
                              .reindex(ytab.index).round(0))
    print("\n=== YEAR-WISE P&L ===")
    print(ytab.to_string(na_rep="-"))

    mo = eq.groupby([eq.index.year, eq.index.month]).last()
    mprev = mo.shift(1).fillna(eq.iloc[0])
    mpct = (mo / mprev - 1) * 100
    mrs = (mo - mprev) * scale
    names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    for title, ser, nd in [("MONTH-WISE RETURN (%)", mpct, 1), ("MONTH-WISE P&L (Rs)", mrs, 0)]:
        piv = ser.unstack(level=1).reindex(columns=range(1, 13))
        piv.columns = names
        piv["Year"] = ser.groupby(level=0).sum() if nd == 0 else ((yr / prev - 1) * 100)
        print(f"\n=== {title} ===")
        print(piv.round(nd).to_string(na_rep="-"))
    if len(t):
        t.assign(entry=t["entry"].dt.date, exit=t["exit"].dt.date).drop(columns=["spent", "got"]).to_csv("momentum_trades.csv", index=False)
    mpct.to_csv("momentum_monthly_returns.csv")
    return t

def _stationary_indices(T, n_days, n_paths, mean_block, rng):
    """Stationary bootstrap: blocks of random length (mean mean_block) of consecutive days."""
    new = rng.random((n_paths, n_days)) < 1.0 / mean_block
    new[:, 0] = True
    starts = rng.integers(0, T, (n_paths, n_days))
    idx = np.empty((n_paths, n_days), dtype=np.int32)
    idx[:, 0] = starts[:, 0]
    for t in range(1, n_days):
        idx[:, t] = np.where(new[:, t], starts[:, t], (idx[:, t - 1] + 1) % T)
    return idx

def _path_stats(daily, years):
    cum = np.cumprod(1 + daily, axis=1)
    final = cum[:, -1]
    peak = np.maximum.accumulate(np.concatenate([np.ones((len(cum), 1)), cum], axis=1), axis=1)[:, 1:]
    maxdd = (cum / peak - 1).min(axis=1)
    return cum, final, final ** (1 / years) - 1, maxdd

def bootstrap_report(plan, bench, tlog, cfg, show=True):
    """Resamples the plan's own daily returns in blocks (keeps volatility clustering) to show the RANGE of outcomes."""
    rng = np.random.default_rng(cfg["SEED"])
    df = pd.concat([plan.pct_change(), bench.reindex(plan.index).pct_change()], axis=1).dropna()
    df.columns = ["plan", "bench"]
    T, years = len(df), cfg["MC_YEARS"]
    n_days = int(round(252 * years))
    idx = _stationary_indices(T, n_days, cfg["MC_PATHS"], cfg["MC_BLOCK"], rng)
    rp, rb = df["plan"].values[idx], df["bench"].values[idx]
    cash_total = (1 + cfg["CASH_RATE"] * (1 - (cfg["SLAB"] if cfg["APPLY_TAX"] else 0))) ** years
    acct = cfg["ACCOUNT"]
    result = {}
    print(f"\n=== MONTE CARLO (bootstrap): {cfg['MC_PATHS']:,} paths of {years} years, blocks of ~{cfg['MC_BLOCK']} days ===")
    print(f"Resampled from {T:,} daily returns of the PLAN ({df.index[0].date()} to {df.index[-1].date()}).")
    print("The history is survivorship-biased, so the 'haircut' case removes part of the yearly return as a stress.")
    _, bfinal, bcagr, bdd = _path_stats(rb, years)
    for label, cut in [("As backtested", 0.0), (f"With {cfg['MC_HAIRCUT']:.0%} a year haircut", cfg["MC_HAIRCUT"])]:
        cum, final, cagr, maxdd = _path_stats(rp - cut / 252.0, years)
        q = lambda a: np.percentile(a, [5, 25, 50, 75, 95])
        tab = pd.DataFrame({
            "5% (bad)": [q(cagr)[0] * 100, q(final)[0] * acct, q(maxdd)[0] * 100],
            "25%": [q(cagr)[1] * 100, q(final)[1] * acct, q(maxdd)[1] * 100],
            "50% (middle)": [q(cagr)[2] * 100, q(final)[2] * acct, q(maxdd)[2] * 100],
            "75%": [q(cagr)[3] * 100, q(final)[3] * acct, q(maxdd)[3] * 100],
            "95% (good)": [q(cagr)[4] * 100, q(final)[4] * acct, q(maxdd)[4] * 100]},
            index=["Yearly return %", f"Value after {years}y (Rs)", "Worst fall %"])
        stats = {"Chance of ending below your start money": 100 * np.mean(final < 1.0),
                 "Chance of losing more than 20% at some point": 100 * np.mean(maxdd < -0.20),
                 "Chance of a fall worse than 30%": 100 * np.mean(maxdd < -0.30),
                 "Chance of beating a liquid fund": 100 * np.mean(final > cash_total),
                 "Chance of beating the Nifty 500 (price index)": 100 * np.mean(final > bfinal)}
        print(f"\n--- {label} ---")
        print(tab.round(1).to_string())
        for k, v in stats.items():
            print(f"{k}: {v:.0f}%")
        result[label] = (tab, stats, cum)
    print(f"\nNifty 500 price index over the same resampled days: middle {np.median(bcagr)*100:.1f}% a year, "
          f"typical worst fall {np.median(bdd)*100:.0f}% (no dividends included).")

    closed = trade_frame(tlog, cfg)
    closed = closed[~closed["open"]] if len(closed) else closed
    if len(closed) >= 20:
        r = closed["ret_pct"].values
        B = 5000
        draw = rng.choice(r, size=(B, len(r)), replace=True)
        wr = (draw > 0).mean(axis=1) * 100
        mean = draw.mean(axis=1)
        gp = np.where(draw > 0, draw, 0).sum(axis=1)
        gl = -np.where(draw < 0, draw, 0).sum(axis=1)
        pf = gp / np.where(gl == 0, np.nan, gl)
        ci = lambda a: f"{np.nanpercentile(a, 5):.2f} to {np.nanpercentile(a, 95):.2f}"
        print(f"\n=== HOW SURE ARE THE TRADE STATISTICS? (bootstrap of {len(r)} closed trades, 90% range) ===")
        print(f"Win rate %: {ci(wr)}   (measured {100 * (r > 0).mean():.1f})")
        print(f"Average return per trade %: {ci(mean)}   (measured {r.mean():.2f})")
        print(f"Profit factor (total wins / total losses): {ci(pf)}   (measured {gp.mean() / gl.mean():.2f})")
        print(f"Chance the true average trade is negative: {100 * np.mean(mean < 0):.1f}%")
    if show:
        fig, ax = plt.subplots(1, 3, figsize=(16, 4.5))
        for label, ls in zip(result, ["-", "--"]):
            cum = result[label][2]
            xs = np.arange(cum.shape[1]) / 252
            for qq, a in [(5, .5), (50, 1.0), (95, .5)]:
                ax[0].plot(xs, np.percentile(cum, qq, axis=0) * acct, ls, color="C0" if ls == "-" else "C3", alpha=a,
                           label=f"{label}, {qq}%" if qq == 50 else None)
        ax[0].set_title(f"Rs {acct:,} over {years} years: 5% / 50% / 95% lines")
        ax[0].set_xlabel("years")
        ax[0].legend()
        for (label, (tab, stats, cum)), c in zip(result.items(), ["C0", "C3"]):
            final = cum[:, -1]
            ax[1].hist((final ** (1 / years) - 1) * 100, bins=60, alpha=.5, color=c, label=label)
            ddp = (cum / np.maximum.accumulate(cum, axis=1) - 1).min(axis=1) * 100
            ax[2].hist(ddp, bins=60, alpha=.5, color=c, label=label)
        ax[1].set_title("Yearly return %"); ax[2].set_title("Worst fall %")
        ax[1].legend()
        for a in ax:
            a.grid(alpha=.3)
        plt.tight_layout()
        plt.show()
    return result

def small_account_check(f, cfg):
    """Fixed brokerage / DP fees weigh more on Rs 5k positions than on Rs 1 lakh positions."""
    print("\n=== SMALL ACCOUNT CHECK: what if real costs per side are higher than the 0.2% assumed? ===")
    print(f"With {cfg['N']} stocks a Rs {cfg['ACCOUNT']:,} account holds about Rs {cfg['ACCOUNT'] / cfg['N']:,.0f} per stock, "
          "so a flat Rs 20 order fee is about 0.4% each way, and a depository fee of about Rs 15 per sale adds ~0.3%.")
    rows = {}
    for cost in (cfg["COST"],) + tuple(cfg["SMALL_ACCOUNT_COSTS"]):
        eq, info = simulate(f, dict(cfg, COST=cost))
        m = metrics(eq, cfg["CASH_RATE"])
        rows[f"{cost:.1%} per side"] = {"CAGR %": m["CAGR %"], "Max DD %": m["Max DD %"], "Sharpe": m["Sharpe"],
                                         "Costs paid Rs (at your size)": info["cost"] * cfg["ACCOUNT"] / cfg["CAPITAL"]}
    print(pd.DataFrame(rows).T.round(2).to_string())

# =============================================================================
# v4 PART B: fundamentals from Screener (ROE, debt/equity, EPS variability, promoter pledge)
# =============================================================================
# Screener is read page by page (polite pause, saved to FUND_CACHE, resumes where it stopped).
# Check Screener's terms of use before bulk use. Run screener_selftest("DIVISLAB") first: it prints what the
# parser found, so a change on the website is caught before anything is trusted. If the web read fails,
# use FUND_SOURCE="csv" with a Screener screen export that has: NSE code, Return on equity, Debt to equity,
# Pledged percentage.
import re, time

_UA = {"User-Agent": "Mozilla/5.0 (personal research script)"}

def _num(x):
    t = str(x).replace(",", "").replace("%", "").replace("₹", "").replace("Cr.", "").strip()
    try:
        return float(t)
    except ValueError:
        return np.nan

def _clean_label(x):
    return re.sub(r"\s+", " ", str(x)).strip().rstrip("+").strip().lower()

def _section_rows(soup, sec_id):
    sec = soup.find("section", id=sec_id)
    tb = sec.find("table") if sec else None
    if tb is None:
        return None, {}
    head = tb.find("thead")
    heads = [th.get_text(strip=True) for th in head.find_all("th")][1:] if head else []
    body = tb.find("tbody") or tb
    rows = {}
    for tr in body.find_all("tr"):
        tds = tr.find_all(["td", "th"])
        if len(tds) >= 2:
            rows[_clean_label(tds[0].get_text(" ", strip=True))] = [_num(td.get_text(strip=True)) for td in tds[1:]]
    return heads, rows

def _find_row(rows, *prefixes):
    for k in rows:
        if any(k.startswith(p) for p in prefixes):
            return rows[k]
    return None

def parse_screener_html(html):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    out = {"name": (soup.find("h1").get_text(strip=True) if soup.find("h1") else None), "ratios": {}, "annual": None,
           "problem": None}
    for li in soup.select("#top-ratios li"):
        nm, val = li.find("span", class_="name"), li.find("span", class_="number")
        if nm is not None and val is not None:
            out["ratios"][_clean_label(nm.get_text())] = _num(val.get_text())
    ph, pr = _section_rows(soup, "profit-loss")
    bh, br = _section_rows(soup, "balance-sheet")
    sh, sr = _section_rows(soup, "shareholding")
    prom = _find_row(sr, "promoters")
    if prom:
        vals = [v for v in prom if pd.notna(v)]
        out["promoter"] = vals[-1] if vals else np.nan
    pnl = {"net_profit": _find_row(pr, "net profit"), "eps": _find_row(pr, "eps in rs", "eps")}
    bs = {"equity_capital": _find_row(br, "equity capital"), "reserves": _find_row(br, "reserves"),
          "borrowings": _find_row(br, "borrowing")}
    if any(v is None for v in pnl.values()) or any(v is None for v in bs.values()):
        out["problem"] = ("rows not found. P&L rows seen: %s | balance sheet rows seen: %s"
                          % (list(pr)[:15], list(br)[:15]))
        return out

    def frame(heads, rows_by_name):
        dates = pd.to_datetime(pd.Series(heads), format="%b %Y", errors="coerce")
        d = pd.DataFrame({k: pd.Series(v[:len(heads)]) for k, v in rows_by_name.items()})
        d.index = dates + pd.offsets.MonthEnd(0)
        return d[d.index.notna()]
    a = frame(ph, pnl).join(frame(bh, bs), how="inner")
    out["annual"] = a[~a.index.duplicated(keep="last")].sort_index()
    return out

def fetch_screener(sym, cfg=None, getter=None, sleeper=time.sleep):
    import requests, urllib.parse
    get = getter or requests.get
    q = urllib.parse.quote(sym, safe="")
    last = None
    for suffix in ("/consolidated/", "/"):
        url = f"https://www.screener.in/company/{q}{suffix}"
        for attempt in range(4):
            r = get(url, headers=_UA, timeout=30)
            if r.status_code == 429:
                sleeper(10 * (attempt + 1))
                continue
            break
        if r.status_code == 404:
            continue
        if "login" in str(getattr(r, "url", "")).lower() and "company" not in str(getattr(r, "url", "")).lower():
            raise RuntimeError("Screener asked for a login")
        r.raise_for_status()
        last = parse_screener_html(r.text)
        last["url"] = url
        if last["annual"] is not None and len(last["annual"]) >= 3:
            return last
    return last

def load_screener_csv(path):
    df = pd.read_excel(path) if str(path).lower().endswith(("xls", "xlsx")) else pd.read_csv(path)
    low = {c: str(c).lower() for c in df.columns}
    pick = lambda *keys: next((c for c, l in low.items() if any(k in l for k in keys)), None)
    sc, rc, dc, pc = pick("nse code", "symbol", "ticker"), pick("return on equity", "roe"), \
        pick("debt to equity", "debt / equity"), pick("pledged")
    if sc is None:
        raise ValueError(f"No NSE code / symbol column in {list(df.columns)}")
    out = {}
    for _, r in df.iterrows():
        s = str(r[sc]).strip().upper()
        out[s] = {"name": s, "annual": None, "problem": None,
                  "ratios": {"roe": _num(r[rc]) if rc else np.nan, "debt to equity": _num(r[dc]) if dc else np.nan,
                             "pledged percentage": _num(r[pc]) if pc else np.nan}}
    return out

def load_fundamentals(symbols, cfg, getter=None, sleeper=time.sleep, verbose=True):
    """{symbol: parsed record}. Fetches only what is missing or older than FUND_MAX_AGE_DAYS."""
    if cfg["FUND_SOURCE"] == "none":
        return {}
    if cfg["FUND_SOURCE"] == "csv":
        got = load_screener_csv(cfg["FUND_CSV"])
        return {s: got[s] for s in symbols if s in got}
    cache = pd.read_pickle(cfg["FUND_CACHE"]) if cfg["FUND_CACHE"] and os.path.exists(cfg["FUND_CACHE"]) else {}
    now = pd.Timestamp.today().normalize()
    def stale(s):
        c = cache.get(s)
        if c is None:
            return True
        age = (now - c["fetched"]).days
        return age > (cfg["FUND_MAX_AGE_DAYS"] if c["data"] is not None else 1)
    todo = [s for s in symbols if stale(s)]
    if todo and verbose:
        print(f"Screener: fetching {len(todo)} companies (about {len(todo) * cfg['FUND_PAUSE'] / 60:.0f} min). Saved as it goes.")
    fails = 0
    try:
        for k, s in enumerate(todo, 1):
            try:
                data = fetch_screener(s, cfg, getter=getter, sleeper=sleeper)
                cache[s] = {"fetched": now, "data": data, "error": None if data else "not found"}
            except Exception as e:
                cache[s] = {"fetched": now, "data": None, "error": f"{type(e).__name__}: {e}"}
                fails += 1
                if "login" in str(e).lower():
                    print("Screener wants a login: stopping. Use FUND_SOURCE='csv' with an export instead.")
                    break
            if k % 25 == 0:
                if cfg["FUND_CACHE"]:
                    pd.to_pickle(cache, cfg["FUND_CACHE"])
                if verbose:
                    print(f"  {k}/{len(todo)} fetched ({fails} failed)")
            sleeper(cfg["FUND_PAUSE"])
    except KeyboardInterrupt:
        print("Stopped; what was fetched is saved.")
    if cfg["FUND_CACHE"]:
        pd.to_pickle(cache, cfg["FUND_CACHE"])
    bad = [s for s in symbols if s in cache and cache[s]["data"] is not None and cache[s]["data"].get("problem")]
    if bad and verbose:
        print(f"Screener: {len(bad)} pages could not be read fully, e.g. {bad[:5]}: {cache[bad[0]]['data']['problem']}")
    return {s: cache[s]["data"] for s in symbols if s in cache and cache[s]["data"] is not None}

def screener_selftest(sym="DIVISLAB", cfg=CFG):
    d = fetch_screener(sym, cfg)
    if not d:
        print("Nothing came back for", sym)
        return d
    print("Company:", d["name"], "| url:", d.get("url"))
    print("Top ratios found:", d["ratios"])
    print("Promoter holding:", d.get("promoter"))
    if d["problem"]:
        print("PROBLEM:", d["problem"])
    else:
        a = d["annual"]
        print(a.tail(4).to_string())
        print("Computed from the last year: ROE %.1f%%, debt/equity %.2f" % (
            100 * a["net_profit"].iloc[-1] / (a["equity_capital"].iloc[-1] + a["reserves"].iloc[-1]),
            a["borrowings"].iloc[-1] / (a["equity_capital"].iloc[-1] + a["reserves"].iloc[-1])))
    return d

def fund_flags(rec, cfg):
    """Live checks for one company: reasons to skip it today."""
    if not rec:
        return {"reasons": [], "note": "no fundamentals found - check by hand", "pledged": np.nan, "roe": np.nan, "de": np.nan}
    r = rec.get("ratios", {})
    pledged = r.get("pledged percentage", np.nan)
    pledged = 0.0 if pd.isna(pledged) and rec.get("annual") is not None else pledged
    roe, de, last_np = r.get("roe", np.nan), r.get("debt to equity", np.nan), np.nan
    a = rec.get("annual")
    if a is not None and len(a):
        eq_ = a["equity_capital"].iloc[-1] + a["reserves"].iloc[-1]
        last_np = a["net_profit"].iloc[-1]
        if eq_ and eq_ > 0:
            roe = roe if pd.notna(roe) else 100 * last_np / eq_
            de = a["borrowings"].iloc[-1] / eq_
    reasons = []
    if pd.notna(pledged) and pledged > cfg["MAX_PLEDGE"]:
        reasons.append(f"promoter pledge {pledged:.0f}% (limit {cfg['MAX_PLEDGE']:.0f}%)")
    if pd.notna(last_np) and last_np < 0:
        reasons.append("loss-making last financial year")
    return {"reasons": reasons, "pledged": pledged, "roe": roe, "de": de,
            "note": "" if rec.get("annual") is not None or pd.notna(roe) else "partial data"}

def _eps_growth(eps):
    prev = eps.shift(1)
    g = (eps - prev) / prev.abs()
    return g.mask(prev == 0)

def attach_quality(f, fund, cfg):
    """Point-in-time ROE, debt/equity and EPS-growth variability (NSE quality score inputs), usable
    QUALITY_LAG_DAYS after each year end. Companies with no yearly history are left empty."""
    idx, cols = f["idx"], list(f["cols"])
    store = {"roe": {}, "de": {}, "ev": {}}
    have = 0
    for c in cols:
        rec = fund.get(c)
        a = rec.get("annual") if rec else None
        if a is None or len(a) < 3:
            continue
        eq_ = (a["equity_capital"] + a["reserves"]).where(lambda x: x > 0)
        series = {"roe": a["net_profit"] / eq_ * 100, "de": a["borrowings"] / eq_,
                  "ev": _eps_growth(a["eps"]).rolling(5, min_periods=3).std()}
        avail = a.index + pd.Timedelta(days=cfg["QUALITY_LAG_DAYS"])
        for k, ser in series.items():
            s_ = pd.Series(ser.values, index=avail)
            s_ = s_[~s_.index.duplicated(keep="last")]
            store[k][c] = s_.reindex(idx.union(s_.index)).ffill().reindex(idx).values
        have += 1
    if not have:
        print("No company has yearly fundamentals history: quality tests are skipped.")
        return
    mk = lambda d: pd.DataFrame(d, index=idx).reindex(columns=cols)
    f["q_roe"], f["q_de"], f["q_epsvar"] = mk(store["roe"]), mk(store["de"]), mk(store["ev"])
    f["is_fin"] = np.array(["financ" in str(s).lower() for s in f["sector"]])
    print(f"Quality data (annual results, {cfg['QUALITY_LAG_DAYS']}-day lag): {have} of {len(cols)} stocks. "
          "Backtest uses the companies that exist today, so it carries the same survivorship bias.")

def quality_percentile(f, i, ok):
    """NSE quality score: ROE, low debt/equity (not for financials), low EPS-growth variability; returned as a percentile."""
    cols = f["cols"]
    get = lambda k: f[k].iloc[i].where(ok)
    z = lambda x: (x - x.mean()) / x.std()
    zr, zd, ze = z(get("q_roe")), z(get("q_de")), z(get("q_epsvar"))
    fin = pd.Series(f["is_fin"], index=cols)
    zq = ((zr - zd - ze) / 3).where(~fin, 0.5 * zr - 0.5 * ze)
    return zq.rank(pct=True)

# =============================================================================
# v4 PART C: daily/monthly price refresh and the BUY / HOLD / SELL review
# =============================================================================
def refresh_prices(data, cfg, downloader=None, verbose=True):
    """Adds the newest days to the cached prices instead of downloading 20 years again.
    A stock whose old prices changed (split, bonus, dividend adjustment) is downloaded again in full."""
    if downloader is None:
        _ensure("yfinance")
        import yfinance as yf
        def downloader(tickers, start):
            x = yf.download(tickers, start=start, end=None, auto_adjust=False, progress=False,
                            threads=True, group_by="column")
            if not isinstance(x.columns, pd.MultiIndex):
                x.columns = pd.MultiIndex.from_product([x.columns, tickers])
            return x
    fields = ["High", "Low", "Close", "Adj Close", "Volume"]
    last = data["Adj Close"].index.max()
    start = (last - pd.Timedelta(days=10)).strftime("%Y-%m-%d")
    syms = list(data["Adj Close"].columns)
    parts = []
    for k in range(0, len(syms), 50):
        parts.append(downloader([s + ".NS" for s in syms[k:k + 50]], start))
    raw = pd.concat(parts, axis=1)
    new = {}
    for fld in fields:
        t = raw[fld].copy()
        t.columns = [c[:-3] if str(c).endswith(".NS") else c for c in t.columns]
        new[fld] = t.reindex(columns=syms)
    # which stocks changed their old prices?
    overlap = new["Adj Close"].index.intersection(data["Adj Close"].index)
    redo = []
    if len(overlap):
        a, b = data["Adj Close"].loc[overlap], new["Adj Close"].loc[overlap]
        diff = ((b / a - 1).abs() > 0.005).sum()
        redo = [s for s in syms if diff.get(s, 0) > 0]
    out = {}
    for fld in fields:
        old, nw = data[fld], new[fld]
        add = nw.loc[nw.index > last]
        merged = pd.concat([old, add]).sort_index()
        merged = merged[~merged.index.duplicated(keep="last")]
        out[fld] = merged
    if redo:
        if verbose:
            print(f"Prices changed for {len(redo)} stocks (split/bonus/dividend adjustment): downloading their history again.")
        full = downloader([s + ".NS" for s in redo], cfg["DATA_START"])
        for fld in fields:
            t = full[fld].copy()
            t.columns = [c[:-3] if str(c).endswith(".NS") else c for c in t.columns]
            for s in redo:
                if s in t.columns and t[s].notna().any():
                    out[fld][s] = t[s].reindex(out[fld].index)
    for key, ticks in (("bench", [cfg["BENCHMARK"], "^NSEI"]),):
        ok = False
        for tk in ticks:
            try:
                x = downloader([tk], start)
                nb = pd.DataFrame({fld: x[fld].iloc[:, 0] for fld in ["High", "Low", "Close"]}).dropna(subset=["Close"])
                ov = nb.index.intersection(data["bench"].index)
                if len(ov) and ((nb.loc[ov, "Close"] / data["bench"].loc[ov, "Close"] - 1).abs() < 0.005).all():
                    add = nb.loc[nb.index > data["bench"].index.max()]
                    out["bench"] = pd.concat([data["bench"], add]).sort_index()
                    ok = True
                    break
            except Exception:
                continue
        if not ok:
            print("WARNING: could not extend the Nifty 500 history (ticker mismatch). Delete the cache file and run again.")
            out["bench"] = data["bench"]
    try:
        g = downloader([cfg["GOLD"]], start)["Adj Close"].iloc[:, 0]
        out["gold"] = pd.concat([data["gold"], g.loc[g.index > data["gold"].index.max()]]).sort_index()
    except Exception:
        out["gold"] = data["gold"]
    out["sector"], out["members"] = data["sector"], data.get("members")
    if cfg["CACHE"]:
        pd.to_pickle({k: v for k, v in out.items() if k not in ("sector", "members")}, cfg["CACHE"])
    if verbose:
        print("Prices now up to", out["Adj Close"].index.max().date())
    return out

_NSE_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/124.0 Safari/537.36",
                "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9",
                "Referer": "https://www.nseindia.com/"}
_SURV_URLS = {"ASM": "https://www.nseindia.com/api/reportASM", "GSM": "https://www.nseindia.com/api/reportGSM"}

def _walk_surv(obj, label, ctx=""):
    """Finds every record that has a symbol, whatever the nesting; the long-term/short-term split is kept."""
    if isinstance(obj, dict):
        low = {str(k).lower(): k for k in obj}
        if "symbol" in low and isinstance(obj[low["symbol"]], str):
            stage = next((str(obj[k]) for lk, k in low.items() if "stage" in lk or "surv" in lk or "indicator" in lk), "")
            yield obj[low["symbol"]].strip().upper(), " ".join(x for x in (label, ctx, stage) if x and x != "None")
        for k, v in obj.items():
            kk = str(k).lower()
            c = "long-term" if "long" in kk else "short-term" if "short" in kk else ctx
            yield from _walk_surv(v, label, c)
    elif isinstance(obj, list):
        for x in obj:
            yield from _walk_surv(x, label, ctx)

def _read_surv_file(path, label):
    df = pd.read_excel(path) if str(path).lower().endswith(("xls", "xlsx")) else pd.read_csv(path)
    cols = {str(c).strip().lower(): c for c in df.columns}
    sc = next((c for k, c in cols.items() if k == "symbol"), None) or next((c for k, c in cols.items() if "symbol" in k), None)
    if sc is None:
        raise ValueError(f"{path}: no Symbol column in {list(df.columns)}")
    st = next((c for k, c in cols.items() if "stage" in k or "indicator" in k), None)
    return {str(r[sc]).strip().upper(): f"{label} {r[st] if st else ''}".strip() for _, r in df.iterrows() if pd.notna(r[sc])}

def load_surveillance(cfg, session=None):
    """{SYMBOL: 'ASM long-term II' ...}. Returns (flags, status text). Never passes silently: if a list could not be
    loaded the status says NOT CHECKED. The same day's lists are reused from SURV_CACHE."""
    if cfg["SURV_SOURCE"] == "none":
        return {}, "ASM/GSM: not checked (SURV_SOURCE='none')"
    today = str(pd.Timestamp.today().date())
    if cfg["SURV_CACHE"] and os.path.exists(cfg["SURV_CACHE"]):
        try:
            import json
            c = json.load(open(cfg["SURV_CACHE"]))
            if c.get("date") == today and c.get("source") == cfg["SURV_SOURCE"]:
                return c["flags"], c["status"] + " (saved earlier today)"
        except Exception:
            pass
    flags, notes, ok = {}, [], {}
    files = {"ASM": cfg["ASM_FILE"], "GSM": cfg["GSM_FILE"]}
    s = None
    for label in ("ASM", "GSM"):
        got = {}
        if cfg["SURV_SOURCE"] == "nse":
            try:
                if s is None:
                    if session is None:
                        import requests
                        session = requests.Session()
                        session.headers.update(_NSE_HEADERS)
                        session.get("https://www.nseindia.com", timeout=20)      # NSE needs its cookies first
                    s = session
                r = s.get(_SURV_URLS[label], timeout=30)
                r.raise_for_status()
                got = dict(_walk_surv(r.json(), label))
                if not got:
                    notes.append(f"{label}: NSE answered but no names could be read")
            except Exception as e:
                notes.append(f"{label}: NSE website failed ({type(e).__name__})")
        if not got and files[label]:
            try:
                got = _read_surv_file(files[label], label)
            except Exception as e:
                notes.append(f"{label}: file failed ({e})")
        ok[label] = bool(got)
        flags.update(got)
    if all(ok.values()):
        status = f"ASM/GSM checked: {sum(v.startswith('ASM') for v in flags.values())} ASM and " \
                 f"{sum(v.startswith('GSM') for v in flags.values())} GSM names loaded"
    else:
        missing = [k for k, v in ok.items() if not v]
        status = (f"WARNING: {'/'.join(missing)} list NOT CHECKED. " + "; ".join(notes) +
                  ". Check them by hand on NSE, or download the list and set ASM_FILE / GSM_FILE.")
    if all(ok.values()) and cfg["SURV_CACHE"]:
        try:
            import json
            json.dump({"date": today, "source": cfg["SURV_SOURCE"], "flags": flags, "status": status}, open(cfg["SURV_CACHE"], "w"))
        except Exception:
            pass
    return flags, status

def read_holdings(h):
    if not h:
        return {}
    if isinstance(h, dict):
        return {str(k).upper(): dict(qty=float(v["qty"]), avg=float(v.get("avg", np.nan))) for k, v in h.items()}
    df = pd.read_csv(h)
    df.columns = [c.strip().lower() for c in df.columns]
    avg = "avg_price" if "avg_price" in df.columns else "avg"
    return {str(r["symbol"]).upper(): dict(qty=float(r["qty"]), avg=float(r[avg]) if avg in df.columns else np.nan)
            for _, r in df.iterrows()}

def _shares(each, price):
    """Whole shares for a slot. Takes one more share when that is closer to the slot, up to 20% over it."""
    if not (each > 0 and price > 0):
        return 0
    q = int(each // price)
    if (q + 1) * price <= 1.2 * each and (q + 1) * price - each < each - q * price:
        q += 1
    return q

def _is_week_end(ts):
    return ts.weekday() == 4

def _is_month_end(ts):
    return (ts + pd.offsets.BDay(1)).month != ts.month

def review_today(data, cfg, getter=None, f=None, surv_session=None):
    """Prints what to BUY, HOLD and SELL for the account. Orders are placed at tomorrow's close, as in the backtest."""
    f = f or prepare(data, cfg)
    i = len(f["idx"]) - 1
    today = f["idx"][i]
    holdings = read_holdings(cfg["HOLDINGS"])
    held = [h for h in holdings if h in list(f["cols"])]
    gone = [h for h in holdings if h not in held]
    level = float(f["gates"][cfg["GATE"]].iat[i])
    px = f["close"].iloc[i]

    s_all = scores(f, cfg, i, held)
    short = list(s_all.index[:cfg["SHORTLIST"]])
    short += [h for h in held if h not in short]
    fund = load_fundamentals(short, cfg, getter=getter) if cfg["FUND_SOURCE"] != "none" else {}
    flags = {c: fund_flags(fund.get(c), cfg) for c in short}

    surv, surv_status = load_surveillance(cfg, session=surv_session)
    names = set(f["cols"])
    exclude = list(cfg["EXCLUDE"]) + [c for c, fl in flags.items() if fl["reasons"]] + [c for c in surv if c in names]
    unaffordable = {}
    for _ in range(10):
        c2 = dict(cfg, EXCLUDE=exclude)
        picks, rank, s = select(f, c2, i, held)
        need = [c for c in picks if c not in flags]
        if need and cfg["FUND_SOURCE"] != "none":
            got = load_fundamentals(need, cfg, getter=getter, verbose=False)
            for c in need:
                flags[c] = fund_flags(got.get(c), cfg)
            newbad = [c for c in need if flags[c]["reasons"]]
            if newbad:
                exclude += newbad
                continue
        w = target_weights(f, cfg, i, picks)
        scale = 1.0
        if cfg["VOL_TARGET"] and len(picks):
            js = [list(f["cols"]).index(c) for c in picks]
            basket = np.nan_to_num(f["ret"].values[-126:][:, js]) @ (w.values / w.sum())
            vol = basket.std() * np.sqrt(252)
            scale = min(1.0, cfg["VOL_TARGET"] / vol) if vol > 0 else 1.0
        exposure = level * scale
        each = cfg["ACCOUNT"] * exposure / cfg["N"]
        dear = [c for c in picks if c not in held and each > 0 and _shares(each, px[c]) < 1]
        if not dear:
            break
        for c in dear:
            unaffordable[c] = f"one share costs Rs {px[c]:,.0f}, too much for the Rs {each:,.0f} slot"
        exclude += dear
    in_week, in_month = _is_week_end(today), _is_month_end(today)

    print(f"\n=== REVIEW as of {today.date()} close (account Rs {cfg['ACCOUNT']:,}, {cfg['N']} stocks) ===")
    print(f"Market gate '{cfg['GATE']}': {'ON, stocks allowed' if level > 0 else 'OFF, everything in a liquid fund'}. "
          f"Volatility scale {scale:.2f} -> hold {exposure:.0%} of the account in stocks, the rest in a liquid fund.")
    print(f"Last trading day of the week: {'yes' if in_week else 'no'}. Last trading day of the month: {'yes' if in_month else 'no'}. "
          "The backtest acts on SELL checks at week ends and on ranking at month ends; "
          "on other days, only act if the market gate turned OFF.")
    print(surv_status)
    if gone:
        print("No price data for:", gone, "- check these by hand.")

    rows = []
    def sell_reason(c):
        if level == 0:
            return "market gate OFF (Nifty 500 below its 200-day average)"
        if c in surv:
            return f"on NSE surveillance list ({surv[c]})"
        if c in exclude and c in flags and flags[c]["reasons"]:
            return "; ".join(flags[c]["reasons"])
        if not bool(f["trend"][cfg["STOCK_TREND"]][c].iat[i]):
            return "closed below its 200-day average"
        rk = rank.get(c)
        if rk is None:
            return "no longer passes the buy filters"
        if rk > cfg["EXIT_RANK"]:
            return f"rank {rk} is below the keep limit {cfg['EXIT_RANK']}"
        return f"industry limit ({cfg['SECTOR_CAP']} per industry) or no free slot, rank {rk}"
    for c in held:
        q = holdings[c]["qty"]
        pnl = (px[c] / holdings[c]["avg"] - 1) * 100 if pd.notna(holdings[c]["avg"]) else np.nan
        if level > 0 and c in picks:
            tgt = _shares(each, px[c])
            note = f"rank {rank.get(c, '-')}, in the list"
            if today.month in cfg["FULL_REWEIGHT_MONTHS"] and in_month:
                if tgt and abs(q - tgt) / max(tgt, 1) > 0.25:
                    note += f"; quarterly rebalance: {'add' if tgt > q else 'trim'} to about {tgt} shares"
            rows.append(("HOLD", c, q, px[c], q * px[c], pnl, note))
        else:
            rows.append(("SELL", c, q, px[c], q * px[c], pnl, sell_reason(c)))
    if level > 0:
        for c in picks:
            if c in held:
                continue
            qty = _shares(each, px[c])
            if qty < 1:
                continue
            fl = flags.get(c, {})
            note = f"rank {rank[c]}; {f['sector'][list(f['cols']).index(c)]}"
            if pd.notna(fl.get("roe", np.nan)):
                note += f"; ROE {fl['roe']:.0f}%"
            if pd.notna(fl.get("de", np.nan)):
                note += f"; D/E {fl['de']:.2f}"
            if pd.notna(fl.get("pledged", np.nan)):
                note += f"; pledge {fl['pledged']:.0f}%"
            if fl.get("note"):
                note += "; " + fl["note"]
            if qty * px[c] < 0.7 * each:
                note += "; whole-share rounding leaves the position small"
            rows.append(("BUY", c, qty, px[c], qty * px[c], np.nan, note))
    rev = pd.DataFrame(rows, columns=["action", "symbol", "qty", "price", "amount Rs", "P&L % on cost", "why"])
    rev["qty"] = rev["qty"].round().astype(int)
    order = {"SELL": 0, "BUY": 1, "HOLD": 2}
    rev = rev.sort_values(by="action", key=lambda s: s.map(order), kind="stable")
    pd.set_option("display.width", 250, "display.max_colwidth", 90)
    if len(rev):
        print(rev.round(1).to_string(index=False))
    else:
        print("Nothing to hold or buy: stay in the liquid fund.")
    buys = rev[rev["action"] == "BUY"]["amount Rs"].sum()
    sells = rev[rev["action"] == "SELL"]["amount Rs"].sum()
    kept = rev[rev["action"] == "HOLD"]["amount Rs"].sum()
    over = max(buys + kept - cfg["ACCOUNT"], 0)
    print(f"\nBuy Rs {buys:,.0f}, sell Rs {sells:,.0f}, keep Rs {kept:,.0f}. "
          f"Money left for the liquid fund: Rs {max(cfg['ACCOUNT'] - kept - buys, 0):,.0f}."
          + (f" Rounding to whole shares puts the total Rs {over:,.0f} over the account: buy slightly less of the largest slots." if over > 0 else ""))
    if unaffordable:
        print("Skipped (too expensive for the slot):", "; ".join(f"{k}: {v}" for k, v in unaffordable.items()))
    skipped = {c: fl["reasons"] for c, fl in flags.items() if fl["reasons"] and c in s_all.index[:cfg["SHORTLIST"]]}
    if skipped:
        print("Skipped for fundamentals:", "; ".join(f"{k}: {', '.join(v)}" for k, v in skipped.items()))
    hit = {c: surv[c] for c in s_all.index[:cfg["SHORTLIST"]] if c in surv}
    if hit:
        print("Skipped for NSE surveillance:", "; ".join(f"{k}: {v}" for k, v in hit.items()))
    print("\nStill check by hand before buying: results or news due in the next few days"
          + ("" if "NOT CHECKED" not in surv_status and "not checked" not in surv_status else ", and the ASM/GSM lists")
          + ". NSE's Enhanced Surveillance (ESM) list is not checked here.")
    print("Backup names (next in line):", ", ".join([c for c in s.index if c not in picks][:6]))
    rev.to_csv("momentum_review.csv", index=False)
    return rev

# =============================================================================
# v4 PART D: full analysis and entry point
# =============================================================================
def full_analysis(data, cfg, getter=None):
    fund = {}
    if cfg["FUND_SOURCE"] != "none":
        tv = (data["Close"] * data["Volume"]).tail(126).median().sort_values(ascending=False)
        fund = load_fundamentals(list(tv.index[:cfg["FUND_UNIVERSE"]]), cfg, getter=getter)
    table, curves, signal, f = run(data, cfg, fund=fund)
    plan = curves["PLAN (settings above)"]
    info = f["_plan_info"]
    performance_report(plan, info["trade_log"], cfg)
    bootstrap_report(plan, curves["Nifty 500 (price index)"], info["trade_log"], cfg)
    small_account_check(f, cfg)
    return table, curves, signal, f


# =============================================================================
# v5 PART E: robustness checks (MODE="checks") and the gold / bond / liquid parking test
# =============================================================================
PLAN_NAME = "PLAN (settings above)"

def _line(eq, cfg):
    m = metrics(eq, cfg["CASH_RATE"])
    return {k: m[k] for k in ["CAGR %", "Max DD %", "Sharpe", "Longest under water (yrs)",
                              "CAGR 1st half %", "CAGR 2nd half %"]}

def tri_proxy(bench, cfg):
    """Nifty 500 price index plus a flat dividend yield: a rough total-return stand-in (the real TRI is not on yfinance)."""
    if cfg.get("TRI_CSV"):
        t = pd.read_csv(cfg["TRI_CSV"], parse_dates=["date"]).set_index("date")["level"].sort_index()
        if t.index.min() <= bench.index[0] + pd.Timedelta(days=10) and t.index.max() >= bench.index[-1] - pd.Timedelta(days=10):
            t = t.reindex(bench.index.union(t.index)).ffill().reindex(bench.index).bfill()
            return t / t.iloc[0]
        print("TRI_CSV does not cover the backtest dates; using the dividend stand-in instead.")
    r = bench.pct_change(fill_method=None).fillna(0) + cfg["BENCH_DIV"] / 252
    return (1 + r).cumprod()

def jump_audit(data, cfg):
    """List every one-day move above 50% that the backtest sets to zero, and guess what each one is."""
    idx = data["bench"].dropna(subset=["Close"]).sort_index().index
    adj = data["Adj Close"].reindex(idx)
    cls = data["Close"].reindex(idx)
    adj_f = adj.where(adj > 0).ffill()
    cl_f = cls.where(cls > 0).ffill()
    ret, raw = adj_f.pct_change(fill_method=None), cl_f.pct_change(fill_method=None)
    ev = ret.where(ret.abs() > 0.5).stack().dropna()
    rows = []
    for (d, sym), mv in ev.items():
        k = idx.get_loc(d)
        a = adj_f[sym].values
        after5 = a[min(k + 5, len(a) - 1)] / a[k] - 1
        net = (1 + mv) * (1 + after5) - 1
        rw = raw.at[d, sym]
        if abs(net) < 0.25:
            kind = "reverses within 5 days (bad price print)"
        elif pd.notna(rw) and abs(rw) < 0.25:
            kind = "only the adjusted price jumps (adjustment error)"
        else:
            kind = "raw price jumps too (split/bonus/demerger/relisting not adjusted, or a real move)"
        rows.append({"symbol": sym, "date": d.date(), "move %": round(100 * mv, 1),
                     "raw close move %": None if pd.isna(rw) else round(100 * rw, 1), "looks like": kind})
    t = pd.DataFrame(rows)
    if t.empty:
        print("No one-day moves above 50%.")
        return t
    print(f"\n=== CHECK 4: THE {len(t)} ONE-DAY MOVES ABOVE 50% THAT ARE SET TO ZERO ===")
    print(t["looks like"].value_counts().to_string())
    print(f"Jumps up: {(t['move %'] > 0).sum()}, falls: {(t['move %'] < 0).sum()}")
    pd.set_option("display.max_colwidth", 90)
    print(t.sort_values("date").to_string(index=False))
    t.to_csv("momentum_jump_audit.csv", index=False)
    return t

def deflated_sharpe(r_by_name, name, cfg, trials):
    """Bailey and Lopez de Prado: the chance the Sharpe ratio is real after trying many variants."""
    from scipy.stats import norm
    rf = cfg["CASH_RATE"] / 252
    def stats(r):
        x = r.dropna() - rf
        return x.mean() / x.std(), len(x), x.skew(), x.kurt() + 3
    sr, T, sk, ku = stats(r_by_name[name])
    sr_all = np.array([stats(r)[0] for r in r_by_name.values()])
    out = []
    g = 0.5772156649
    for label, var in [("variants as different as the ones tried", sr_all.var(ddof=1)),
                       ("every try treated as unrelated (strict)", 1.0 / T)]:
        for N in (trials, 2 * trials):
            sr0 = np.sqrt(var) * ((1 - g) * norm.ppf(1 - 1 / N) + g * norm.ppf(1 - 1 / (N * np.e)))
            z = (sr - sr0) * np.sqrt(T - 1) / np.sqrt(1 - sk * sr + (ku - 1) / 4 * sr ** 2)
            out.append({"assumption": label, "tries": N, "Sharpe to beat (yearly)": sr0 * np.sqrt(252),
                        "plan Sharpe (yearly)": sr * np.sqrt(252), "chance it is real": norm.cdf(z)})
    return pd.DataFrame(out)

def checks_report(data, cfg):
    pd.set_option("display.width", 250)
    summary = []
    f = prepare(data, cfg)
    start = None
    base, binfo = simulate(f, cfg)
    start = base.index[0]
    bm = f["bench"].loc[start:]
    tri = tri_proxy(bm, cfg)
    curves = {PLAN_NAME: base}
    print(f"\n=== BASELINE (plan as configured) {base.index[0].date()} to {base.index[-1].date()} ===")
    print(pd.DataFrame({PLAN_NAME: _line(base, cfg)}).T.round(2).to_string())
    pbase = _line(base, cfg)

    # ---- CHECK 3: fair benchmark
    avg = binfo["exposure"]
    pre, _ = simulate(f, dict(cfg, APPLY_TAX=False))
    rows = {"PLAN after cost and tax": base, "PLAN after cost, before tax": pre,
            "Nifty 500 price index (as before)": bm,
            ("Nifty 500 total return index (from TRI_CSV)" if cfg.get("TRI_CSV") and not np.allclose(tri.pct_change().dropna().values, (bm.pct_change(fill_method=None).fillna(0) + cfg["BENCH_DIV"] / 252).values[1:len(tri)], atol=1e-9)
             else f"Nifty 500 + {cfg['BENCH_DIV']:.1%} dividends (TRI stand-in)"): tri,
            f"Same index at the plan's average {avg:.0%} in stocks, rest liquid fund": blend(tri, avg, cfg)}
    tab = pd.DataFrame({k: _line(v, cfg) for k, v in rows.items()}).T
    print("\n=== CHECK 3: FAIR BENCHMARKS ===")
    print(tab.round(2).to_string())
    print("The index lines carry no tax; the plan lines after tax do. The dividend yield is an estimate, not the real TRI.")
    ex_tri = pbase["CAGR %"] - tab.iloc[3]["CAGR %"]
    ex_exp = pbase["CAGR %"] - tab.iloc[4]["CAGR %"]
    summary.append(("3 Benchmark", f"plan beats TRI stand-in by {ex_tri:+.1f} pts and the same-exposure index by {ex_exp:+.1f} pts",
                    "PASS" if ex_tri >= 2 and ex_exp >= 1 else "no", "mark: at least +2 and +1 points"))

    # ---- CHECK 4: price jumps
    jump_audit(data, cfg)
    jr = {"zero both directions (as before)": pbase}
    for mode, lab in [("up_only", "zero only the jumps up, keep the falls (adverse)"), ("none", "leave all jumps in")]:
        c = dict(cfg, JUMP_CLEAN=mode)
        eq, _ = simulate(prepare(data, c), c)
        jr[lab] = _line(eq, cfg)
    print("\n=== CHECK 4b: PLAN UNDER DIFFERENT JUMP TREATMENTS ===")
    print(pd.DataFrame(jr).T.round(2).to_string())
    worst = min(v["CAGR %"] for v in jr.values())
    summary.append(("4 Price jumps", f"worst CAGR across treatments {worst:.1f}% vs {pbase['CAGR %']:.1f}%",
                    "PASS" if pbase["CAGR %"] - worst <= 2 else "no", "mark: within 2 points"))

    # ---- CHECK 2: execution delay
    dr = {"fill next close (as before)": pbase}
    for d in (1, 2, 3):
        eq, _ = simulate(f, dict(cfg, EXEC_DELAY=d))
        dr[f"fill {d} day(s) later"] = _line(eq, cfg)
    print("\n=== CHECK 2: LATER FILLS ===")
    print(pd.DataFrame(dr).T.round(2).to_string())
    d2 = dr["fill 2 day(s) later"]["CAGR %"]
    summary.append(("2 Late fills", f"2 days later: {d2:.1f}% vs {pbase['CAGR %']:.1f}%",
                    "PASS" if pbase["CAGR %"] - d2 <= 2 else "no", "mark: lose no more than 2 points"))

    # ---- CHECK 1: dependence on the biggest winners
    t = trade_frame(binfo["trade_log"], cfg)
    closed = t[~t["open"]].copy()
    tot = closed["pnl_rs"].sum()
    gross_win = closed.loc[closed["pnl_rs"] > 0, "pnl_rs"].sum()
    gross_loss = -closed.loc[closed["pnl_rs"] <= 0, "pnl_rs"].sum()
    srt = closed.sort_values("pnl_rs", ascending=False)
    rows = []
    for k in (0, 1, 3, 5, 10):
        r = srt.iloc[k:]
        w, l = r.loc[r["pnl_rs"] > 0, "pnl_rs"].sum(), -r.loc[r["pnl_rs"] <= 0, "pnl_rs"].sum()
        rows.append({"trades removed (biggest winners)": k, "total P&L Rs": r["pnl_rs"].sum(),
                     "profit factor": w / l if l else np.nan, "mean trade %": r["ret_pct"].mean(),
                     "median trade %": r["ret_pct"].median(),
                     "share of all profit removed %": 100 * srt.iloc[:k]["pnl_rs"].sum() / tot if tot else np.nan})
    print("\n=== CHECK 1: DEPENDENCE ON THE BIGGEST WINNERS ===")
    print(f"Closed trades: {len(closed)}. Biggest: " + ", ".join(
        f"{r.symbol} {r.ret_pct:+.0f}% ({r.exit.date()})" for r in srt.head(5).itertuples()))
    print(pd.DataFrame(rows).round(2).to_string(index=False))
    by_sym = closed.groupby("symbol")["pnl_rs"].sum().sort_values(ascending=False)
    by_year = closed.groupby(closed["exit"].dt.year)["pnl_rs"].sum().sort_values(ascending=False)
    print(f"Top 5 stocks: {100 * by_sym.head(5).sum() / tot:.0f}% of all profit ({', '.join(by_sym.head(5).index)}).")
    print(f"Top 3 exit years: {100 * by_year.head(3).sum() / tot:.0f}% of all profit ({', '.join(str(y) for y in by_year.head(3).index)}).")
    xr = {"all stocks allowed": pbase}
    for k in (1, 3, 5):
        names = list(by_sym.head(k).index)
        c = dict(cfg, EXCLUDE=list(cfg["EXCLUDE"]) + names)
        eq, _ = simulate(f, c)
        xr[f"never allowed to buy the top {k} winner stock(s): {', '.join(names)}"] = _line(eq, cfg)
    print("\nRe-run with the best stocks banned (the next-ranked names take their place):")
    print(pd.DataFrame(xr).T.round(2).to_string())
    x3 = list(xr.values())[2]["CAGR %"]
    tri_cagr = tab.iloc[3]["CAGR %"]
    summary.append(("1 Big winners", f"without the top 3 winner stocks: {x3:.1f}% vs {tri_cagr:.1f}% for the TRI stand-in",
                    "PASS" if x3 >= tri_cagr else "no", "mark: still above the TRI stand-in"))

    # ---- PARKING TEST (gold / corporate bond / liquid)
    third = 1 / 3
    park = [
        ("Old way: gold only while its trend is up (all idle money)", dict(GOLD_MODE="full")),
        ("33/33/33 always (bond 7.5%)", dict(PARK=(third, third), BOND_RATE=0.075)),
        ("33/33/33 always (bond 9%, your number)", dict(PARK=(third, third), BOND_RATE=0.09)),
        ("33/33/33 (bond 9%, one -10% credit loss Mar 2020)", dict(PARK=(third, third), BOND_RATE=0.09,
                                                                  BOND_SHOCK=("2020-03-23", -0.10))),
        ("Gold 33% only while trend up + bond 33% (7.5%)", dict(PARK=(third, third), PARK_TREND=True, BOND_RATE=0.075)),
        ("Gold 50% + liquid 50%, no bonds", dict(PARK=(0.5, 0.0))),
        ("Bonds 50% + liquid 50%, no gold (bond 7.5%)", dict(PARK=(0.0, 0.5), BOND_RATE=0.075)),
    ]
    pc = {PLAN_NAME: base}
    for name, chg in park:
        eq, _ = simulate(f, dict(cfg, **chg))
        pc[name] = eq
        print("done:", name)
    names = [n for n, _ in park]
    ptab = pd.DataFrame({n: _line(pc[n], cfg) for n in [PLAN_NAME] + names}).T
    ref = {}
    g = f["gold"].loc[start:].dropna()
    if len(g) > 300:
        ref["GOLDBEES alone, buy and hold, before tax"] = _line(g, cfg)
    print("\n=== PARKING TEST: WHAT TO DO WITH THE MONEY NOT IN STOCKS ===")
    print(ptab.round(2).to_string())
    if ref:
        print(pd.DataFrame(ref).T.round(2).to_string(header=False))
    print("Bond stand-in: a fixed yearly rate taxed like the liquid fund, no price swings except the stress row.")
    print("Real corporate-bond funds earn about 7-8% (AAA/PSU); 9% or more means lower-rated credit that can default.")
    print("\nThe plan's usual calendar-year view for the 33/33/33 (7.5%) row against the plan (%):")
    yy = pd.DataFrame({"plan": base, "33/33/33": pc[names[1]]})
    yy = yy.groupby(yy.index.year).last()
    yy = (yy / yy.shift(1).fillna(pd.DataFrame({"plan": base, "33/33/33": pc[names[1]]}).iloc[0]) - 1) * 100
    print(yy.round(1).T.to_string())
    print_verdicts(ptab, [PLAN_NAME] + names, pc, cfg)
    best = ptab.loc[names].sort_values("Max DD %", ascending=False).index[0]

    # ---- CHECK 5: deflated Sharpe
    trial = {PLAN_NAME: base}
    for name, chg in VARIANTS[1:]:
        eq, _ = simulate(f, dict(cfg, **chg))
        trial[name] = eq
    for n in names:
        trial[n] = pc[n]
    rets = {n: e.pct_change().dropna() for n, e in trial.items()}
    ds = deflated_sharpe(rets, PLAN_NAME, cfg, cfg["TRIALS"])
    print("\n=== CHECK 5: DEFLATED SHARPE RATIO ===")
    print(ds.round(3).to_string(index=False))
    print("'Chance it is real' near 1 means the Sharpe ratio is unlikely to be a lucky pick from the variants tried.")
    loose, strict = ds.iloc[0]["chance it is real"], ds.iloc[2]["chance it is real"]
    summary.append(("5 Deflated Sharpe", f"{loose:.0%} chance real at {cfg['TRIALS']} tries ({strict:.0%} in the strict worst case)",
                    "PASS" if loose >= 0.95 else "no", "mark: at least 95% (strict case shown for information)"))

    print("\n=== SUMMARY OF MARKS (set before the run) ===")
    print(pd.DataFrame(summary, columns=["check", "result", "mark", "rule"]).to_string(index=False))
    print("These tests use the same survivor-biased universe. They show how fragile the result is, not that it is unbiased.")
    pd.DataFrame(pc).to_csv("momentum_parking_curves.csv")
    return summary, pc


# =============================================================================
# v6 PART F: the Munger attack (MODE="munger"): invert, and try to break the plan
# Marks are written here BEFORE any run. Nothing in this part changes the plan.
# =============================================================================
def _cagr(eq):
    return 100 * ((eq.iloc[-1] / eq.iloc[0]) ** (365.25 / max((eq.index[-1] - eq.index[0]).days, 1)) - 1)

def munger_report(data, cfg):
    pd.set_option("display.width", 250)
    f = prepare(data, cfg)
    base, info = simulate(f, cfg)
    bl = _line(base, cfg)
    marks = []
    curves = {PLAN_NAME: base}

    def go(label, **chg):
        eq, inf = simulate(f, dict(cfg, **chg))
        curves[label] = eq
        print("done:", label, flush=True)
        return eq, inf

    def table(labels):
        t = pd.DataFrame({k: _line(curves[k], cfg) for k in labels}).T
        t.insert(0, "dCAGR", t["CAGR %"] - bl["CAGR %"])
        t.insert(1, "dWorst fall", t["Max DD %"] - bl["Max DD %"])
        return t

    print(f"\n=== BASELINE ===\n{pd.DataFrame({PLAN_NAME: bl}).T.round(2).to_string()}")

    # ---- TEST 1: is it the ranking, or just the rules? (random picks, same filters, gate, exit, costs, tax)
    start = pd.Timestamp(cfg["BACKTEST_START"])
    ew = universe_equal_weight(f, cfg, start)
    rnd = []
    for k in range(cfg["N_RANDOM"]):
        eq, _ = simulate(f, dict(cfg, RANK="random", RANDOM_SEED=k))
        rnd.append(_line(eq, cfg))
        print(f"random run {k + 1}/{cfg['N_RANDOM']}: CAGR {rnd[-1]['CAGR %']:.2f}  worst fall {rnd[-1]['Max DD %']:.1f}", flush=True)
    r = pd.DataFrame(rnd)
    print("\n=== TEST 1: RANDOM PICKS WITH EVERYTHING ELSE THE SAME (is the edge the ranking?) ===")
    print(r[["CAGR %", "Max DD %", "Sharpe"]].describe(percentiles=[.1, .5, .9]).loc[["min", "10%", "50%", "90%", "max"]].round(2).to_string())
    print(f"Plan: CAGR {bl['CAGR %']:.2f}, worst fall {bl['Max DD %']:.1f}, Sharpe {bl['Sharpe']:.2f}")
    print(f"Plan beats {(r['CAGR %'] < bl['CAGR %']).mean():.0%} of random runs on CAGR and {(r['Sharpe'] < bl['Sharpe']).mean():.0%} on Sharpe.")
    print(f"Universe equal weight, no gate, no costs (same survivor bias): CAGR {_cagr(ew):.2f}, worst fall {100 * (ew / ew.cummax() - 1).min():.1f}")
    p_c, p_s = (r["CAGR %"] < bl["CAGR %"]).mean(), (r["Sharpe"] < bl["Sharpe"]).mean()
    marks.append(("1 Ranking adds value", f"plan beats {p_c:.0%} of random runs on CAGR, {p_s:.0%} on Sharpe",
                  "PASS" if min(p_c, p_s) >= 0.90 else "FAIL", "mark: above 90% of random runs on both"))

    # ---- TEST 2: take each rule out, one at a time
    abl = {"no market gate": dict(GATE="none"), "no relative-strength filter": dict(F_REL_STRENGTH=False),
           "no stock trend filter or weekly exit": dict(F_ABOVE_200=False), "no volatility target": dict(VOL_TARGET=None),
           "no sector cap": dict(SECTOR_CAP=99), "no volatility screen": dict(MAX_VOL_PCTILE=1.0),
           "no circuit screen": dict(MAX_CIRCUIT_DAYS=63), "no rank buffer (exit rank = N)": dict(EXIT_RANK=cfg["N"]),
           "gate checked monthly, not weekly": dict(GATE_CHECK="M"), "stock exit checked monthly, not weekly": dict(STOCK_EXIT_CHECK="M")}
    for k, v in abl.items():
        go(k, **v)
    t2 = table(list(abl))
    t2["dSharpe"] = t2["Sharpe"] - bl["Sharpe"]
    def verdict(row):
        if abs(row["dCAGR"]) <= 0.5 and abs(row["dWorst fall"]) <= 1 and abs(row["dSharpe"]) <= 0.03:
            return "dead weight? (could be deleted)"
        if row["dSharpe"] > 0.03:
            return "removal looks BETTER (investigate, do not adopt)"
        return "earns its place"
    t2["verdict"] = t2.apply(verdict, axis=1)
    print("\n=== TEST 2: REMOVE ONE RULE AT A TIME ===")
    print(t2[["CAGR %", "Max DD %", "Sharpe", "dCAGR", "dWorst fall", "dSharpe", "verdict"]].round(2).to_string())
    dead = [k for k, v in t2["verdict"].items() if v.startswith("dead")]
    better = [k for k, v in t2["verdict"].items() if v.startswith("removal")]
    marks.append(("2 Every rule earns its place", f"dead weight: {dead or 'none'}; removal better: {better or 'none'}",
                  "PASS" if not dead and not better else "REVIEW", "mark: each removal worsens Sharpe by > 0.03 or CAGR by > 0.5 or worst fall by > 1"))

    # ---- TEST 3: nearby settings (is the plan an isolated peak?)
    grid = {}
    for d in (63, 189, 252):
        grid[f"relative strength {d} days"] = dict(RS_DAYS=d)
    for tr in ("sma_d", "ema_w", "ema_m"):
        grid[f"stock trend = {tr}"] = dict(STOCK_TREND=tr)
    for n_ in (5, 15, 20):
        grid[f"{n_} stocks, exit rank {2 * n_}"] = dict(N=n_, EXIT_RANK=2 * n_, SECTOR_CAP=max(2, round(0.3 * n_)))
    for vt in (0.15, 0.25, None):
        grid[f"volatility target {vt}"] = dict(VOL_TARGET=vt)
    grid["reweight every month"] = dict(FULL_REWEIGHT_MONTHS=tuple(range(1, 13)))
    grid["reweight only Jun and Dec"] = dict(FULL_REWEIGHT_MONTHS=(6, 12))
    grid["review ranks quarterly"] = dict(REVIEW_MONTHS=(3, 6, 9, 12))
    for k, v in grid.items():
        go(k, **v)
    t3 = table(list(grid))
    t3["dSharpe"] = t3["Sharpe"] - bl["Sharpe"]
    print("\n=== TEST 3: NEARBY SETTINGS (for stability only; none may be adopted from this) ===")
    print(t3[["CAGR %", "Max DD %", "Sharpe", "dCAGR", "dWorst fall", "dSharpe"]].round(2).to_string())
    ok3 = ((t3["dCAGR"] >= -2) & (t3["dSharpe"] >= -0.15)).mean()
    marks.append(("3 Not an isolated peak", f"{ok3:.0%} of {len(t3)} nearby settings stay within 2 points CAGR and 0.15 Sharpe",
                  "PASS" if ok3 >= 0.80 else "FAIL", "mark: at least 80% of nearby settings"))

    # ---- TEST 4: costs at multiples of the base cost
    c0 = cfg["COST"]
    cl = {}
    for m in (1.5, 2.0, 3.0):
        cl[f"cost x{m} ({100 * c0 * m:.1f}% a side)"] = dict(COST=c0 * m)
        go(list(cl)[-1], **cl[list(cl)[-1]])
    t4 = table(list(cl))
    tri = tri_proxy(f["bench"], cfg).reindex(base.index).ffill()
    tri_c = _cagr(tri / tri.iloc[0])
    print("\n=== TEST 4: COSTS AT 1.5x, 2x, 3x THE BASE ===")
    print(t4[["CAGR %", "Max DD %", "Sharpe", "dCAGR", "dWorst fall"]].round(2).to_string())
    worst_c = t4["CAGR %"].iloc[-1]
    print(f"Nifty 500 + 1.2% dividends over the same days: {tri_c:.2f}% a year (stand-in for the real index return)")
    marks.append(("4 Survives 3x costs", f"{worst_c:.1f}% at {100 * c0 * 3:.1f}% a side vs {tri_c:.1f}% for the index",
                  "PASS" if worst_c > tri_c else "FAIL", "mark: still above the index total-return stand-in"))

    # ---- TEST 5: can a Rs 50,000 account really follow it? (one share must fit the slot)
    slot = cfg["ACCOUNT"] / cfg["N"]
    aff = {f"price cap Rs {slot:,.0f} (one share fits the slot)": dict(MAX_PRICE=slot),
           f"price cap Rs {2 * slot:,.0f}": dict(MAX_PRICE=2 * slot),
           f"5 stocks, cap Rs {cfg['ACCOUNT'] / 5:,.0f}": dict(N=5, EXIT_RANK=10, SECTOR_CAP=2, MAX_PRICE=cfg["ACCOUNT"] / 5)}
    for k, v in aff.items():
        go(k, **v)
    t5 = table(list(aff))
    print("\n=== TEST 5: STOCKS YOU CANNOT AFFORD WITH THIS ACCOUNT ===")
    print(t5[["CAGR %", "Max DD %", "Sharpe", "dCAGR", "dWorst fall"]].round(2).to_string())
    tl = trade_frame(info["trade_log"], cfg)
    if len(tl):
        def px(row):
            try:
                return float(f["close"][row["symbol"]].asof(row["entry"]))
            except Exception:
                return np.nan
        tl["price at entry"] = tl.apply(px, axis=1)
        top = tl.sort_values("ret_pct", ascending=False).head(12)[["symbol", "entry", "exit", "ret_pct", "price at entry"]].copy()
        top["fits the slot"] = top["price at entry"] <= slot
        print("The 12 biggest winners, and whether one share fitted the slot:")
        print(top.round(1).to_string(index=False))
    first = t5.iloc[0]
    marks.append(("5 Small account can follow", f"price-capped plan {first['CAGR %']:.1f}% / {first['Max DD %']:.1f}% vs {bl['CAGR %']:.1f}% / {bl['Max DD %']:.1f}%",
                  "PASS" if first["dCAGR"] >= -2 and first["dWorst fall"] >= -3 else "FAIL",
                  "mark: within 2 points CAGR and 3 points worst fall of the plan"))

    # ---- TEST 6: sub-periods and rolling three-year windows
    cuts = [("2008-2013", "2008-01-01", "2013-12-31"), ("2014-2017", "2014-01-01", "2017-12-31"),
            ("2018-2021", "2018-01-01", "2021-12-31"), ("2022-latest", "2022-01-01", "2100-01-01")]
    bench = (f["bench"].reindex(base.index).ffill())
    rows = {}
    for name, a, b in cuts:
        e, bb = base.loc[a:b], bench.loc[a:b]
        if len(e) > 60:
            rows[name] = {"plan CAGR %": _cagr(e), "plan worst fall %": 100 * (e / e.cummax() - 1).min(),
                          "Nifty 500 CAGR %": _cagr(bb), "Nifty 500 worst fall %": 100 * (bb / bb.cummax() - 1).min()}
    print("\n=== TEST 6a: FOUR PERIODS ===")
    print(pd.DataFrame(rows).T.round(1).to_string())
    w = 756
    roll = (base / base.shift(w)) ** (252 / w) - 1
    rollb = (bench / bench.shift(w)) ** (252 / w) - 1
    ok_ = roll.notna().values & rollb.notna().values
    roll, rollb = roll[ok_], pd.Series(rollb.values[ok_], index=roll.index[ok_])
    beat_cash, beat_idx = (roll > cfg["CASH_RATE"]).mean(), float((roll.values > rollb.values).mean())
    print("\n=== TEST 6b: EVERY ROLLING THREE-YEAR WINDOW ===")
    print(f"Beat the liquid fund ({100 * cfg['CASH_RATE']:.1f}%): {beat_cash:.0%} of windows. Beat the Nifty 500 price index: {beat_idx:.0%}. "
          f"Worst window {100 * roll.min():.1f}% a year (ending {roll.idxmin().date()}); median {100 * roll.median():.1f}%.")
    marks.append(("6 Works in most 3-year windows", f"beats the liquid fund in {beat_cash:.0%} of windows; worst {100 * roll.min():.1f}% a year",
                  "PASS" if beat_cash >= 0.80 and roll.min() > 0 else "FAIL", "mark: at least 80% of windows and worst window above 0"))

    # ---- TEST 7: rebounds after big index falls (does the gate make you miss them?)
    dd = bench / bench.cummax() - 1
    grp = (dd == 0).cumsum()
    eps = []
    for _, g in dd.groupby(grp):
        if g.min() <= -0.20:
            tr_ = g.idxmin()
            k = base.index.get_loc(tr_)
            e = min(k + 126, len(base) - 1)
            if e > k:
                eps.append({"index trough": tr_.date(), "index fall %": 100 * g.min(),
                            "index next 6m %": 100 * (bench.iloc[e] / bench.iloc[k] - 1),
                            "plan next 6m %": 100 * (base.iloc[e] / base.iloc[k] - 1)})
    ep = pd.DataFrame(eps)
    print("\n=== TEST 7: THE 6 MONTHS AFTER EVERY INDEX FALL OF 20% OR MORE ===")
    if len(ep):
        ep["share of rebound captured %"] = 100 * ep["plan next 6m %"] / ep["index next 6m %"]
        print(ep.round(1).to_string(index=False))
        cap = ep["plan next 6m %"].sum() / ep["index next 6m %"].sum()
        marks.append(("7 Catches rebounds", f"captures {cap:.0%} of the index's 6-month rebound across {len(ep)} falls",
                      "PASS" if cap >= 0.5 else "FAIL", "mark: at least half"))
    else:
        print("No index fall of 20% or more in the period.")

    # ---- TEST 8: trades, whipsaw, winner dependence, tail days
    if len(tl):
        short = tl[tl["days"] <= 20]
        tot = tl["pnl_rs"].sum()
        top10 = tl.sort_values("pnl_rs", ascending=False).head(max(1, len(tl) // 10))["pnl_rs"].sum()
        print("\n=== TEST 8: TRADES AND TAILS (information) ===")
        print(f"{len(tl)} closed trades. Held 20 days or less: {len(short)} ({len(short) / len(tl):.0%}), average {short['ret_pct'].mean():.1f}%, "
              f"total P&L Rs {short['pnl_rs'].sum():,.0f}.")
        print(f"The best 10% of trades made {top10 / tot:.0%} of total profit before tax (before the tax and costs paid).")
    r_ = base.pct_change().dropna()
    wk = base.groupby(base.index.to_period("W")).last().pct_change().dropna()
    mo = base.groupby(base.index.to_period("M")).last().pct_change().dropna()
    print(f"Worst day {100 * r_.min():.1f}% ({r_.idxmin().date()}), worst week {100 * wk.min():.1f}%, worst month {100 * mo.min():.1f}% ({mo.idxmin()}).")
    print(f"Months that lost more than 5%: {(mo < -0.05).sum()} of {len(mo)}.")

    print("\n=== SUMMARY OF MARKS (set before the run) ===")
    print(pd.DataFrame(marks, columns=["test", "result", "mark", "rule"]).to_string(index=False))
    print(f"Runs added by this report: about {len(curves) - 1 + cfg['N_RANDOM']}. They were for stability and attack only; "
          "nothing here may be adopted without its own pre-written test.")
    print("Still survivor-biased (about 21% of 2008 index weight is unpriceable); use MEMBERSHIP_CSV for the fairer run.")
    pd.DataFrame(curves).to_csv("momentum_munger_curves.csv")
    return marks, curves


# =============================================================================
# v6 PART G: second attack round (MODE="munger2"): the lean plan and the tests the first round missed
# Marks are written here BEFORE any run. Nothing in this part changes the plan.
# =============================================================================
def munger2_report(data, cfg):
    pd.set_option("display.width", 250)
    f = prepare(data, cfg)
    base, info = simulate(f, cfg)
    bl = _line(base, cfg)
    marks, curves = [], {PLAN_NAME: base}

    def go(label, **chg):
        eq, inf = simulate(f, dict(cfg, **chg))
        curves[label] = eq
        print("done:", label, flush=True)
        return eq, inf

    def table(labels):
        t = pd.DataFrame({k: _line(curves[k], cfg) for k in labels}).T
        t.insert(0, "dCAGR", t["CAGR %"] - bl["CAGR %"])
        t.insert(1, "dWorst fall", t["Max DD %"] - bl["Max DD %"])
        t["dSharpe"] = t["Sharpe"] - bl["Sharpe"]
        return t

    print(f"\n=== BASELINE ===\n{pd.DataFrame({PLAN_NAME: bl}).T.round(2).to_string()}")

    # ---- TEST 9: the lean plan (remove the three rules that looked like dead weight, together)
    lean = dict(F_REL_STRENGTH=False, F_ABOVE_200=False, MAX_CIRCUIT_DAYS=63)
    go("LEAN: no relative-strength filter, no stock trend filter or exit, no circuit screen", **lean)
    go("lean minus the trend filter only (keeps relative strength and circuits)", F_ABOVE_200=False, **{})
    go("lean minus the relative-strength filter only", F_REL_STRENGTH=False)
    go("lean minus the circuit screen only", MAX_CIRCUIT_DAYS=63)
    t9 = table(list(curves)[1:])
    print("\n=== TEST 9: THE LEAN PLAN (three rules removed together) ===")
    print(t9[["CAGR %", "Max DD %", "Sharpe", "dCAGR", "dWorst fall", "dSharpe", "CAGR 1st half %", "CAGR 2nd half %"]].round(2).to_string())
    L = t9.iloc[0]
    halves_ok = (L["CAGR 1st half %"] >= bl["CAGR 1st half %"] - 1) and (L["CAGR 2nd half %"] >= bl["CAGR 2nd half %"] - 1)
    ok9 = L["dCAGR"] >= -0.5 and L["dWorst fall"] >= -1 and L["dSharpe"] >= -0.03 and halves_ok
    marks.append(("9 Lean plan is as good", f"lean {L['CAGR %']:.1f}% / {L['Max DD %']:.1f}% / Sharpe {L['Sharpe']:.2f} vs plan {bl['CAGR %']:.1f}% / {bl['Max DD %']:.1f}% / {bl['Sharpe']:.2f}",
                  "PASS" if ok9 else "FAIL", "mark: CAGR no more than 0.5 lower, worst fall no more than 1 deeper, Sharpe no more than 0.03 lower, each half within 1 point"))

    # ---- TEST 10: simple momentum and weighting alternatives (same rules, same costs)
    go("simple 12-month return as the score", RANK="ret_12m")
    go("simple 6-month return as the score", RANK="ret_6m")
    go("inverse-volatility weights (cap 15% a stock)", WEIGHTING="inv_vol", STOCK_CAP=0.15, TRIM_CAP=0.18)
    t10 = table(["simple 12-month return as the score", "simple 6-month return as the score", "inverse-volatility weights (cap 15% a stock)"])
    print("\n=== TEST 10: SIMPLER SCORES AND OTHER WEIGHTS ===")
    print(t10[["CAGR %", "Max DD %", "Sharpe", "dCAGR", "dWorst fall", "dSharpe"]].round(2).to_string())
    beats = (t10.iloc[:2]["dSharpe"] <= -0.03).all()
    marks.append(("10 Beats simple momentum", f"plan Sharpe minus simple 12m {-t10.iloc[0]['dSharpe']:+.2f}, minus simple 6m {-t10.iloc[1]['dSharpe']:+.2f}",
                  "PASS" if beats else "FAIL", "mark: plan Sharpe at least 0.03 above both simple scores"))

    # ---- TEST 11: regimes (information)
    bench = f["bench"].reindex(base.index).ffill()
    rp, rb = base.pct_change().fillna(0), bench.pct_change().fillna(0)
    up = (bench > bench.rolling(200).mean()).shift(1).fillna(False).astype(bool)
    vol = rb.rolling(63).std().shift(1) * np.sqrt(252)
    lo_, hi_ = vol.quantile(1 / 3), vol.quantile(2 / 3)
    regs = {"index above its 200-day average": up, "index below its 200-day average": ~up,
            "calm (lowest third of index volatility)": vol <= lo_, "middle volatility": (vol > lo_) & (vol <= hi_),
            "stormy (highest third of index volatility)": vol > hi_}
    rows = {}
    for k, m in regs.items():
        m = m.reindex(rp.index).fillna(False).astype(bool)
        rows[k] = {"share of days %": 100 * m.mean(), "plan % a year": 100 * rp[m].mean() * 252, "Nifty 500 % a year": 100 * rb[m].mean() * 252}
    print("\n=== TEST 11: BY MARKET REGIME (information, average yearly pace on those days) ===")
    print(pd.DataFrame(rows).T.round(1).to_string())

    # ---- TEST 12: what the portfolio really holds (correlation and industry crowding)
    tl = trade_frame(info["trade_log"], cfg)
    ret = f["ret"]
    pos = {c: j for j, c in enumerate(f["cols"])}
    month_ends = base.index[f["month_end"].reindex(base.index).fillna(False).values]
    cors, crowd, nh = [], [], []
    for d in month_ends:
        hs = tl[(tl["entry"] <= d) & (tl["exit"] > d)]["symbol"].unique().tolist()
        nh.append(len(hs))
        if len(hs) >= 3:
            w = ret.loc[:d].tail(126)[hs]
            c = w.corr().values
            cors.append(np.nanmean(c[np.triu_indices(len(hs), 1)]))
            secs = pd.Series([f["sector"][pos[h]] for h in hs]).value_counts()
            crowd.append(int(secs.iloc[0]))
    print("\n=== TEST 12: WHAT THE PORTFOLIO HOLDS (information) ===")
    if cors:
        cs = pd.Series(cors)
        print(f"Average holdings at month ends: {np.mean(nh):.1f}. Average pairwise correlation (126 days): {cs.mean():.2f}; "
              f"highest {cs.max():.2f}; above 0.5 in {(cs > 0.5).mean():.0%} of months.")
        print(f"Most stocks in one industry: average {np.mean(crowd):.1f}, hit the cap of {cfg['SECTOR_CAP']} in {(np.array(crowd) >= cfg['SECTOR_CAP']).mean():.0%} of months.")

    # ---- TEST 13: entry quality and selling too early (information, nothing adopted)
    if len(tl):
        def asof(key, r):
            try:
                return float(f[key][r["symbol"]].asof(r["entry"]))
            except Exception:
                return np.nan
        tl["r1"] = tl.apply(lambda r: asof("r1", r), axis=1)
        tl["near_high"] = tl.apply(lambda r: asof("high_52w", r), axis=1)
        print("\n=== TEST 13a: DOES BUYING AFTER A BIG RUN-UP HURT? (trades grouped by the month before the buy) ===")
        for key, label in (("r1", "return in the month before buying"), ("near_high", "closeness to the 52-week high (1 = at the high)")):
            g = tl.dropna(subset=[key])
            if len(g) > 30:
                g = g.assign(bucket=pd.qcut(g[key], 3, labels=["lowest third", "middle third", "highest third"]))
                print(f"by {label}:")
                print(g.groupby("bucket", observed=True)["ret_pct"].agg(["count", "mean", "median"]).round(1).to_string())
        idxs = f["idx"]
        after = []
        for _, r in tl.iterrows():
            k = idxs.searchsorted(r["exit"])
            if k + 60 < len(idxs):
                sp, bp = f["p"][r["symbol"]], f["bench"]
                after.append({"won": r["ret_pct"] > 0, "stock": sp.iloc[k + 60] / sp.iloc[k] - 1 if sp.iloc[k] > 0 else np.nan,
                              "index": bp.iloc[k + 60] / bp.iloc[k] - 1})
        if after:
            a = pd.DataFrame(after).dropna()
            print("\n=== TEST 13b: WHAT THE STOCKS DID IN THE 60 DAYS AFTER WE SOLD (are winners sold too early?) ===")
            print(a.groupby("won")[["stock", "index"]].mean().mul(100).round(1).rename(index={True: "sold at a profit", False: "sold at a loss"}).to_string())

    # ---- TEST 14: how many tries now? (deflated Sharpe)
    rets = {n: e.pct_change().dropna() for n, e in curves.items()}
    tries = cfg["TRIALS"] + 51 + len(curves) - 1
    ds = deflated_sharpe(rets, PLAN_NAME, cfg, tries)
    print(f"\n=== TEST 14: DEFLATED SHARPE AFTER ABOUT {tries} TRIES (20 earlier + 51 in round one + this round) ===")
    print(ds.round(3).to_string(index=False))
    loose, strict = ds.iloc[0]["chance it is real"], ds.iloc[2]["chance it is real"]
    marks.append(("14 Sharpe not a lucky pick", f"{loose:.0%} chance real at {tries} tries ({strict:.0%} strict)",
                  "PASS" if loose >= 0.95 else "FAIL", "mark: at least 95% (loose case)"))

    print("\n=== SUMMARY OF MARKS (set before the run) ===")
    print(pd.DataFrame(marks, columns=["test", "result", "mark", "rule"]).to_string(index=False))
    print("Not tested here, and why: fills at the next OPEN (no open prices in the cache), whole-share rounding, partial fills and trapped "
          "positions (no order-book data), point-in-time fundamentals (not available free). The forward paper test covers these.")
    print("Nothing here may be adopted on this report alone. A PASS on the lean plan means it may go to one paper-trading comparison, not live.")
    pd.DataFrame(curves).to_csv("momentum_munger2_curves.csv")
    return marks, curves


if __name__ == "__main__":
    if CFG["MODE"] == "selftest":          # quick check of the Screener read; no prices are downloaded
        for _s in CFG.get("SELFTEST_SYMBOLS", ["DIVISLAB"]):
            screener_selftest(_s, CFG)
        raise SystemExit
    _data = load_data(CFG)
    if CFG["MODE"] == "checks":
        checks_report(_data, CFG)
    elif CFG["MODE"] == "munger":
        munger_report(_data, CFG)
    elif CFG["MODE"] == "munger2":
        munger2_report(_data, CFG)
    elif CFG["MODE"] == "review":
        review_today(refresh_prices(_data, CFG), CFG)
    else:
        table, curves, signal, features = full_analysis(_data, CFG)
