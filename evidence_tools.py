# =============================================================================
# Evidence for the dashboard. Record only: nothing here changes a rule, a price or a trade.
#   Dataset A  data/datasets/trades.csv              one row per trade (open or closed): entry, exit, MFE, MAE, heat, holding days, P&L
#   Dataset B  data/datasets/snapshots.csv           one row per trading day: equity, cash, invested, returns, drawdown, volatility,
#              data/datasets/snapshot_positions.csv  benchmark, number of holdings, sector mix; and one row per stock per day
#   docs/evidence.json                               what the dashboard tabs show: indicator checks at every entry and exit,
#                                                    the strategy's own formulas, and the maths used to judge the strategy
# Prices: returns use ADJUSTED closes (splits, bonuses, dividends); trade values use the RAW executable prices and the ledger.
# A corporate action in the ledger (CORP_ACTION) changes the quantity, and is flagged on the trade.
# =============================================================================
import os, json, math
import numpy as np
import pandas as pd
import ohlc_tools

PLAN = dict(N=10, EXIT_RANK=20, SECTOR_CAP=3, MIN_PRICE=50.0, MIN_TRADED_CR=5.0, LIQUID_TOP=250, MAX_VOL_PCTILE=0.90,
            RS_DAYS=126, EMA_DAYS=200, GATE_DAYS=200, VOL_TARGET=0.20, CASH_RATE=0.065)
BACKTEST = dict(cagr=16.39, max_dd=-23.08, sharpe=0.65)      # the plan's backtest numbers, fixed

def _f(x, d=4):
    try:
        x = float(x)
        return round(x, d) if np.isfinite(x) else None
    except Exception:
        return None

def _sup(h, l, c):
    try:
        import momentum_v4_FINAL_frozen as v4
        return v4.supertrend_up(h, l, c, 10, 3)
    except Exception:
        return None

# ---------------------------------------------------------------- prices -------
class Prices:
    def __init__(self, folder):
        df = ohlc_tools.read_all(folder)
        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values(["symbol", "date"]).drop_duplicates(["symbol", "date"], keep="last")
        self.raw = df.pivot(index="date", columns="symbol", values="close").sort_index()
        self.adj = df.pivot(index="date", columns="symbol", values="adj_close").sort_index().where(lambda x: x > 0)
        self.adj = self.adj.fillna(self.raw)
        self.high = df.pivot(index="date", columns="symbol", values="high").sort_index()
        self.low = df.pivot(index="date", columns="symbol", values="low").sort_index()
        self.vol = df.pivot(index="date", columns="symbol", values="volume").sort_index()
        self.idx = "NIFTY500" if "NIFTY500" in self.raw.columns else None
        stk = [c for c in self.raw.columns if c != "NIFTY500"]
        p = self.adj[stk].ffill()
        r0 = p.pct_change(fill_method=None)
        big = r0.abs() > 0.5                         # the plan treats a one-day move above 50% as a data error and sets it to zero
        if big.values.any():
            idx = (1 + r0.mask(big, 0.0).fillna(0.0)).cumprod().where(p.notna())
            p = idx * (p.ffill().iloc[-1] / idx.ffill().iloc[-1])      # same last price, jump removed from the past
        self.p = p
        self.ret = p.pct_change(fill_method=None)
        self.ema200 = p.ewm(span=PLAN["EMA_DAYS"], adjust=False, min_periods=PLAN["EMA_DAYS"]).mean()
        self.sma50, self.sma150, self.sma200 = (p.rolling(w, min_periods=w).mean() for w in (50, 150, 200))
        self.r6 = p / p.shift(126) - 1
        self.r12 = p / p.shift(252) - 1
        self.vol12 = self.ret.rolling(252, min_periods=200).std() * np.sqrt(252)
        er = self.ret.where(self.ret.abs() <= 0.5)                  # the plan's own clean-up of one-day moves above 50%
        n_ok = er.notna().sum(axis=1)
        self.ew_ret = er.mean(axis=1).where(n_ok >= 100)             # equal-weight average of every stored stock, rebalanced daily
        tv = (self.raw[stk] * self.vol[stk]) / 1e7
        self.tv_short = tv.rolling(63, min_periods=40).median()
        self.tv_long = tv.rolling(126, min_periods=60).median()
        if self.idx:
            b = self.raw[self.idx].dropna()
            self.b = b
            self.b_sma200 = b.rolling(PLAN["GATE_DAYS"], min_periods=PLAN["GATE_DAYS"]).mean()
            self.b_r6 = b / b.shift(126) - 1
            self.b_ret = b.pct_change(fill_method=None)
        else:
            self.b = self.b_sma200 = self.b_r6 = self.b_ret = pd.Series(dtype=float)
        self.stk = stk

    def at(self, s, d):
        """last row at or before d"""
        d = pd.Timestamp(d)
        i = s.index.searchsorted(d, side="right") - 1
        return None if i < 0 else s.index[i]

    def val(self, frame, sym, d):
        try:
            k = self.at(frame, d)
            return None if k is None else _f(frame.at[k, sym], 6)
        except Exception:
            return None

    def supertrend(self, sym, d):
        try:
            k = self.at(self.p, d)
            h, l, c = self.high[sym], self.low[sym], self.raw[sym]
            fac = (self.p[sym] / c).ffill()
            up = _sup(h * fac, l * fac, self.p[sym].where(c.notna()))
            if up is None:
                return None
            return bool(pd.Series(up, index=self.p.index).loc[k])
        except Exception:
            return None

    def liquid_rank(self, sym, d):
        try:
            k = self.at(self.tv_long, d)
            row = self.tv_long.loc[k].dropna()
            return int(row.rank(ascending=False)[sym]), len(row)
        except Exception:
            return None, None

    def vol_pctile(self, sym, d):
        """volatility percentile among the 250 most traded stocks (the plan ranks it among the stocks that pass the earlier screens)"""
        try:
            k = self.at(self.tv_long, d)
            top = self.tv_long.loc[k].dropna().rank(ascending=False)
            top = top[top <= PLAN["LIQUID_TOP"]].index
            v = self.vol12.loc[k, top].dropna()
            return float(v.rank(pct=True)[sym])
        except Exception:
            return None

# ---------------------------------------------------------------- ledger -------
def read_ledger(folder):
    p = os.path.join(folder, "ledger.csv")
    if not os.path.exists(p):
        return pd.DataFrame()
    led = pd.read_csv(p)
    led["date"] = pd.to_datetime(led["date"])
    return led

def trades_from_ledger(led):
    """One record per trade: from the first buy of a stock until its quantity is back to zero."""
    out, cur = [], {}
    if led.empty:
        return out
    for _, r in led.sort_values("date", kind="stable").iterrows():
        s = r.get("symbol")
        if not isinstance(s, str):
            continue
        t = cur.get(s)
        if r["type"] == "FILL" and r["side"] == "BUY":
            if t is None:
                t = cur[s] = dict(symbol=s, signal_date=r.get("signal_date"), entry_date=r["date"], qty=0.0, cost=0.0, charges=0.0, ref=0.0,
                                  rank=r.get("rank"), note=str(r.get("note") or ""), sold=0.0, proceeds=0.0, realised=0.0, corp=False, exit_charges=0.0)
            q, px = float(r["qty"]), float(r["fill_price"])
            t["qty"] += q; t["cost"] += q * px; t["charges"] += float(r["charges"] or 0)
            t["ref"] += q * float(r["ref_price"] if pd.notna(r["ref_price"]) else px)
        elif r["type"] == "CORP_ACTION" and t is not None:
            t["corp"] = True
            t["qty"] += float(r["qty"] or 0)
        elif r["type"] == "FILL" and r["side"] == "SELL" and t is not None:
            q, px = float(r["qty"]), float(r["fill_price"])
            t["sold"] += q; t["proceeds"] += q * px; t["exit_charges"] += float(r["charges"] or 0)
            t["realised"] += float(r["realised_pnl"]) if pd.notna(r["realised_pnl"]) else 0.0
            t["exit_note"] = str(r.get("note") or ""); t["exit_signal"] = r.get("signal_date"); t["exit_rank"] = r.get("rank")
            t["last_sell"] = r["date"]
            if t["sold"] >= t["qty"] - 1e-9:
                t["exit_date"] = r["date"]
                out.append(dict(t, status="closed")); del cur[s]
    for s, t in cur.items():
        out.append(dict(t, status="open"))
    return out

# ---------------------------------------------------------------- checks -------
def mk(name, ok, value, rule, ref=False):
    return dict(name=name, ok=None if ok is None else bool(ok), value=value, rule=rule, ref=ref)

def entry_checks(P, sym, day, rank, picks, skipped):
    """The plan's tests on the signal day, recomputed from stored prices. ok=None means 'cannot be recomputed from stored data'."""
    d = pd.Timestamp(day)
    ch = []
    gate_c = P.val(P.b.to_frame("x"), "x", d) if len(P.b) else None
    gate_m = P.val(P.b_sma200.to_frame("x"), "x", d) if len(P.b) else None
    ch.append(mk("Market gate ON", None if gate_c is None or gate_m is None else gate_c > gate_m,
                 None if gate_c is None else f"Nifty 500 {gate_c:,.0f} vs 200-day average " + ("n/a" if gate_m is None else f"{gate_m:,.0f}"),
                 "Nifty 500 closes above its 200-day average (checked weekly)"))
    c, e = P.val(P.p, sym, d), P.val(P.ema200, sym, d)
    ch.append(mk("Closed above its 200-day EMA", None if c is None or e is None else c > e,
                 None if c is None or e is None else f"{c:,.2f} vs {e:,.2f} ({(c / e - 1) * 100:+.1f}%)", "adjusted close above the 200-day EMA: also the weekly exit line"))
    r6, b6 = P.val(P.r6, sym, d), P.val(P.b_r6.to_frame("x"), "x", d) if len(P.b) else None
    ch.append(mk("Beat the Nifty 500 over 126 days", None if r6 is None or b6 is None else r6 > b6,
                 None if r6 is None or b6 is None else f"stock {r6 * 100:+.1f}% vs index {b6 * 100:+.1f}% (gap {(r6 - b6) * 100:+.1f}%)", "6-month return above the index's (needed to buy)"))
    inpick = sym in picks
    ch.append(mk("Picked by the plan", inpick, f"rank {int(rank)} on the momentum score" if rank is not None and pd.notna(rank) else "in the pick list",
                 "rank inside the top 10 after skipping names that fail the live screens (so a rank above 10 can still be picked)"))
    raw = P.val(P.raw, sym, d)
    ch.append(mk("Price at least ₹50", None if raw is None else raw >= PLAN["MIN_PRICE"], None if raw is None else f"₹{raw:,.2f}", "close ≥ ₹50"))
    tv = P.val(P.tv_short, sym, d)
    ch.append(mk("Trades enough money", None if tv is None else tv >= PLAN["MIN_TRADED_CR"], None if tv is None else f"₹{tv:,.1f} crore a day (63-day median)", "median daily traded value ≥ ₹5 crore"))
    lr, ln = P.liquid_rank(sym, d)
    ch.append(mk("Among the 250 most traded", None if lr is None else lr <= PLAN["LIQUID_TOP"], None if lr is None else f"{lr} of {ln}", "top 250 by 6-month median traded value"))
    vp = P.vol_pctile(sym, d)
    ch.append(mk("Not in the most volatile 10%", None if vp is None else vp <= PLAN["MAX_VOL_PCTILE"], None if vp is None else f"{vp * 100:.0f}th percentile of 12-month volatility (approx.)", "12-month volatility inside the calmer 90%"))
    ch.append(mk("Circuit-hit days ≤ 5", None, "not recomputed here (the tool checked it)", "no more than 5 circuit-like days in 63"))
    sec = {}
    for p in picks.values():
        sec[p.get("sector")] = sec.get(p.get("sector"), 0) + 1
    mysec = picks.get(sym, {}).get("sector")
    ch.append(mk("Sector cap 3", None if mysec is None else sec.get(mysec, 0) <= PLAN["SECTOR_CAP"], None if mysec is None else f"{mysec}: {sec.get(mysec, 0)} of the picks", "at most 3 stocks per sector"))
    ch.append(mk("Live screens passed", sym not in (skipped or {}), "not on ASM/GSM lists, pledge and loss checks passed at signal time", "ASM/GSM, promoter pledge, loss-making"))
    # reference only: not rules of the frozen plan
    st = P.supertrend(sym, d)
    ch.append(mk("Supertrend (10,3) up", st, "reference only: the plan does not use it", "reference only", ref=True))
    s50, s150, s200 = (P.val(x, sym, d) for x in (P.sma50, P.sma150, P.sma200))
    stack = None if None in (c, s50, s150, s200) else (c > s50 > s150 > s200)
    ch.append(mk("Close > 50 > 150 > 200-day averages", stack, "reference only: the plan does not use it", "reference only", ref=True))
    return ch

def exit_checks(P, sym, day, rank_now, gate_now=None, cutoff=PLAN["EXIT_RANK"]):
    """Why a holding would be (or was) sold: the plan's three exit tests on a day."""
    d = pd.Timestamp(day)
    c, e = P.val(P.p, sym, d), P.val(P.ema200, sym, d)
    ch = [mk("Closes below its 200-day EMA at week end", None if c is None or e is None else c < e,
             None if c is None or e is None else f"{c:,.2f} vs {e:,.2f} ({(c / e - 1) * 100:+.1f}%)", "sell if the weekly close is below the line (triggered = True)")]
    ch.append(mk(f"Rank worse than {cutoff}", None if rank_now is None else rank_now > cutoff, "no rank today" if rank_now is None else f"rank {rank_now}", "sell when the momentum rank falls below the cut-off (checked at month end)"))
    gc, gm = (P.val(P.b.to_frame("x"), "x", d), P.val(P.b_sma200.to_frame("x"), "x", d)) if len(P.b) else (None, None)
    ch.append(mk("Market gate OFF", None if gc is None or gm is None else gc < gm, None if gc is None or gm is None else f"Nifty 500 {gc:,.0f} vs 200-day {gm:,.0f}", "Nifty 500 below its 200-day average: all stocks sold, money to the liquid fund"))
    return ch

# ---------------------------------------------------------------- datasets -----
def dataset_a(folder, P, led, dash, picks_by_signal, sector_of):
    rows, detail = [], []
    atr_cache = {}
    def atr_pct(sym, d):
        k = (sym, str(d.date()))
        if k in atr_cache:
            return atr_cache[k]
        try:
            h, l, c = P.high[sym], P.low[sym], P.raw[sym]
            pc = c.shift(1)
            tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
            i = c.index.searchsorted(d, side="right") - 1
            v = float(tr.iloc[max(0, i - 13):i + 1].mean() / c.iloc[i] * 100)
        except Exception:
            v = None
        atr_cache[k] = v
        return v
    equity_by_day = {r["date"]: r["value"] for r in dash.get("series", [])}
    asof = P.raw.index.max()
    for n, t in enumerate(trades_from_ledger(led), 1):
        s = t["symbol"]
        ep = t["cost"] / t["qty"] if t["qty"] else None
        qty_buy = t["cost"] / ep if ep else 0
        closed = t["status"] == "closed"
        end = t["exit_date"] if closed else asof
        last_px = (t["proceeds"] / t["sold"]) if closed and t["sold"] else P.val(P.raw, s, asof)
        w = None
        try:
            win = P.raw.index[(P.raw.index > t["entry_date"]) & (P.raw.index <= end)]
            hi = P.high[s].reindex(win); lo = P.low[s].reindex(win)
        except Exception:
            hi = lo = pd.Series(dtype=float)
        mfe = mae = None; mfe_d = mae_d = None; mfe_p = mae_p = None
        if len(hi.dropna()) and ep:
            mfe_p, mae_p = float(hi.max()), float(lo.min())
            mfe_d, mae_d = str(hi.idxmax().date()), str(lo.idxmin().date())
            mfe, mae = max((mfe_p / ep - 1) * 100, 0), min((mae_p / ep - 1) * 100, 0)
        gross_pct = (last_px / ep - 1) * 100 if (ep and last_px) else None
        eq = equity_by_day.get(str(t["entry_date"].date()))
        weight = t["cost"] / eq * 100 if eq else None
        a = atr_pct(s, t["entry_date"])
        sig = t.get("signal_date")
        pk = picks_by_signal.get(str(sig)[:10], {})
        row = dict(trade_id=f"T{n:03d}", symbol=s, sector=sector_of.get(s), status=t["status"],
                   signal_date=str(sig)[:10] if sig else None, entry_date=str(t["entry_date"].date()), entry_price=_f(ep, 2), qty=_f(t["qty"], 4),
                   entry_value=_f(t["cost"], 2), entry_charges=_f(t["charges"], 2), rank_at_entry=_f(t["rank"], 0), weight_at_entry_pct=_f(weight, 2),
                   exit_date=str(t["exit_date"].date()) if closed else None, exit_price=_f(last_px, 2) if closed else None,
                   exit_reason=(t.get("exit_note") or None) if closed else None, exit_charges=_f(t["exit_charges"], 2) if closed else None,
                   holding_days=int((end - t["entry_date"]).days), last_price=_f(last_px, 2),
                   return_pct=_f(gross_pct, 2), realised_pnl=_f(t["realised"], 2) if closed else None,
                   unrealised_pnl=None if closed else _f((last_px - ep) * t["qty"], 2) if (ep and last_px) else None,
                   mfe_pct=_f(mfe, 2), mfe_price=_f(mfe_p, 2), mfe_date=mfe_d, mae_pct=_f(mae, 2), mae_price=_f(mae_p, 2), mae_date=mae_d,
                   giveback_pct=_f((mfe_p - last_px) / mfe_p * 100, 2) if (mfe_p and last_px and mfe and mfe > 0.05) else None,
                   capture=_f(min(1.0, max(0.0, gross_pct / mfe)), 2) if (mfe and mfe >= 1.0 and gross_pct is not None) else None,
                   atr_pct_at_entry=_f(a, 2), heat_at_entry_pct=_f(weight * a / 100, 3) if (weight and a) else None,
                   corporate_action=bool(t["corp"]))
        rows.append(row)
        detail.append((t, row, pk))
    return rows, detail

def dataset_b(folder, P, led, dash, sector_of):
    dv = pd.read_csv(os.path.join(folder, "daily_value.csv"))
    dv["date"] = pd.to_datetime(dv["date"])
    dv = dv.sort_values("date").reset_index(drop=True)
    qty, rows, prow = {}, [], []
    fills = led[led["type"].isin(["FILL", "CORP_ACTION"])].sort_values("date", kind="stable") if not led.empty else led
    by_day = {d: g for d, g in fills.groupby("date")} if len(fills) else {}
    prev_eq = None; peak = None
    for _, r in dv.iterrows():
        d = r["date"]
        for _, f in by_day.get(d, pd.DataFrame()).iterrows():
            s = f["symbol"]
            if not isinstance(s, str):
                continue
            q = float(f["qty"] or 0)
            qty[s] = qty.get(s, 0.0) + (q if (f["type"] == "CORP_ACTION" or f["side"] == "BUY") else -q)
            if abs(qty[s]) < 1e-9:
                del qty[s]
        eq, cash = float(r["value"]), float(r["cash"])
        mv = {}
        for s, q in qty.items():
            px = P.val(P.raw, s, d)
            if px is None:
                px = 0.0
            mv[s] = q * px
        inv = sum(mv.values())
        for s, v in mv.items():
            ar = P.val(P.ret, s, d)
            prow.append(dict(date=str(d.date()), symbol=s, sector=sector_of.get(s), qty=_f(qty[s], 4), raw_close=P.val(P.raw, s, d), adj_close=P.val(P.adj, s, d),
                             market_value=_f(v, 2), weight_pct=_f(v / eq * 100, 2), daily_return_pct=_f(ar * 100, 3) if ar is not None else None))
        sect = {}
        for s, v in mv.items():
            sect[sector_of.get(s) or "NA"] = sect.get(sector_of.get(s) or "NA", 0.0) + v / eq * 100
        peak = eq if peak is None else max(peak, eq)
        bc = P.val(P.b.to_frame("x"), "x", d) if len(P.b) else None
        rows.append(dict(date=str(d.date()), equity=_f(eq, 2), cash=_f(cash, 2), invested=_f(inv, 2), invested_pct=_f(inv / eq * 100, 2),
                         n_holdings=len(qty), daily_return_pct=_f((eq / prev_eq - 1) * 100, 4) if prev_eq else None,
                         peak=_f(peak, 2), drawdown_pct=_f((eq / peak - 1) * 100, 4), bench_close=_f(bc, 2),
                         recon_diff=_f(eq - cash - inv, 2), sector_alloc=json.dumps({k: round(v, 1) for k, v in sorted(sect.items(), key=lambda x: -x[1])}),
                         top_holding=max(mv, key=mv.get) if mv else None))
        prev_eq = eq
    B = pd.DataFrame(rows)
    if len(B):
        b = pd.to_numeric(B["bench_close"])
        B["bench_return_pct"] = (b.pct_change() * 100).round(4)
        B["cum_return_pct"] = ((pd.to_numeric(B["equity"]) / pd.to_numeric(B["equity"]).iloc[0] - 1) * 100).round(4)
        B["bench_cum_pct"] = ((b / b.iloc[0] - 1) * 100).round(4)
        ew = [P.ew_ret.get(pd.Timestamp(d)) for d in B["date"]]
        B["ew_return_pct"] = [None if (i == 0 or v is None or not np.isfinite(v)) else round(v * 100, 4) for i, v in enumerate(ew)]
        B["ew_cum_pct"] = ((1 + pd.Series([0 if (v is None or not np.isfinite(v)) else v for v in ew]).iloc[1:].reindex(range(len(ew))).fillna(0)).cumprod() - 1).mul(100).round(4)
        B["excess_return_pct"] = (pd.to_numeric(B["daily_return_pct"]) - B["bench_return_pct"]).round(4)
        B["vol_20d_ann_pct"] = (pd.to_numeric(B["daily_return_pct"]).rolling(20, min_periods=5).std() * np.sqrt(252)).round(2)
        cols = ["date", "equity", "cash", "invested", "invested_pct", "n_holdings", "daily_return_pct", "cum_return_pct", "peak", "drawdown_pct",
                "vol_20d_ann_pct", "bench_close", "bench_return_pct", "bench_cum_pct", "ew_return_pct", "ew_cum_pct", "excess_return_pct", "top_holding", "sector_alloc", "recon_diff"]
        B = B[cols]
    return B, pd.DataFrame(prow)

# ---------------------------------------------------------------- maths --------
def _m(key, label, value, unit, formula, need=None, have=None, group="", note=""):
    ok = need is None or (have is not None and have >= need)
    return dict(key=key, label=label, value=_f(value, 4) if ok and value is not None else None, unit=unit, formula=formula, group=group, note=note,
                status="ok" if ok and value is not None else (f"needs {need} (has {have})" if not ok else "n/a"))

def maths(B, T, A_heat, led, account):
    out = []
    n = len(B)
    r = pd.to_numeric(B["daily_return_pct"]).dropna() / 100 if n else pd.Series(dtype=float)
    br = pd.to_numeric(B["bench_return_pct"]).dropna() / 100 if n else pd.Series(dtype=float)
    eq = pd.to_numeric(B["equity"]) if n else pd.Series(dtype=float)
    nd = len(r)
    rf = PLAN["CASH_RATE"] / 252
    G = "Returns"
    tot = (eq.iloc[-1] / account - 1) if n else None
    out += [_m("total", "Total return since start", tot * 100 if tot is not None else None, "%", "equity_now ÷ starting capital − 1", group=G),
            _m("cagr", "Annualised return (CAGR)", ((1 + tot) ** (252 / nd) - 1) * 100 if nd and tot is not None else None, "%", "(1 + total return)^(252 ÷ trading days) − 1", 60, nd, G, "Under 60 days an annualised number is mostly noise"),
            _m("mean_d", "Average daily return", r.mean() * 100 if nd else None, "%", "mean of daily returns", group=G),
            _m("best_d", "Best day", r.max() * 100 if nd else None, "%", "max daily return", group=G),
            _m("worst_d", "Worst day", r.min() * 100 if nd else None, "%", "min daily return", group=G),
            _m("up_days", "Up days", (r > 0).mean() * 100 if nd else None, "%", "days with a gain ÷ all days", group=G)]
    G = "Risk"
    vol = r.std() if nd > 1 else None
    dd = pd.to_numeric(B["drawdown_pct"]) if n else pd.Series(dtype=float)
    down = r[r < rf]
    out += [_m("vol_d", "Daily volatility", vol * 100 if vol else None, "%", "standard deviation of daily returns", 5, nd, G),
            _m("vol_a", "Annualised volatility", vol * math.sqrt(252) * 100 if vol else None, "%", "daily volatility × √252 (the plan targets 20%)", 20, nd, G),
            _m("dsd", "Downside deviation", math.sqrt(((np.minimum(r - rf, 0)) ** 2).mean()) * math.sqrt(252) * 100 if nd else None, "%", "√mean(min(return − daily cash rate, 0)²) × √252", 20, nd, G),
            _m("maxdd", "Worst fall from a peak (max drawdown)", dd.min() if n else None, "%", "min over days of (equity ÷ running peak − 1). Backtest: −23.08%", group=G),
            _m("curdd", "Current fall from peak", dd.iloc[-1] if n else None, "%", "equity ÷ running peak − 1", group=G),
            _m("ulcer", "Ulcer index", math.sqrt((dd ** 2).mean()) if n else None, "%", "√mean(drawdown²): depth and length of falls together", 20, n, G),
            _m("var95", "1-day loss in a bad day (95%, historical)", -np.percentile(r, 5) * 100 if nd else None, "%", "5th percentile of daily returns, sign flipped", 60, nd, G),
            _m("cvar95", "Average loss on those bad days (CVaR 95%)", -r[r <= np.percentile(r, 5)].mean() * 100 if nd >= 20 else None, "%", "mean of returns at or below the 5th percentile", 60, nd, G)]
    G = "Risk-adjusted"
    ex = r - rf
    sh = ex.mean() / ex.std() * math.sqrt(252) if nd > 2 and ex.std() > 0 else None
    so = ex.mean() / math.sqrt((np.minimum(ex, 0) ** 2).mean()) * math.sqrt(252) if nd > 2 and (np.minimum(ex, 0) ** 2).mean() > 0 else None
    cagr = ((1 + tot) ** (252 / nd) - 1) if nd and tot is not None else None
    out += [_m("sharpe", "Sharpe ratio", sh, "", "(mean daily return − daily cash rate) ÷ stdev × √252. Backtest: 0.65", 60, nd, G, "Cash rate 6.5% a year"),
            _m("sortino", "Sortino ratio", so, "", "(mean excess return) ÷ downside deviation × √252", 60, nd, G),
            _m("calmar", "Calmar ratio", cagr / abs(dd.min() / 100) if cagr is not None and n and dd.min() < 0 else None, "", "CAGR ÷ |max drawdown|", 252, nd, G, "Needs a year of data")]
    G = "Against the Nifty 500"
    both = pd.concat([r, br], axis=1, keys=["p", "b"]).dropna()
    nb = len(both)
    beta = both.cov().iloc[0, 1] / both["b"].var() if nb > 2 and both["b"].var() > 0 else None
    corr = both.corr().iloc[0, 1] if nb > 2 else None
    alpha = ((both["p"].mean() - rf) - beta * (both["b"].mean() - rf)) * 252 * 100 if beta is not None else None
    te = (both["p"] - both["b"]).std() * math.sqrt(252) * 100 if nb > 2 else None
    ir = (both["p"] - both["b"]).mean() * 252 / ((both["p"] - both["b"]).std() * math.sqrt(252)) if nb > 2 and (both["p"] - both["b"]).std() > 0 else None
    upc = both.loc[both["b"] > 0, "p"].mean() / both.loc[both["b"] > 0, "b"].mean() * 100 if (both["b"] > 0).sum() >= 3 else None
    dnc = both.loc[both["b"] < 0, "p"].mean() / both.loc[both["b"] < 0, "b"].mean() * 100 if (both["b"] < 0).sum() >= 3 else None
    bt = (pd.to_numeric(B["bench_cum_pct"]).iloc[-1]) if n else None
    ew_t = (pd.to_numeric(B["ew_cum_pct"]).iloc[-1]) if n and "ew_cum_pct" in B else None
    out += [_m("bench_total", "Nifty 500 return over the same days", bt, "%", "index close now ÷ index close at start − 1 (price index, no dividends)", group=G),
            _m("excess", "Strategy minus Nifty 500", (tot * 100 - bt) if tot is not None and bt is not None else None, "%", "total return − index return", group=G),
            _m("ew_total", "Equal-weight Nifty 500 stocks, same days", ew_t, "%", "average return of every stored stock, rebalanced daily (today's list, so it flatters the past)", group=G),
            _m("ew_excess", "Strategy minus equal-weight stocks", (tot * 100 - ew_t) if tot is not None and ew_t is not None else None, "%", "total return − equal-weight return. The fairer test of stock picking than the index", group=G),
            _m("beta", "Beta", beta, "", "covariance(strategy, index) ÷ variance(index)", 20, nb, G),
            _m("corr", "Correlation with the index", corr, "", "Pearson correlation of daily returns", 20, nb, G),
            _m("alpha", "Alpha (a year)", alpha, "%", "(mean strategy − rf) − beta × (mean index − rf), × 252", 60, nb, G),
            _m("te", "Tracking error", te, "%", "stdev(strategy − index daily) × √252", 20, nb, G),
            _m("ir", "Information ratio", ir, "", "mean(strategy − index) × 252 ÷ tracking error", 60, nb, G),
            _m("upcap", "Up-capture", upc, "%", "mean strategy return on index-up days ÷ mean index return on those days", 20, nb, G),
            _m("dncap", "Down-capture", dnc, "%", "same, on index-down days. Below 100% means the book falls less", 20, nb, G)]
    G = "Trades"
    T = pd.DataFrame(T)
    cl = T[T["status"] == "closed"] if len(T) else T
    nc = len(cl)
    win = cl[cl["realised_pnl"] > 0] if nc else cl
    los = cl[cl["realised_pnl"] <= 0] if nc else cl
    aw = win["realised_pnl"].mean() if len(win) else None
    al = los["realised_pnl"].mean() if len(los) else None
    gp, gl = (win["realised_pnl"].sum() if len(win) else 0), (-los["realised_pnl"].sum() if len(los) else 0)
    allT = T if len(T) else T
    out += [_m("n_trades", "Trades: open / closed", None, "", "count", group=G, note=f"{int((T['status'] == 'open').sum()) if len(T) else 0} open, {nc} closed"),
            _m("winrate", "Win rate", len(win) / nc * 100 if nc else None, "%", "closed trades with a profit ÷ closed trades", 30, nc, G, "Under 30 closed trades this says little"),
            _m("avgwin", "Average win", aw, "₹", "mean realised profit of winners", 30, nc, G),
            _m("avgloss", "Average loss", al, "₹", "mean realised loss of losers", 30, nc, G),
            _m("payoff", "Payoff ratio", aw / abs(al) if aw and al else None, "", "average win ÷ |average loss|", 30, nc, G),
            _m("pf", "Profit factor", gp / gl if gl else None, "", "sum of profits ÷ sum of losses", 30, nc, G),
            _m("expect", "Expectancy per trade", cl["realised_pnl"].mean() if nc else None, "₹", "mean realised P&L per closed trade", 30, nc, G),
            _m("hold", "Average holding period", T["holding_days"].mean() if len(T) else None, "days", "mean days from entry to exit (or today)", group=G),
            _m("avg_mfe", "Average best run after buy (MFE)", T["mfe_pct"].mean() if len(T) else None, "%", "mean of (highest high after entry ÷ entry − 1)", group=G),
            _m("avg_mae", "Average worst dip after buy (MAE)", T["mae_pct"].mean() if len(T) else None, "%", "mean of (lowest low after entry ÷ entry − 1)", group=G),
            _m("edge", "Edge ratio", (T["mfe_pct"].mean() / abs(T["mae_pct"].mean())) if len(T) and T["mae_pct"].mean() else None, "", "average MFE ÷ |average MAE|. Above 1 means trades run further up than down", 10, len(T), G)]
    G = "Portfolio shape"
    pos = None
    out += [_m("invested", "Invested", pd.to_numeric(B["invested_pct"]).iloc[-1] if n else None, "%", "holdings value ÷ equity", group=G)]
    if A_heat:
        st = A_heat.get("stocks", []); pt = A_heat.get("portfolio") or {}
        w = np.array([x["weight"] for x in st if x.get("weight") is not None]) / 100
        hhi = float((w ** 2).sum()) if len(w) else None
        out += [_m("hhi", "Concentration (HHI)", hhi, "", "sum of squared weights. 0.10 = ten equal stocks", group=G),
                _m("effn", "Effective number of stocks", 1 / hhi if hhi else None, "", "1 ÷ HHI", group=G),
                _m("heat", "Portfolio heat", pt.get("heat_pct"), "%", "sum of weight × 14-day ATR%", group=G),
                _m("avgcorr", "Average correlation of holdings", pt.get("avg_corr"), "", "mean pairwise correlation, 60 days", group=G),
                _m("divr", "Diversification ratio", pt.get("diversification"), "", "weighted average stock volatility ÷ portfolio volatility", group=G)]
    G = "Costs"
    if not led.empty:
        fills = led[led["type"] == "FILL"]
        traded = fills["gross"].abs().sum()
        ch = fills["charges"].sum(); sl = fills["slippage_rs"].sum()
        avg_eq = eq.mean() if n else None
        out += [_m("charges", "Charges paid", ch, "₹", "sum of brokerage, STT, exchange, SEBI, stamp, GST, DP", group=G),
                _m("slip", "Slippage paid", sl, "₹", "fill price − signal close, in rupees", group=G),
                _m("drag", "Cost drag on the account", (ch + sl) / account * 100, "%", "(charges + slippage) ÷ starting capital", group=G),
                _m("turn", "Turnover", traded / avg_eq * 100 if avg_eq else None, "%", "value bought and sold ÷ average equity", group=G)]
    return out

FORMULAS = [
    dict(name="Market gate", text="Nifty 500 close > its 200-day simple average. Checked every week. If it fails, all stocks are sold and the money goes to the liquid fund.", where="Checks tab, Charts"),
    dict(name="Stock trend", text="Dividend-adjusted close > 200-day EMA, where EMA(t) = α·close(t) + (1 − α)·EMA(t−1) and α = 2 ÷ (200 + 1). A holding is sold at the week end when it closes below it.", where="Checks tab, stock chart"),
    dict(name="Relative strength", text="(stock close ÷ stock close 126 days ago − 1) − (Nifty 500 close ÷ its close 126 days ago − 1) > 0. Needed to buy.", where="Checks tab"),
    dict(name="Momentum score", text="score = 0.5 · z( 12-month return ÷ 12-month volatility ) + 0.5 · z( 6-month return ÷ 12-month volatility ), z = (x − mean) ÷ stdev across the stocks that pass the screens. Highest score = rank 1.", where="Ranks tab"),
    dict(name="Volatility", text="12-month volatility = stdev of the last 252 daily returns × √252.", where="Ranks tab"),
    dict(name="Screens", text="price ≥ ₹50 · 63-day median traded value ≥ ₹5 crore · top 250 by 126-day median traded value · not in the most volatile 10% · at most 5 circuit-like days in 63.", where="Checks tab"),
    dict(name="Selection", text="Hold 10 stocks, at most 3 per sector. A stock already held stays until its rank is worse than 20. Equal weights, trimmed at 13%.", where="Holdings"),
    dict(name="Volatility target", text="Stock exposure = min(1, 20% ÷ portfolio volatility), the rest in the liquid fund.", where="Overview"),
    dict(name="Costs", text="0.4% each side in the model; the paper book uses Zerodha's exact charges plus slippage.", where="Maths tab"),
]

# ---------------------------------------------------------------- build --------
def build(folder, docs_dir, log=print):
    """Writes the two datasets and docs/evidence.json. Never raises."""
    try:
        if not os.path.isdir(docs_dir) or not os.path.exists(os.path.join(folder, "ledger.csv")) or not os.path.exists(os.path.join(folder, "daily_value.csv")):
            return False
        P = Prices(folder)
        led = read_ledger(folder)
        dash = json.load(open(os.path.join(folder, "dashboard.json")))
        sector_of = {h["symbol"]: h.get("sector") for h in dash.get("holdings", [])}
        sig_file = os.path.join(folder, "signals.jsonl")
        sigs = [json.loads(l) for l in open(sig_file).read().splitlines() if l.strip()] if os.path.exists(sig_file) else []
        picks_by_signal = {s["signal_date"]: dict(picks={p["symbol"]: p for p in s.get("picks", [])}, skipped=s.get("skipped", {}), gate=s.get("gate")) for s in sigs}
        for s in sigs:
            for p in s.get("picks", []):
                sector_of.setdefault(p["symbol"], p.get("sector"))
        for h in dash.get("trades", []):
            pass
        rows, detail = dataset_a(folder, P, led, dash, picks_by_signal, sector_of)
        B, PP = dataset_b(folder, P, led, dash, sector_of)
        ddir = os.path.join(folder, "datasets"); os.makedirs(ddir, exist_ok=True)
        A = pd.DataFrame(rows)
        for name, df in (("trades.csv", A), ("snapshots.csv", B), ("snapshot_positions.csv", PP)):
            path = os.path.join(ddir, name); new = df.to_csv(index=False)
            if not os.path.exists(path) or open(path).read() != new:
                open(path, "w").write(new)
        # entry / exit checks per trade
        ranks = {}
        try:
            rj = json.load(open(os.path.join(docs_dir, "ranks.json")))
            ranks = {x["symbol"]: x["rank"] for x in rj.get("rows", [])}
        except Exception:
            pass
        gate_now = bool(dash["meta"].get("gate_on"))
        asof = P.raw.index.max()
        trade_cards = []
        for t, row, pk in detail:
            sig = row["signal_date"] or row["entry_date"]
            picks = pk.get("picks", {}) if pk else {}
            if not picks:
                picks = {row["symbol"]: dict(sector=row["sector"])}
            ec = entry_checks(P, row["symbol"], sig, t.get("rank"), picks, pk.get("skipped", {}) if pk else {})
            if row["status"] == "closed":
                xd = pd.Timestamp(t.get("exit_signal") or row["exit_date"])
                xc = exit_checks(P, row["symbol"], xd, None)
                xc_day = str(xd.date())
            else:
                xc = exit_checks(P, row["symbol"], asof, ranks.get(row["symbol"]))
                xc_day = str(asof.date())
            req = [c for c in ec if not c["ref"] and c["ok"] is not None]
            trade_cards.append(dict(trade_id=row["trade_id"], symbol=row["symbol"], status=row["status"], signal_date=sig, entry_date=row["entry_date"],
                                    entry_price=row["entry_price"], exit_date=row["exit_date"], exit_reason=row["exit_reason"], note=t.get("note", ""),
                                    entry=ec, entry_pass=sum(1 for c in req if c["ok"]), entry_total=len(req),
                                    entry_failed=[c["name"] for c in req if not c["ok"]],
                                    exit=xc, exit_day=xc_day, exit_triggered=[c["name"] for c in xc if c["ok"]]))
        heat = None
        try:
            heat = json.load(open(os.path.join(docs_dir, "analytics.json"))).get("heat")
        except Exception:
            pass
        # indicator series for the charts: last 260 days for every traded stock and the index
        ind, markers = {}, {}
        n_ = 260
        syms = sorted({r["symbol"] for r in rows})
        for sym in syms:
            try:
                ix = P.p.index[-n_:]
                rs = (P.r6[sym] - P.b_r6.reindex(P.p.index)) * 100 if len(P.b) else pd.Series(np.nan, index=P.p.index)
                ind[sym] = dict(d=[str(x.date()) for x in ix], ema200=[_f(v, 2) for v in P.ema200[sym].reindex(ix)], sma50=[_f(v, 2) for v in P.sma50[sym].reindex(ix)],
                                sma150=[_f(v, 2) for v in P.sma150[sym].reindex(ix)], sma200=[_f(v, 2) for v in P.sma200[sym].reindex(ix)],
                                rs126=[_f(v, 2) for v in rs.reindex(ix)], adj=[_f(v, 2) for v in P.p[sym].reindex(ix)])
            except Exception:
                pass
        if len(P.b):
            ix = P.b.index[-n_:]
            ind["NIFTY500"] = dict(d=[str(x.date()) for x in ix], close=[_f(v, 2) for v in P.b.reindex(ix)], sma200=[_f(v, 2) for v in P.b_sma200.reindex(ix)],
                                   sma50=[_f(v, 2) for v in P.b.rolling(50, min_periods=50).mean().reindex(ix)], sma150=[_f(v, 2) for v in P.b.rolling(150, min_periods=150).mean().reindex(ix)])
        if not led.empty:
            for _, f in led[led["type"] == "FILL"].iterrows():
                markers.setdefault(f["symbol"], []).append(dict(d=str(f["date"].date()), side=f["side"], px=_f(f["fill_price"], 2), q=_f(f["qty"], 2)))
        ew = P.ew_ret.dropna().iloc[-n_:]
        ew_idx = dict(d=[str(x.date()) for x in ew.index], v=[_f(v, 3) for v in (100 * (1 + ew).cumprod())]) if len(ew) else None
        M = maths(B, rows, heat, led, float(dash["meta"]["account"]))
        recon = [r for r in B.to_dict("records") if r["recon_diff"] is not None and abs(r["recon_diff"]) > 1.0] if len(B) else []
        payload = dict(asof=str(asof.date()), updated_at=pd.Timestamp.now(tz="Asia/Kolkata").strftime("%Y-%m-%d %H:%M IST"),
                       checks=trade_cards, ew=ew_idx, ind=ind, markers=markers, formulas=FORMULAS, maths=M, backtest=BACKTEST, plan=PLAN,
                       sample=dict(days=len(B), trades=len(rows), closed=sum(1 for r in rows if r["status"] == "closed")),
                       recon=dict(ok=not recon, days=[r["date"] for r in recon]),
                       datasets=[dict(file="datasets/trades.csv", rows=len(A), what="Dataset A: one row per trade"),
                                 dict(file="datasets/snapshots.csv", rows=len(B), what="Dataset B: one row per trading day"),
                                 dict(file="datasets/snapshot_positions.csv", rows=len(PP), what="Dataset B detail: one row per stock per day")],
                       trades=rows)
        path = os.path.join(docs_dir, "evidence.json"); tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(payload, fh, allow_nan=False, separators=(",", ":"), default=str)
        os.replace(tmp, path)
        for name in ("trades.csv", "snapshots.csv", "snapshot_positions.csv"):      # the dashboard links to these
            dst = os.path.join(docs_dir, "datasets"); os.makedirs(dst, exist_ok=True)
            open(os.path.join(dst, name), "w").write(open(os.path.join(ddir, name)).read())
        log(f"Evidence written: {len(rows)} trades, {len(B)} daily snapshots, {len(PP)} position rows, {len(M)} measures")
        return True
    except Exception as e:
        import traceback; traceback.print_exc()
        log(f"Evidence skipped: {type(e).__name__}: {e}")
        return False
