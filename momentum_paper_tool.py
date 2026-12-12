# =============================================================================
# MOMENTUM v4 PAPER-TRADING TOOL  (a record and a checker: it places no orders and talks to no broker)
# =============================================================================
# What it does, each time you run it (after 6 pm IST, once prices are final):
#   1. refreshes prices with the v4 code and rebuilds the v4 signals (nothing in the strategy is re-written here);
#   2. replays every trading day since the last run: interest, fills of yesterday's orders, daily value, and, on the
#      last trading day of a week or month, the new signal and the whole-share paper orders for the next close;
#   3. appends everything to files (ledger, daily value, signals, prices used). Earlier days are never rewritten;
#   4. prints the level check (NOTE / REVIEW / STOP / STOP-RETIRE), the other triggers, and paper vs model.
# Running it twice on the same data changes nothing. Running it after a missed week simply catches up.
#
# HOW TO RUN IN COLAB (one cell each):
#   from google.colab import drive; drive.mount('/content/drive')
#   %cd /content/drive/MyDrive/MomentumPaper          # put momentum_v4_FINAL_frozen.py and this file here
#   !pip -q install yfinance beautifulsoup4 lxml
#   import os; os.environ["PAPER_MODE"] = "selftest"  # first time: synthetic-data tests, no internet needed
#   %run momentum_paper_tool.py
#   os.environ["PAPER_MODE"] = "run"                  # then every evening after 6 pm IST (or Fridays and month end)
#   %run momentum_paper_tool.py
# Other modes: "report" (print only, no new day), "resume" (restart buying after a STOP), "backup" (zip the folder).
# Change values in PCFG below only. The strategy itself (CFG in momentum_v4_FINAL_frozen.py) is frozen: the tool stores a
# fingerprint of its rules on day 1 and refuses to run if they change.
# =============================================================================

import os, sys, io, json, math, hashlib, shutil, zipfile, datetime as dt, warnings, traceback
import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
_here = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
for _p in (_here, os.getcwd()):
    if _p not in sys.path:
        sys.path.insert(0, _p)
v4 = None
for _name in ("momentum_v4_FINAL_frozen", "momentum_v4_colab"):   # the frozen file first, then the older name
    try:
        v4 = __import__(_name)
        break
    except ImportError:
        continue
if v4 is None:
    raise SystemExit("momentum_v4_FINAL_frozen.py (or momentum_v4_colab.py) must be in the same folder as this file.")

PCFG = dict(
    MODE="run",                       # run | report | selftest | resume | backup  (PCFG_MODE set before %run overrides it)
    FOLDER="MomentumPaper",           # folder name; on Colab it is created inside DRIVE_ROOT
    DRIVE_ROOT="/content/drive/MyDrive",
    ACCOUNT=50_000,                   # paper account, Rs
    START_DATE=None,                  # None = the first signal is made from the latest close in your first run.
                                      # "YYYY-MM-DD" = signal day to start from (earlier than today = backfilled, flagged)
    FILL_RULE="close",                # close = next trading day close (backtest convention) | open | both (two books)
    SLIPPAGE=0.002,                   # against you on every buy and sell, on top of the charges below
    EXACT_CHARGES=True,               # False = flat FLAT_COST per side instead of the Zerodha schedule
    FLAT_COST=0.004,
    MODEL_COST=0.004,                 # flat cost per side used for the backtest column in paper vs model
    # Zerodha equity DELIVERY schedule. Edit here if Zerodha changes it; check against their charges calculator.
    CHARGES=dict(BROKERAGE=0.0,       # zero on delivery
                 STT=0.001,           # 0.1% on buy and on sell
                 STT_ROUND=True,      # Zerodha rounds STT to the nearest rupee (its help page says so; verify)
                 EXCH=0.0000322,      # NSE transaction charge 0.00322% (check the current figure)
                 SEBI_PER_CRORE=10.0, # Rs 10 per crore
                 IPFT_PER_CRORE=0.01, # NSE investor protection fund, as listed by Zerodha (negligible)
                 STAMP_BUY=0.00015,   # 0.015% on the buy side only
                 GST=0.18,            # on brokerage + SEBI + exchange (+ IPFT)
                 DP_PER_SELL=15.34),  # per scrip sold, any quantity (Rs 3.5 CDSL + 9.5 Zerodha + 2.34 GST)
    APPLY_TAX=True,                   # same tax treatment as the backtest (interest at slab, capital gains in April)
    DIVIDENDS=True,                   # credit dividends on the ex-date, estimated from Adj Close vs Close
    JUMP_LIMIT=0.50,                  # a one-day price move above this is logged, not trusted
    # fall from the peak value of the paper account: (level, name, what to do). From Pause_Stop_Rules_and_Monthly_Checklist.md (8 Dec 2026)
    LEVELS=[(-0.15, "NOTE", "Normal range. Write one line in your log: date, value, what the gate says."),
            (-0.30, "REVIEW", "Deeper than the tested worst fall. Do a review (Part 3). Keep following the rules unless it finds a data or execution fault."),
            (-0.35, "STOP", "Stop buying. Everything moves to the liquid fund. Restart only under the restart rule (resume)."),
            (-0.40, "STOP-RETIRE", "Hard stop. Strategy closed. Withdraw. No restart for at least 6 months.")],
    AUTO_STOP=True,                   # at the STOP level: sell everything at the next close and stop buying
    YEARS_UNDER_PEAK=3.5,             # trigger: this long below the peak (backtest longest 2.93)
    COST_ALERT=0.005,                 # trigger: costs (charges + slippage) over the last 12 months above this share of traded value
    RESTART_WAIT_DAYS=183,            # after the hard stop (-40%): no restart for at least 6 months
    RETIREMENT_MONTHS=24,             # after this long live: return below the liquid fund while the Nifty 500 is higher = retirement review
    SLIPPAGE_ALERT=0.005,             # trigger: average adverse slippage vs the signal-day close over the last fills
    SLIPPAGE_FILLS=20,
    EXTRA_WEEK_ENDS=[], EXTRA_MONTH_ENDS=[],   # "YYYY-MM-DD" days you know were the last trading day (holidays)
    MONTHLY_FILE=True,                # write reports/summary_YYYY-MM.md on the last trading day of a month
    ALLOW_RULE_CHANGE=False,          # True only if you knowingly restart with changed rules (start a new folder instead)
    REAL_LOG="real_trades.csv",       # your actual Zerodha trades: date,symbol,side,qty,price,charges,note
    SHOW_CHART=True,
    NSE=True,                         # newest index day from NSE when Yahoo is late; Yahoo stays the backup (see nse_data.py)
    DASHBOARD=True,                   # write dashboard.json for the Google Apps Script web page after every run
)
# the v4 rules that must not change while paper trading
FROZEN_KEYS = ["LIQUID_TOP", "DROP_ILLIQUID_PCT", "MIN_TRADED_CR", "MIN_PRICE", "MAX_VOL_PCTILE", "MAX_CIRCUIT_DAYS",
               "F_ABOVE_200", "STOCK_TREND", "STOCK_EXIT_CHECK", "F_ABSOLUTE", "F_REL_STRENGTH", "RS_DAYS", "RS_BUY_ONLY",
               "F_TREND_STACK", "RANK", "N", "EXIT_RANK", "WEIGHTING", "STOCK_CAP", "TRIM_CAP", "SECTOR_CAP",
               "FULL_REWEIGHT_MONTHS", "MAX_BETA", "TRAIL_STOP", "REVIEW_MONTHS", "GATE", "GATE_CHECK",
               "BUY_FILTERS_ONLY", "VOL_TARGET", "GOLD_MODE", "ST_WEEKLY", "CASH_RATE", "EXEC_DELAY", "JUMP_CLEAN",
               "PARK", "PARK_TREND", "F_QUALITY_DROP", "MAX_PLEDGE", "SHORTLIST", "SLAB", "STCG", "LTCG", "LTCG_FREE", "HIGH_NEAR", "MEMBERSHIP_CSV"]

# The frozen plan (Frozen_Plan_Spec_for_Paper_Trading.md, 8 Dec 2026). Checked at the start of every run.
FROZEN_SPEC = dict(LIQUID_TOP=250, MIN_PRICE=50.0, MIN_TRADED_CR=5.0, RANK="nse_6_12", N=10, EXIT_RANK=20, SECTOR_CAP=3,
                   WEIGHTING="equal", STOCK_CAP=0.10, TRIM_CAP=0.13, F_ABOVE_200=True, F_REL_STRENGTH=True, RS_DAYS=126,
                   RS_BUY_ONLY=True, MAX_VOL_PCTILE=0.9, MAX_CIRCUIT_DAYS=5, STOCK_EXIT_CHECK="W", GATE="ma200", GATE_CHECK="W",
                   VOL_TARGET=0.20, FULL_REWEIGHT_MONTHS=(3, 6, 9, 12), GOLD_MODE="none", PARK=None, EXEC_DELAY=0, COST=0.004,
                   APPLY_TAX=True, STCG=0.20, LTCG=0.125, LTCG_FREE=125000, SLAB=0.30, HIGH_NEAR=None, MAX_BETA=None,
                   TRAIL_STOP=None, MEMBERSHIP_CSV=None)

# ------------------------------------------------------------------ small helpers ----
def r2(x):
    return float(round(float(x) + 0.0, 2))

def D(ts):
    return str(pd.Timestamp(ts).date())

def rules_hash(cfg):
    return hashlib.sha256(json.dumps({k: cfg.get(k) for k in FROZEN_KEYS}, sort_keys=True, default=str).encode()).hexdigest()[:16]

def check_supported(cfg):
    bad = []
    if cfg.get("PARK") is not None: bad.append("PARK must be None (idle money in the liquid fund)")
    if cfg.get("GOLD_MODE") != "none": bad.append("GOLD_MODE must be 'none'")
    if cfg.get("TRAIL_STOP"): bad.append("TRAIL_STOP must be None")
    if cfg.get("EXEC_DELAY", 0) != 0: bad.append("EXEC_DELAY must be 0")
    if cfg.get("HIGH_NEAR"): bad.append("HIGH_NEAR must be None (switched off in the frozen plan)")
    if cfg.get("MEMBERSHIP_CSV"): bad.append("MEMBERSHIP_CSV must be None for the daily signal")
    if bad:
        raise RuntimeError("The paper tool supports the frozen plan only: " + "; ".join(bad))

def spec_diff(cfg):
    """Settings in the v4 file that differ from the frozen plan spec: a list of 'KEY: file value, spec value'."""
    out = []
    for k, want in FROZEN_SPEC.items():
        got = cfg.get(k)
        if (tuple(got) if isinstance(got, (list, tuple)) else got) != want:
            out.append(f"{k}: file has {got!r}, frozen plan says {want!r}")
    return out

def charges(side, gross, pc, exact=True, flat=0.0):
    """Zerodha equity delivery charges for one order. Returns a dict; 'total' is what comes off the cash."""
    z = dict(brokerage=0.0, stt=0.0, exch=0.0, sebi=0.0, ipft=0.0, stamp=0.0, gst=0.0, dp=0.0, total=0.0)
    if gross <= 0:
        return z
    if not exact:
        z["total"] = gross * flat
        return z
    c = pc["CHARGES"]
    z["brokerage"] = gross * c["BROKERAGE"]
    stt = gross * c["STT"]
    z["stt"] = float(math.floor(stt + 0.5)) if c["STT_ROUND"] else stt
    z["exch"] = gross * c["EXCH"]
    z["sebi"] = gross * c["SEBI_PER_CRORE"] / 1e7
    z["ipft"] = gross * c["IPFT_PER_CRORE"] / 1e7
    z["gst"] = c["GST"] * (z["brokerage"] + z["sebi"] + z["exch"] + z["ipft"])
    z["stamp"] = gross * c["STAMP_BUY"] if side == "BUY" else 0.0
    z["dp"] = c["DP_PER_SELL"] if side == "SELL" else 0.0
    for k in list(z):
        if k != "total":
            z[k] = r2(z[k])
    z["total"] = r2(sum(v for k, v in z.items() if k != "total"))
    return z

def expected_last_close(now=None):
    """The date whose close should be final: today after 6 pm IST on a weekday, else the previous weekday.
    Holidays are not known, so a mismatch is a warning, not an error."""
    now = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="Asia/Kolkata").tz_localize(None)
    d = now.normalize()
    if now.hour < 18 or d.weekday() >= 5:
        d -= pd.Timedelta(days=1)
    while d.weekday() >= 5:
        d -= pd.Timedelta(days=1)
    return d

# ------------------------------------------------------------------ prices ---------
class Prices:
    """Price source for one engine. basis 'p' = the v4 clean total-return index (what the backtest uses);
    basis 'close' = real rupee closes from Yahoo (Close is split-adjusted, Adj Close also dividend-adjusted)."""
    def __init__(self, f, data, basis):
        self.basis = basis
        idx, cols = f["idx"], list(f["cols"])
        if basis == "p":
            self.mat = f["p"].ffill().fillna(0).values
            self.raw = self.adj = None
        else:
            self.raw = data["Close"].reindex(idx).reindex(columns=cols).values.astype(float)
            self.adj = data["Adj Close"].reindex(idx).reindex(columns=cols).values.astype(float)
            self.ffc = f["close"].values.astype(float)

# ------------------------------------------------------------------ the engine -----
MODES = {
    "model":      dict(name="model", whole=False, exact=False, slip=False, basis="p", paise=False, div=False, live=False),
    "frac_exact": dict(name="frac_exact", whole=False, exact=True, slip=True, basis="p", paise=False, div=False, live=False),
    "frac_close": dict(name="frac_close", whole=False, exact=True, slip=True, basis="close", paise=False, div=True, live=False),
    "whole":      dict(name="whole", whole=True, exact=True, slip=True, basis="close", paise=True, div=True, live=False),
    "paper":      dict(name="paper", whole=True, exact=True, slip=True, basis="close", paise=True, div=True, live=True),
}

def new_state(account, start_i, idx, cfg):
    return dict(version=1, start_date=D(idx[start_i]), last_date=None, cash=float(account), account=float(account),
                holdings={}, sleeve={}, exposure=0.0, pending=[], peak=float(account), peak_date=D(idx[start_i]),
                stopped=False, stop_date=None, book=dict(st=0.0, lt=0.0, div=0.0), last_price={}, last_ok={},
                jump_pending={}, signal_dates=[], rules_hash=rules_hash(cfg), runs=[], levels_hit={}, held_flags={},
                backfill_before=None, fill_rule=None)

class Engine:
    """One portfolio, stepped one trading day at a time. The same code runs the persistent paper book and the
    in-memory replays used to explain paper vs model."""
    def __init__(self, f, data, cfg, pc, mode, state, lf=None, opens=None, fill_rule="close", run_id="", late_before=None):
        self.f, self.cfg, self.pc, self.m, self.s = f, cfg, pc, MODES[mode] if isinstance(mode, str) else mode, state
        self.idx, self.cols = f["idx"], list(f["cols"])
        self.pos = {c: j for j, c in enumerate(self.cols)}
        self.px = Prices(f, data, self.m["basis"])
        self.lf, self.opens, self.fill_rule, self.run_id = lf, opens, fill_rule, run_id
        self.events, self.daily, self.signals, self.pxlog, self.alerts, self.picks_rows = [], [], [], [], [], []
        self.today_px = {}
        self.gate = f["gates"][cfg["GATE"]].values
        self.late_before = late_before            # signals before this date are 'late' (made on a later run)

    # ---- bookkeeping ----
    def _paise(self, x):
        return r2(x) if self.m["paise"] else float(x)

    def ev(self, i, typ, **kw):
        row = dict(date=D(self.idx[i]), run_id=self.run_id, type=typ, symbol="", side="", qty=0.0, ref_price=np.nan,
                   fill_price=np.nan, gross=0.0, charges=0.0, stt=0.0, exch=0.0, sebi=0.0, stamp=0.0, gst=0.0, dp=0.0,
                   ipft=0.0, slippage_rs=0.0, signal_date="", signal_close=np.nan, vs_signal_pct=np.nan,
                   realised_pnl=np.nan, cash_delta=0.0, cash_after=np.nan, rank=np.nan, gate=np.nan, vol_scale=np.nan, note="")
        row.update(kw)
        row["cash_after"] = self._paise(self.s["cash"])
        self.events.append(row)

    def alert(self, i, level, kind, text):
        self.alerts.append(dict(date=D(self.idx[i]), run_id=self.run_id, level=level, kind=kind, text=text))

    def cash_add(self, x):
        self.s["cash"] = self._paise(self.s["cash"] + x)

    def held(self):
        return [c for c, h in self.s["holdings"].items() if h["qty"] > 1e-12]

    # ---- prices ----
    def price_now(self, i, sym, record=True):
        """Price used to value a holding on day i. Missing prints and one-day jumps above JUMP_LIMIT are logged and the
        last good price is kept; a jump that repeats on the next print is accepted."""
        j = self.pos[sym]
        if self.m["basis"] == "p":
            return float(self.px.mat[i, j])
        raw = self.px.raw[i, j]
        last = self.s["last_price"].get(sym)
        if not np.isfinite(raw) or raw <= 0:
            if record:
                self.alert(i, "WARNING", "MISSING PRICE", f"{sym}: no close on {D(self.idx[i])}; valued at last good price {last}")
            return last if last is not None else float("nan")
        if last is not None and abs(raw / last - 1) > self.pc["JUMP_LIMIT"]:
            pend = self.s["jump_pending"].get(sym)
            if pend is not None and abs(raw / pend - 1) < 0.10:
                if record:
                    self.s["jump_pending"].pop(sym, None)
                    self.alert(i, "WARNING", "PRICE JUMP ACCEPTED", f"{sym}: {last:.2f} -> {raw:.2f}, repeated on two prints")
                return float(raw)
            if record:
                self.s["jump_pending"][sym] = float(raw)
                self.alert(i, "WARNING", "PRICE JUMP", f"{sym}: close {raw:.2f} is {100 * (raw / last - 1):+.0f}% from {last:.2f}; "
                                                      "not trusted, valued at the last good price")
            return float(last)
        if record:
            self.s["jump_pending"].pop(sym, None)
        return float(raw)

    def mark(self, i, record=True):
        """Value of the account at the close of day i."""
        self.today_px = {}
        hv = 0.0
        for c in self.held():
            p = self.price_now(i, c, record)
            self.today_px[c] = p
            if np.isfinite(p):
                hv += self._paise(self.s["holdings"][c]["qty"] * p)
                if record and self.m["basis"] != "p":
                    ok = np.isfinite(self.px.raw[i, self.pos[c]]) and abs(p - self.px.raw[i, self.pos[c]]) < 1e-9
                    self.pxlog.append(dict(date=D(self.idx[i]), symbol=c, close=self.px.raw[i, self.pos[c]], used=p,
                                           flag="OK" if ok else "CARRIED"))
                    if ok:
                        self.s["last_price"][c] = p
                        self.s["last_ok"][c] = [D(self.idx[i]), p]
        return self._paise(self.s["cash"]) + hv, hv

    # ---- calendar ----
    def is_week_end(self, i):
        if self.cfg["GATE_CHECK"] == "M":
            return False
        if i < len(self.idx) - 1:
            return bool(self.f["week_end"].iat[i])
        return self.idx[i].weekday() == 4 or D(self.idx[i]) in self.pc["EXTRA_WEEK_ENDS"]

    def is_month_end(self, i):
        if i < len(self.idx) - 1:
            return bool(self.f["month_end"].iat[i])
        d = self.idx[i]
        return (d + pd.offsets.BDay(1)).month != d.month or D(d) in self.pc["EXTRA_MONTH_ENDS"]

    # ---- money flows ----
    def accrue(self, i):
        rate = (1 + self.cfg["CASH_RATE"]) ** (1 / 252) - 1
        if self.pc["APPLY_TAX"] and self.s["cash"] > 0:
            rate *= 1 - self.cfg["SLAB"]
        add = self._paise(self.s["cash"] * rate)
        self.cash_add(add)
        if self.m["paise"]:
            self.ev(i, "INTEREST", cash_delta=add, note="liquid fund accrual, after slab tax" if self.pc["APPLY_TAX"] else "liquid fund accrual")

    def pay_tax(self, i):
        b, c = self.s["book"], self.cfg
        st, lt = b["st"], b["lt"]
        if st < 0:
            lt, st = lt + st, 0.0
        tax = max(st, 0) * c["STCG"] + max(lt - c["LTCG_FREE"], 0) * c["LTCG"] + max(b.get("div", 0.0), 0) * c["SLAB"]
        tax = self._paise(tax)
        self.cash_add(-tax)
        if self.m["paise"] or tax:
            self.ev(i, "TAX", cash_delta=-tax, note=f"April tax: short-term gain {b['st']:,.2f}, long-term {b['lt']:,.2f}, dividends {b.get('div', 0):,.2f}")
        self.s["book"] = dict(st=0.0, lt=0.0, div=0.0)

    def dividends(self, i):
        if not self.m["div"] or not self.pc["DIVIDENDS"] or i == 0:
            return
        for c in self.held():
            j = self.pos[c]
            c0, c1, a0, a1 = self.px.raw[i - 1, j], self.px.raw[i, j], self.px.adj[i - 1, j], self.px.adj[i, j]
            if not all(np.isfinite([c0, c1, a0, a1])) or a0 <= 0 or c0 <= 0:
                continue
            ra = a1 / a0 - 1
            dps = c0 - c1 / (1 + ra)
            if dps / c0 < 0.002:
                continue
            if dps / c0 > 0.15:
                self.alert(i, "WARNING", "SUSPICIOUS DIVIDEND", f"{c}: estimated {dps:.2f}/share ({100 * dps / c0:.0f}% of price) ignored")
                continue
            qty = self.s["holdings"][c]["qty"]
            amt = self._paise(qty * dps)
            self.cash_add(amt)
            self.s["book"]["div"] = self.s["book"].get("div", 0.0) + amt
            self.ev(i, "DIVIDEND", symbol=c, qty=qty, ref_price=r2(dps), gross=amt, cash_delta=amt,
                    note="ESTIMATED from Adj Close vs Close; check against your contract note / bank credit")

    # ---- lots and fills ----
    def _add_lot(self, i, sym, qty, cpu):
        h = self.s["holdings"].setdefault(sym, dict(qty=0.0, lots=[]))
        h["qty"] += qty
        h["lots"].append([D(self.idx[i]), qty, cpu])

    def _sell_lots(self, i, sym, qty, net_per_unit):
        """FIFO. Returns realised gain; books it for the April tax."""
        h = self.s["holdings"][sym]
        left, gain = qty, 0.0
        while left > 1e-12 and h["lots"]:
            d0, u, cpu = h["lots"][0]
            take = min(u, left)
            g = take * (net_per_unit - cpu)
            gain += g
            lt = (self.idx[i] - pd.Timestamp(d0)).days > 365
            self.s["book"]["lt" if lt else "st"] += g
            h["lots"][0][1] -= take
            left -= take
            if h["lots"][0][1] <= 1e-12:
                h["lots"].pop(0)
        h["qty"] -= qty
        if h["qty"] < 1e-9:
            self.s["holdings"].pop(sym)
        return gain

    def ref_price(self, i, sym):
        """(price, source) for a fill on day i, or (None, reason)."""
        j = self.pos[sym]
        if self.m["basis"] == "p":
            return float(self.px.mat[i, j]), "p"
        raw = self.px.raw[i, j]
        if self.fill_rule == "open" and self.opens is not None:
            try:
                o = float(self.opens.at[self.idx[i], sym])
                if np.isfinite(o) and o > 0:
                    return o, "open"
            except Exception:
                pass
            if np.isfinite(raw) and raw > 0:
                self.alert(i, "WARNING", "OPEN MISSING", f"{sym}: no open price for {D(self.idx[i])}; the close was used")
                return float(raw), "close(open missing)"
            return None, "no open or close price"
        if not np.isfinite(raw) or raw <= 0:
            return None, "no close price"
        return float(raw), "close"

    def fill_pending(self, i):
        d = self.idx[i]
        keep = []
        for p in self.s["pending"]:
            if pd.Timestamp(p["signal_date"]) >= d:
                keep.append(p)
                continue
            if p["kind"] == "weights":
                self.exec_weights(i, p)
            else:
                self.exec_orders(i, p)
        self.s["pending"] = keep

    def _fill_price(self, side, ref):
        if not self.m["slip"]:
            return ref
        px = ref * (1 + self.pc["SLIPPAGE"]) if side == "BUY" else ref * (1 - self.pc["SLIPPAGE"])
        return r2(px) if self.m["paise"] else px

    def _chg(self, side, gross):
        return charges(side, gross, self.pc, self.m["exact"], self.pc["MODEL_COST"])

    def _record_fill(self, i, p, sym, side, qty, ref, fill, gross, ch, pnl, note):
        sig_close = p.get("signal_close", {}).get(sym, np.nan)
        vs = np.nan
        if sig_close and np.isfinite(sig_close) and sig_close > 0:
            vs = (fill / sig_close - 1) if side == "BUY" else (1 - fill / sig_close)
        delta = -(gross + ch["total"]) if side == "BUY" else (gross - ch["total"])
        slip_rs = abs(fill - ref) * qty
        rk = next((o.get("rank") for o in p.get("orders", []) if o["symbol"] == sym and o["side"] == side), None)
        self.ev(i, "FILL", rank=(rk if rk else np.nan), gate=p.get("gate", np.nan), vol_scale=p.get("vol_scale", np.nan), symbol=sym, side=side, qty=qty, ref_price=ref, fill_price=fill, gross=gross,
                charges=ch["total"], stt=ch["stt"], exch=ch["exch"], sebi=ch["sebi"], stamp=ch["stamp"], gst=ch["gst"],
                dp=ch["dp"], ipft=ch["ipft"], slippage_rs=r2(slip_rs), signal_date=p["signal_date"],
                signal_close=sig_close, vs_signal_pct=np.nan if np.isnan(vs) else round(100 * vs, 4), realised_pnl=pnl,
                cash_delta=delta, note=note)

    def exec_orders(self, i, p):
        """Whole-share orders made on the signal day, filled now. Sells first, then buys in rank order."""
        orders = sorted(p["orders"], key=lambda o: (o["side"] != "SELL", o.get("rank", 9999)))
        for o in orders:
            sym, side = o["symbol"], o["side"]
            ref, src = self.ref_price(i, sym)
            if ref is None:
                self.ev(i, "ORDER_FAILED", symbol=sym, side=side, qty=o["qty"], signal_date=p["signal_date"], note=f"not filled: {src}")
                self.alert(i, "WARNING", "ORDER NOT FILLED", f"{side} {o['qty']:g} {sym}: {src}")
                continue
            sc = p["signal_close"].get(sym)
            if sc and abs(ref / sc - 1) > self.pc["JUMP_LIMIT"]:
                self.ev(i, "ORDER_FAILED", symbol=sym, side=side, qty=o["qty"], ref_price=ref, signal_date=p["signal_date"],
                        note=f"not filled: price {ref:.2f} is {100 * (ref / sc - 1):+.0f}% from the signal close {sc:.2f} (split/bonus or bad print?)")
                self.alert(i, "WARNING", "ORDER NOT FILLED", f"{sym}: price jump above {self.pc['JUMP_LIMIT']:.0%} vs signal close; check by hand")
                continue
            fill = self._fill_price(side, ref)
            if side == "SELL":
                have = self.s["holdings"].get(sym, {}).get("qty", 0.0)
                q = min(o["qty"], have)
                if q <= 0:
                    self.ev(i, "ORDER_FAILED", symbol=sym, side=side, qty=o["qty"], signal_date=p["signal_date"], note="nothing to sell")
                    continue
                gross = self._paise(q * fill)
                ch = self._chg("SELL", gross)
                pnl = self._sell_lots(i, sym, q, (gross - ch["total"]) / q)
                self.cash_add(gross - ch["total"])
                self._record_fill(i, p, sym, "SELL", q, ref, fill, gross, ch, r2(pnl), o.get("why", "") + ("" if src.startswith("close") else f" [{src}]"))
            else:
                q, note = o["qty"], o.get("why", "")
                while q > 0:
                    gross = self._paise(q * fill)
                    ch = self._chg("BUY", gross)
                    if gross + ch["total"] <= self.s["cash"] + 1e-9:
                        break
                    q -= 1
                if q <= 0:
                    self.ev(i, "ORDER_FAILED", symbol=sym, side=side, qty=o["qty"], ref_price=ref, signal_date=p["signal_date"], note="not filled: not enough cash")
                    self.alert(i, "WARNING", "ORDER NOT FILLED", f"BUY {o['qty']:g} {sym}: not enough cash")
                    continue
                if q < o["qty"]:
                    note += f" [reduced from {o['qty']:g}: cash]"
                self.cash_add(-(gross + ch["total"]))
                self._add_lot(i, sym, q, (gross + ch["total"]) / q)
                self._record_fill(i, p, sym, "BUY", q, ref, fill, gross, ch, np.nan, note)

    def exec_weights(self, i, p):
        """Fractional execution, the same arithmetic as v4.simulate.execute (target weights of the account)."""
        tw = p["tw"]
        names = sorted(set(self.held()) | set(tw))
        price = {}
        for c in names:
            r, _ = self.ref_price(i, c)
            if r is not None and r > 0:
                price[c] = r
        cur = {c: self.s["holdings"][c]["qty"] for c in self.held()}
        value = self.s["cash"] + sum(cur[c] * price.get(c, self.today_px.get(c, 0.0)) for c in cur)
        delta = {}
        for c in names:
            if c not in price:
                continue
            d = tw.get(c, 0.0) * value - cur.get(c, 0.0) * price[c]
            if abs(d) < 0.0025 * value:
                d = 0.0
            if tw.get(c, 0.0) == 0 and cur.get(c, 0.0) > 0:
                d = -cur[c] * price[c]
            delta[c] = d
        for c in [c for c in names if delta.get(c, 0) < 0]:
            q = min(-delta[c] / price[c], cur[c])
            fill = self._fill_price("SELL", price[c])
            gross = q * fill
            ch = self._chg("SELL", gross)
            pnl = self._sell_lots(i, c, q, (gross - ch["total"]) / q)
            self.cash_add(gross - ch["total"])
            self._record_fill(i, p, c, "SELL", q, price[c], fill, gross, ch, pnl, "model weights")
        buys = [c for c in names if delta.get(c, 0) > 0]
        need = sum(delta[c] + self._chg("BUY", delta[c])["total"] for c in buys)
        scale = min(1.0, max(self.s["cash"], 0) / need) if need > 0 else 0.0
        for c in buys:
            amt = delta[c] * scale
            if amt <= 0:
                continue
            fill = self._fill_price("BUY", price[c])
            q = amt / fill
            ch = self._chg("BUY", amt)
            self.cash_add(-(amt + ch["total"]))
            self._add_lot(i, c, q, (amt + ch["total"]) / q)
            self._record_fill(i, p, c, "BUY", q, price[c], fill, amt, ch, np.nan, "model weights")

    # ---- corporate actions (run once before the replay, against what was stored) ----
    def corporate_actions(self, i_last):
        found = []
        for c in self.held():
            ok = self.s["last_ok"].get(c)
            if not ok:
                continue
            j = self.pos[c]
            new_old = self.px.raw[self.idx.get_indexer([pd.Timestamp(ok[0])])[0], j] if pd.Timestamp(ok[0]) in self.idx else np.nan
            if not np.isfinite(new_old) or new_old <= 0:
                continue
            r = ok[1] / new_old
            if abs(r - 1) < 0.02:
                continue
            best = None
            for n in range(1, 11):
                for m in range(1, 11):
                    if n != m and abs(r - n / m) / r < 0.015 and (best is None or n + m < best[0] + best[1]):
                        best = (n, m)
            if best is None:
                self.alert(i_last, "REVIEW", "UNEXPLAINED REVISION", f"{c}: yesterday's stored close {ok[1]:.2f} now reads {new_old:.2f} "
                           f"(x{r:.3f}); not a clean split ratio. Quantity NOT changed: check by hand.")
                continue
            h = self.s["holdings"][c]
            q0 = h["qty"]
            fac = best[0] / best[1]
            q1 = float(math.floor(q0 * fac + 1e-9)) if self.m["whole"] else q0 * fac
            frac_cash = self._paise((q0 * fac - q1) * new_old) if self.m["whole"] else 0.0
            k = q1 / (q0 * fac) if q0 * fac else 1.0
            for lot in h["lots"]:
                lot[1], lot[2] = lot[1] * fac * k, lot[2] / (fac * k)
            h["qty"] = q1
            if frac_cash:
                self.cash_add(frac_cash)
            for d_ in (self.s["last_price"], ):
                d_[c] = new_old
            self.s["last_ok"][c] = [ok[0], new_old]
            self.ev(i_last, "CORP_ACTION", symbol=c, qty=q1 - q0, ref_price=new_old, cash_delta=frac_cash,
                    note=f"price series revised x{fac:.4g} ({best[0]}:{best[1]}): quantity {q0:g} -> {q1:g}"
                         + (f", fractional entitlement Rs {frac_cash:.2f} credited" if frac_cash else ""))
            self.alert(i_last, "REVIEW", "CORPORATE ACTION", f"{c}: price history revised x{fac:.4g}; paper quantity {q0:g} -> {q1:g}. "
                       "Compare with the real corporate action (split, bonus, demerger).")
            found.append(c)
        return found

    # ---- the day ----
    def step(self, i, first=False):
        s = self.s
        if not first:
            self.accrue(i)
            if self.pc["APPLY_TAX"] and self.idx[i - 1].month == 3 and self.idx[i].month == 4:
                self.pay_tax(i)
            self.dividends(i)
            self.fill_pending(i)
        value, hv = self.mark(i)
        if value > s["peak"]:
            s["peak"], s["peak_date"] = value, D(self.idx[i])
        dd = value / s["peak"] - 1
        lvl = self.level_name(dd)
        self.daily.append(dict(date=D(self.idx[i]), cash=self._paise(s["cash"]), holdings_value=r2(hv) if self.m["paise"] else hv,
                               value=r2(value) if self.m["paise"] else value, peak=r2(s["peak"]) if self.m["paise"] else s["peak"],
                               drawdown_pct=round(100 * dd, 4), level=lvl, n_holdings=len(self.held()),
                               invested_pct=round(100 * hv / value, 2) if value else 0.0, stopped=bool(s["stopped"]),
                               gate=float(self.gate[i]), run_id=self.run_id))
        for lv, nm, what in self.pc["LEVELS"]:
            if dd <= lv and nm not in s["levels_hit"]:
                s["levels_hit"][nm] = D(self.idx[i])
                self.alert(i, nm, "FALL LEVEL", f"paper value is {100 * dd:.1f}% below its peak ({lv:.0%} level). {what}")
        if self.pc["AUTO_STOP"] and not s["stopped"] and any(dd <= lv and nm.startswith("STOP") for lv, nm, _ in self.pc["LEVELS"]):
            s["stopped"], s["stop_date"] = True, D(self.idx[i])
            s["stop_level"] = lvl
            self.alert(i, "STOP", "AUTO STOP", "buying stopped; every holding is sold at the next close and the money stays in the liquid fund. "
                       "Restart only with the resume step, after your written review (set PAPER_RESUME_REASON), and only when the gate is ON.")
            self.liquidate(i, "STOP level crossed")
        if s["stopped"] and lvl == "STOP-RETIRE":
            s["stop_level"] = "STOP-RETIRE"      # the hard stop applies even if it was crossed after the first stop
        self.signal(i, forced_start=first)
        s["last_date"] = D(self.idx[i])
        return value

    def level_name(self, dd):
        name = ""
        for lv, nm, _ in self.pc["LEVELS"]:
            if dd <= lv:
                name = nm
        return name

    def liquidate(self, i, why):
        held = self.held()
        if not held:
            return
        key = D(self.idx[i])
        sc = {c: float(self.f["close"].iloc[i][c]) for c in held}
        if self.m["whole"]:
            orders = [dict(symbol=c, side="SELL", qty=self.s["holdings"][c]["qty"], why=why, rank=0) for c in held]
            self.s["pending"].append(dict(signal_date=key, kind="orders", orders=orders, signal_close=sc))
        else:
            self.s["pending"].append(dict(signal_date=key, kind="weights", tw={}, signal_close=sc))
        self.s["sleeve"], self.s["exposure"] = {}, 0.0

    # ---- the signal ----
    def vol_scale(self, i, names, w):
        cfg = self.cfg
        if not (cfg["VOL_TARGET"] and len(names)):
            return 1.0
        js = [self.pos[c] for c in names]
        basket = np.nan_to_num(self.f["ret"].values[max(i - 125, 0):i + 1][:, js]) @ (np.asarray(w, float) / np.sum(w))
        vol = basket.std() * np.sqrt(252)
        return min(1.0, cfg["VOL_TARGET"] / vol) if vol > 0 else 1.0

    def choose(self, i, held, level, equity):
        """Picks with the v4 selection, then (live book) the fundamentals/surveillance filters and (whole shares) the
        'one share costs more than the slot' skip, exactly as v4.review_today does."""
        f, cfg = self.f, self.cfg
        exclude, notes, flags = list(cfg["EXCLUDE"]), {}, {}
        lf = self.lf if self.m["live"] else None
        if lf is not None:
            for c, why in lf.surv.items():
                if c in self.pos:
                    exclude.append(c)
                    notes[c] = f"on NSE surveillance list ({why})"
            s_all = v4.scores(f, cfg, i, held)
            short = list(s_all.index[:cfg["SHORTLIST"]]) + [h for h in held if h not in s_all.index[:cfg["SHORTLIST"]]]
            flags = lf.flags(short)
            for c, fl in flags.items():
                if fl["reasons"]:
                    exclude.append(c)
                    notes[c] = "; ".join(fl["reasons"])
        px = f["close"].iloc[i]
        for _ in range(10):
            picks, rank, s = v4.select(f, dict(cfg, EXCLUDE=exclude), i, held)
            if lf is not None:
                need = [c for c in picks if c not in flags]
                if need:
                    got = lf.flags(need)
                    flags.update(got)
                    bad = [c for c in need if got[c]["reasons"]]
                    if bad:
                        for c in bad:
                            notes[c] = "; ".join(got[c]["reasons"])
                        exclude += bad
                        continue
            if not self.m["whole"]:
                break
            w = v4.target_weights(f, cfg, i, picks)
            each = equity * level * self.vol_scale(i, picks, w.values if len(w) else []) / cfg["N"]
            dear = [c for c in picks if c not in held and each > 0 and v4._shares(each, px[c]) < 1]
            if not dear:
                break
            for c in dear:
                notes[c] = f"one share costs Rs {px[c]:,.0f}, too much for the Rs {each:,.0f} slot"
            exclude += dear
        return picks, rank, s, flags, notes

    def signal(self, i, forced_start=False):
        f, cfg, s = self.f, self.cfg, self.s
        d = self.idx[i]
        mend, wend = self.is_month_end(i) or forced_start, self.is_week_end(i)
        key = D(d)
        if not (mend or wend) or key in s["signal_dates"]:
            return None
        s["signal_dates"].append(key)
        level = 0.0 if s["stopped"] else float(self.gate[i])
        held = self.held()
        value = self._paise(s["cash"]) + sum(self._paise(s["holdings"][c]["qty"] * self.today_px.get(c, 0.0)) for c in held
                                              if np.isfinite(self.today_px.get(c, np.nan)))
        review = mend and (d.month in cfg["REVIEW_MONTHS"] or forced_start)
        reselect = level > 0 and (review or not held)
        sleeve = pd.Series(s["sleeve"], dtype=float)
        forced, picks, rank, flags, notes, ranked = False, [], {}, {}, {}, pd.Series(dtype=float)
        if reselect:
            picks, rank, ranked, flags, notes = self.choose(i, held, level, value)
            ideal = v4.target_weights(f, cfg, i, picks)
            if idx_month(d) in cfg["FULL_REWEIGHT_MONTHS"] or not held:
                sleeve = ideal
            else:
                now = pd.Series({c: s["holdings"][c]["qty"] * self.today_px[c] for c in held}, dtype=float)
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
        elif held:
            now = pd.Series({c: s["holdings"][c]["qty"] * self.today_px[c] for c in held}, dtype=float)
            sleeve = now / now.sum() * min(sleeve.sum() or 1.0, 1.0)
            if cfg["STOCK_EXIT_CHECK"] == "W" and cfg["F_ABOVE_200"]:
                up = f["trend"][cfg["STOCK_TREND"]].iloc[i]
                broken = [c for c in held if not up[c]]
                if broken:
                    sleeve = sleeve.drop(broken)
                    forced = True
        new_exp = level
        if cfg["VOL_TARGET"] and new_exp > 0 and len(sleeve):
            new_exp *= self.vol_scale(i, list(sleeve.index), sleeve.values)
        exposure = s["exposure"]
        changed = abs(new_exp - exposure) > 0.10 or (new_exp == 0) != (exposure == 0)
        if forced and not changed:
            new_exp = exposure
        act = reselect or changed or forced
        rec = dict(signal_date=key, kind="start" if forced_start else ("month" if mend else "week"), data_date=D(self.idx[-1]),
                   late=bool(self.late_before is not None and d < self.late_before), gate=level, stopped=bool(s["stopped"]),
                   exposure=round(float(new_exp), 4), vol_scale=round(float(new_exp / level), 4) if level > 0 else 1.0, reselect=bool(reselect), acted=bool(act), equity=round(float(value), 2),
                   picks=[], skipped=notes, backups=[], live_status=(self.lf.status() if (self.lf is not None and self.m["live"]) else ""),
                   n_held=len(held))
        if act:
            s["exposure"] = new_exp
            s["sleeve"] = {c: float(w) for c, w in sleeve.items()}
            tw = {c: float(w) * new_exp for c, w in sleeve.items()}
            sc = {c: float(f["close"].iloc[i][c]) for c in set(held) | set(tw)}
            if self.m["whole"]:
                orders = self.make_orders(i, tw, held, value, rank, sc, level, picks, flags, notes, ranked)
                if orders:
                    s["pending"].append(dict(signal_date=key, kind="orders", orders=orders, signal_close=sc))
                rec["orders"] = [f"{o['side']} {o['qty']:g} {o['symbol']}" for o in orders]
            else:
                s["pending"].append(dict(signal_date=key, kind="weights", tw=tw, signal_close=sc))
            for c in sorted(set(tw) | set(held), key=lambda c: rank.get(c, 9999)):
                rec["picks"].append(dict(symbol=c, rank=rank.get(c), weight=round(tw.get(c, 0.0), 4), held=c in held,
                                         price=sc.get(c), sector=str(f["sector"][self.pos[c]])))
            rec["backups"] = [c for c in ranked.index if c not in picks][:6] if len(ranked) else []
        for p_ in s["pending"]:
            if p_["signal_date"] == key:
                p_["gate"], p_["vol_scale"] = float(level), rec["vol_scale"]
        self.signals.append(rec)
        return rec

    def make_orders(self, i, tw, held, equity, rank, sc, level, picks, flags, notes, ranked=None):
        f, cfg, s = self.f, self.cfg, self.s
        orders = []
        rsv = v4.relative_strength(f, cfg, i)
        for c in held:
            q = s["holdings"][c]["qty"]
            if tw.get(c, 0.0) <= 0:
                why = ("STOP level crossed: all positions closed, money to the liquid fund" if s["stopped"] else
                       "market gate OFF: Nifty 500 closed below its 200-day average, everything to the liquid fund" if level == 0 else
                       notes.get(c) or self.sell_reason(i, c, rank))
                orders.append(dict(symbol=c, side="SELL", qty=q, rank=rank.get(c, 0), why=why))
            else:
                tgt = v4._shares(tw[c] * equity, sc[c])
                if tgt >= 1 and abs(q - tgt) / max(tgt, 1) > 0.25:
                    side = "BUY" if tgt > q else "SELL"
                    orders.append(dict(symbol=c, side=side, qty=float(abs(tgt - q)), rank=rank.get(c, 0) if side == "BUY" else 0,
                                       why=f"{'add' if side == 'BUY' else 'trim'} to about {tgt:g} shares: position size drifted more than 25% from its target weight"))
        for c, w in sorted(tw.items(), key=lambda kv: rank.get(kv[0], 9999)):
            if c in held:
                continue
            q = v4._shares(w * equity, sc[c])
            if q >= 1:
                orders.append(dict(symbol=c, side="BUY", qty=float(q), rank=rank.get(c, 9999),
                                   why=self.buy_reason(i, c, rank, ranked, rsv, flags.get(c, {}))))
        return orders

    def buy_reason(self, i, c, rank, ranked, rsv, fl):
        f, cfg = self.f, self.cfg
        bits = [f"ranked {rank.get(c)} of {len(rank)} eligible stocks on momentum (6m and 12m return per unit of volatility)"]
        try:
            bits.append(f"6-month return {f['r6'].iloc[i][c]:+.0%}, 12-month {f['r12'].iloc[i][c]:+.0%}")
            bits.append(f"beat the Nifty 500 by {float(rsv[c]):+.0%} over {cfg['RS_DAYS']} days")
            if bool(f["trend"][cfg["STOCK_TREND"]][c].iat[i]):
                bits.append("closed above its 200-day EMA")
        except Exception:
            pass
        bits.append(f"{f['sector'][self.pos[c]]}; market gate ON")
        if pd.notna(fl.get("pledged", np.nan)):
            bits.append(f"promoter pledge {fl['pledged']:.0f}%")
        return "; ".join(bits)

    def sell_reason(self, i, c, rank):
        up = bool(self.f["trend"][self.cfg["STOCK_TREND"]][c].iat[i])
        if not up:
            return "closed below its 200-day EMA at the week/month end: trend broken, exit rule"
        rk = rank.get(c)
        if rk is None:
            return "no longer passes the buy filters (liquidity, volatility, circuit or relative-strength screen)"
        if rk > self.cfg["EXIT_RANK"]:
            return f"momentum rank fell to {rk}, below the keep limit {self.cfg['EXIT_RANK']}"
        return f"industry limit ({self.cfg['SECTOR_CAP']} per industry) or no free slot; rank {rk}"

def idx_month(d):
    return pd.Timestamp(d).month

# ------------------------------------------------------------------ live filters ----
class LiveFilters:
    """Fundamentals (Screener) and surveillance (NSE) checks. Any failure is logged as NOT CHECKED and never blocks the run."""
    def __init__(self, cfg, getter=None, surv_session=None):
        self.cfg, self.getter, self.problems = cfg, getter, []
        self.surv, self.surv_status = {}, "ASM/GSM: NOT CHECKED"
        try:
            self.surv, self.surv_status = v4.load_surveillance(cfg, session=surv_session)
        except Exception as e:
            self.problems.append(f"NSE ASM/GSM: NOT CHECKED ({type(e).__name__}: {e})")
            self.surv_status = f"ASM/GSM: NOT CHECKED ({type(e).__name__})"
        if "NOT CHECKED" in str(self.surv_status).upper():
            self.problems.append(str(self.surv_status))
        self.cache = {}

    def flags(self, syms):
        todo = [s for s in syms if s not in self.cache]
        if todo:
            fund = {}
            if self.cfg["FUND_SOURCE"] != "none":
                try:
                    fund = v4.load_fundamentals(todo, self.cfg, getter=self.getter, verbose=False)
                except Exception as e:
                    self.problems.append(f"Screener: NOT CHECKED for {len(todo)} names ({type(e).__name__}: {e})")
            for s in todo:
                try:
                    fl = v4.fund_flags(fund.get(s), self.cfg)
                except Exception as e:
                    fl = {"reasons": [], "note": f"NOT CHECKED ({type(e).__name__})", "pledged": np.nan, "roe": np.nan, "de": np.nan}
                if not fund.get(s):
                    fl["note"] = "NOT CHECKED: no Screener data"
                self.cache[s] = fl
        return {s: self.cache[s] for s in syms}

    def status(self):
        unchecked = sum(1 for v in self.cache.values() if str(v.get("note", "")).startswith("NOT CHECKED"))
        txt = str(self.surv_status)
        if unchecked:
            txt += f" | Screener: {unchecked} names NOT CHECKED"
        return txt + (" | " + "; ".join(self.problems) if self.problems and "NOT CHECKED" not in txt else "")

# ------------------------------------------------------------------ storage --------
LEDGER_COLS = ["date", "run_id", "type", "symbol", "side", "qty", "ref_price", "fill_price", "gross", "charges", "stt", "exch",
               "sebi", "stamp", "gst", "dp", "ipft", "slippage_rs", "signal_date", "signal_close", "vs_signal_pct",
               "realised_pnl", "cash_delta", "cash_after", "rank", "gate", "vol_scale", "note"]
DAILY_COLS = ["date", "cash", "holdings_value", "value", "peak", "drawdown_pct", "level", "n_holdings", "invested_pct",
              "stopped", "gate", "run_id"]
PX_COLS = ["date", "symbol", "close", "used", "flag"]
ALERT_COLS = ["date", "run_id", "level", "kind", "text"]
PICK_COLS = ["signal_date", "symbol", "rank", "held", "weight", "price", "sector"]

class Store:
    def __init__(self, folder):
        self.dir = folder
        os.makedirs(folder, exist_ok=True)
        j = lambda n: os.path.join(folder, n)
        self.state, self.ledger, self.daily, self.pxf = j("state.json"), j("ledger.csv"), j("daily_value.csv"), j("prices_used.csv")
        self.alerts, self.signals, self.picks = j("alerts.csv"), j("signals.jsonl"), j("signal_picks.csv")

    def load(self):
        if not os.path.exists(self.state):
            return None
        with open(self.state) as fh:
            return json.load(fh)

    def save(self, st):
        tmp = self.state + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(st, fh, indent=1, default=str)
        os.replace(tmp, self.state)

    def append(self, path, rows, cols):
        if not rows:
            return
        df = pd.DataFrame(rows).reindex(columns=cols)
        df.to_csv(path, mode="a", header=not os.path.exists(path), index=False)

    def recover(self, st):
        """A run that stopped half-way leaves rows dated after state.last_date. Drop them (state is written last)."""
        last = st["last_date"] if st else None
        msgs = []
        for path, col in ((self.ledger, "date"), (self.daily, "date"), (self.pxf, "date"), (self.alerts, "date"), (self.picks, "signal_date")):
            if not os.path.exists(path):
                continue
            df = pd.read_csv(path)
            keep = df[df[col] <= last] if last else df.iloc[0:0]
            if len(keep) != len(df):
                keep.to_csv(path, index=False)
                msgs.append(f"{os.path.basename(path)}: dropped {len(df) - len(keep)} rows from an interrupted run")
        if os.path.exists(self.signals):
            lines = [ln for ln in open(self.signals).read().splitlines() if ln.strip()]
            keep = [ln for ln in lines if (json.loads(ln)["signal_date"] <= last if last else False)]
            if len(keep) != len(lines):
                open(self.signals, "w").write("\n".join(keep) + ("\n" if keep else ""))
                msgs.append(f"signals.jsonl: dropped {len(lines) - len(keep)} entries from an interrupted run")
        return msgs

    def commit(self, eng, st):
        self.append(self.ledger, eng.events, LEDGER_COLS)
        self.append(self.daily, eng.daily, DAILY_COLS)
        self.append(self.pxf, eng.pxlog, PX_COLS)
        self.append(self.alerts, eng.alerts, ALERT_COLS)
        rows = []
        for sg in eng.signals:
            rows += [dict(signal_date=sg["signal_date"], **{k: p.get(k) for k in PICK_COLS[1:]}) for p in sg["picks"]]
        self.append(self.picks, rows, PICK_COLS)
        if eng.signals:
            with open(self.signals, "a") as fh:
                for sg in eng.signals:
                    fh.write(json.dumps(sg, default=str) + "\n")
        self.save(st)            # last: its last_date says which run is complete

    def read(self, which):
        p = {"ledger": self.ledger, "daily": self.daily, "px": self.pxf, "alerts": self.alerts, "picks": self.picks}[which]
        return pd.read_csv(p) if os.path.exists(p) else pd.DataFrame()

# ------------------------------------------------------------------ the run ---------
def run_book(f, data, cfg, pc, folder, rule, lf, opens, now=None, log=print):
    """Process every trading day since the last run for one book. Returns (engine, state, store, notes)."""
    store = Store(folder)
    st = store.load()
    notes = store.recover(st)
    idx = f["idx"]
    n = len(idx)
    run_id = pd.Timestamp.now().strftime("%Y%m%d-%H%M%S")
    first_time = st is None
    if first_time:
        if pc["START_DATE"]:
            i0 = int(idx.searchsorted(pd.Timestamp(pc["START_DATE"])))
            if i0 >= n:
                raise RuntimeError("START_DATE is after the last price date.")
        else:
            i0 = n - 1
        if i0 < 260:
            raise RuntimeError("Not enough price history before the start date (v4 needs 260 days).")
        st = new_state(pc["ACCOUNT"], i0, idx, cfg)
        st["fill_rule"] = rule
        st["backfill_before"] = D(idx[n - 1]) if i0 < n - 1 else None
        i_from = i0
    else:
        if st["rules_hash"] != rules_hash(cfg) and not pc["ALLOW_RULE_CHANGE"]:
            raise RuntimeError("The v4 strategy rules changed since day 1 (fingerprint differs). The paper run is frozen: "
                               "restore the rules, or start a new folder. (PCFG ALLOW_RULE_CHANGE=True overrides.)")
        i_from = int(idx.get_indexer([pd.Timestamp(st["last_date"])])[0])
        if i_from < 0:
            raise RuntimeError(f"Last processed day {st['last_date']} is not in the price data.")
    late_before = pd.Timestamp(idx[n - 1])
    eng = Engine(f, data, cfg, pc, "paper", st, lf=lf, opens=opens, fill_rule=rule, run_id=run_id, late_before=late_before)
    if first_time:
        eng.step(i_from, first=True)
        eng.ev(i_from, "INIT", cash_delta=0.0, note=f"paper account Rs {pc['ACCOUNT']:,.0f}, fill rule '{rule}', slippage {pc['SLIPPAGE']:.2%}, "
               f"{'exact Zerodha charges' if pc['EXACT_CHARGES'] else 'flat cost'}")
        eng.ev(i_from, "INIT", note=f"rules fingerprint {st['rules_hash']}")
        if st["backfill_before"]:
            eng.alert(i_from, "WARNING", "BACKFILLED START", f"start {st['start_date']} is before the last close {D(idx[n - 1])}: days up to "
                      f"{D(idx[n - 1])} are replayed from data, not made in real time")
    else:
        eng.corporate_actions(i_from)
        eng.mark(i_from, record=False)
        eng.signal(i_from)                   # a day that only now turned out to be a week/month end
    for i in range(i_from + 1, n):
        eng.step(i)
    # late signals (made on a run later than their day)
    for sg in eng.signals:
        if sg["late"] and not first_time:
            eng.alert(idx.get_indexer([pd.Timestamp(sg["signal_date"])])[0], "WARNING", "LATE SIGNAL",
                      f"the {sg['kind']}-end signal of {sg['signal_date']} was made on {D(idx[n - 1])}: real orders would have been late")
    exp = expected_last_close(now)
    if idx[n - 1] < exp:
        eng.alert(n - 1, "WARNING", "STALE PRICES", f"prices end {D(idx[n - 1])} but the last close should be {D(exp)} "
                  "(a holiday, or Yahoo has not published yet). Run again later.")
    st["runs"].append(dict(run_id=run_id, as_of=D(idx[n - 1]), ran_at=str(pd.Timestamp.now().round("s"))))
    st["runs"] = st["runs"][-200:]
    try:   # for the retirement-review trigger: liquid fund (after tax) and Nifty 500 (price + dividend stand-in) since the start
        bc = data["bench"]["Close"].dropna().sort_index()
        a0, a1 = pd.Timestamp(st["start_date"]), idx[n - 1]
        b0, b1 = float(bc.loc[:a0].iloc[-1]), float(bc.loc[:a1].iloc[-1])
        ndays = int(((idx > a0) & (idx <= a1)).sum())
        yrs = (a1 - a0).days / 365.25
        liq_r = cfg["CASH_RATE"] / 252 * ((1 - cfg["SLAB"]) if pc["APPLY_TAX"] else 1.0)
        st["bench"] = dict(nifty=b1 / b0 * (1 + cfg["BENCH_DIV"]) ** yrs - 1, liquid=(1 + liq_r) ** ndays - 1, days=(a1 - a0).days)
    except Exception:
        st["bench"] = None
    if lf is not None:
        st["held_flags"] = held_flag_check(eng, lf)
        st["live_status"] = lf.status()
    store.commit(eng, st)
    return eng, st, store, notes

def held_flag_check(eng, lf):
    """Held names that are on ASM/GSM or fail the pledge / loss-making check today: an alert (the sell happens at the next signal)."""
    out = {}
    held = eng.held()
    if not held:
        return out
    try:
        fl = lf.flags(held)
    except Exception:
        return out
    for c in held:
        why = []
        if c in lf.surv:
            why.append(f"NSE surveillance ({lf.surv[c]})")
        if fl.get(c, {}).get("reasons"):
            why += fl[c]["reasons"]
        if why:
            out[c] = "; ".join(why)
            eng.alert(len(eng.idx) - 1, "REVIEW", "HELD NAME FLAGGED", f"{c}: {out[c]}")
    return out

# ------------------------------------------------------------------ checks and reports ----
def level_status(daily):
    if not len(daily):
        return "", 0.0
    dd = daily["drawdown_pct"].iloc[-1] / 100
    name = ""
    for lv, nm, what in PCFG["LEVELS"]:
        if dd <= lv:
            name = nm
    return name, dd

def trigger_checks(store, st, pc):
    """The non-fall triggers. Returns a list of (status, name, detail)."""
    out = []
    daily, led = store.read("daily"), store.read("ledger")
    if len(daily):
        v = daily.set_index(pd.to_datetime(daily["date"]))["value"]
        under = (v.index[-1] - pd.Timestamp(st["peak_date"])).days / 365.25
        out.append(("REVIEW" if under > pc["YEARS_UNDER_PEAK"] else "ok", "Time below peak", f"{under:.2f} years (trigger {pc['YEARS_UNDER_PEAK']:.1f})"))
        yr = v.groupby(v.index.year).agg(["first", "last", "count"])
        done = yr[(yr.index < v.index[-1].year) & (yr["count"] >= 200)]
        rets = (done["last"] / done["first"] - 1)
        two = len(rets) >= 2 and rets.iloc[-1] < 0 and rets.iloc[-2] < 0
        out.append(("REVIEW" if two else "ok", "Two losing years", "last full years: " + (", ".join(f"{y}: {100 * r:+.1f}%" for y, r in rets.tail(2).items()) or "no full calendar year yet")))
    if len(led):
        yr_ago = (pd.Timestamp(led["date"].iloc[-1]) - pd.Timedelta(days=365)).strftime("%Y-%m-%d")
        f12 = led[(led["type"] == "FILL") & (led["date"] >= yr_ago)]
        traded = float(f12["gross"].sum())
        if len(f12) >= 10 and traded > 0:
            cost = float(f12["charges"].sum() + f12["slippage_rs"].sum())
            share = cost / traded
            out.append(("REVIEW" if share > pc["COST_ALERT"] else "ok", "Total costs vs the 0.5% per side model",
                        f"last 12 months: charges Rs {f12['charges'].sum():,.0f} + slippage Rs {f12['slippage_rs'].sum():,.0f} = {100 * share:.2f}% of Rs {traded:,.0f} traded "
                        f"(trigger {pc['COST_ALERT']:.1%}). Look at the flat fees on small positions"))
        else:
            out.append(("ok", "Total costs vs the 0.5% per side model", f"needs 10 fills in the last 12 months ({len(f12)} so far)"))
        fl = led[(led["type"] == "FILL") & led["vs_signal_pct"].notna()].tail(pc["SLIPPAGE_FILLS"])
        if len(fl):
            adverse = fl["vs_signal_pct"].mean() / 100
            enough = len(fl) >= pc["SLIPPAGE_FILLS"]
            out.append(("REVIEW" if (enough and adverse > pc["SLIPPAGE_ALERT"]) else "ok", "Slippage vs signal-day close",
                        f"average adverse {100 * adverse:.2f}% over the last {len(fl)} fills (trigger {pc['SLIPPAGE_ALERT']:.1%}"
                        + ("" if enough else f", needs {pc['SLIPPAGE_FILLS']} fills before it can fire") + "; includes the overnight price move)"))
    al = store.read("alerts")
    if len(al) and len(daily):
        recent = al[(al["kind"].str.contains("JUMP", na=False)) & (al["date"] >= (pd.Timestamp(daily["date"].iloc[-1]) - pd.Timedelta(days=30)).strftime("%Y-%m-%d"))]
        out.append(("REVIEW" if len(recent) else "ok", "Price jump above 50%", f"{len(recent)} in the last 30 days"))
    bm, live_days = st.get("bench"), (len(daily) and (pd.Timestamp(daily["date"].iloc[-1]) - pd.Timestamp(st["start_date"])).days) or 0
    need = pc["RETIREMENT_MONTHS"]
    if bm and live_days >= need * 30.4 and len(daily):
        mine = float(daily["value"].iloc[-1]) / st["account"] - 1
        flag = mine < bm["liquid"] and bm["nifty"] > mine
        out.append(("REVIEW" if flag else "ok", "Retirement review (after 24 months)",
                    f"paper {100 * mine:+.1f}% | liquid fund {100 * bm['liquid']:+.1f}% | Nifty 500 {100 * bm['nifty']:+.1f}% (price index + dividend stand-in)"
                    + (": below the liquid fund while the Nifty 500 is higher. Compare with the 10-14% a year planning range after real costs" if flag else "")))
    else:
        out.append(("ok", "Retirement review (after 24 months)", f"not yet: {live_days / 30.4:.0f} of {need} months live. Judge after 18 to 24 months, not sooner"))
    hf = st.get("held_flags") or {}
    out.append(("REVIEW" if hf else "ok", "ASM / GSM / pledge on held names", "; ".join(f"{k}: {v}" for k, v in hf.items()) or "none (or not checked: see live-filter line)"))
    return out

def verify_ledger(store, st, tol=0.005):
    """Rebuild cash and holdings from the ledger alone and compare with the saved state and the last daily value."""
    led, dly, px = store.read("ledger"), store.read("daily"), store.read("px")
    probs = []
    cash = float(st["account"]) + led["cash_delta"].fillna(0).sum()
    if abs(cash - st["cash"]) > tol:
        probs.append(f"cash from ledger {cash:,.2f} vs state {st['cash']:,.2f}")
    q = {}
    for _, r in led.iterrows():
        if r["type"] == "FILL":
            q[r["symbol"]] = q.get(r["symbol"], 0.0) + (r["qty"] if r["side"] == "BUY" else -r["qty"])
        elif r["type"] == "CORP_ACTION":
            q[r["symbol"]] = q.get(r["symbol"], 0.0) + r["qty"]
    q = {k: v for k, v in q.items() if abs(v) > 1e-9}
    sq = {k: h["qty"] for k, h in st["holdings"].items()}
    if set(q) != set(sq) or any(abs(q[k] - sq[k]) > 1e-6 for k in q):
        probs.append(f"holdings from ledger {q} vs state {sq}")
    if len(dly):
        last = dly["date"].iloc[-1]
        pp = px[px["date"] == last].set_index("symbol")["used"] if len(px) else pd.Series(dtype=float)
        hv = sum(r2(sq[k] * pp[k]) for k in sq if k in pp.index)
        val = r2(cash) + hv
        if abs(val - dly["value"].iloc[-1]) > tol:
            probs.append(f"cash + holdings at the last prices {val:,.2f} vs daily value {dly['value'].iloc[-1]:,.2f}")
    return probs

def comparison(f, data, cfg, pc, st, store):
    """Paper vs model, one step at a time, each step adding one real-world difference."""
    daily = store.read("daily")
    if len(daily) < 3:
        return None
    idx = f["idx"]
    i0 = int(idx.searchsorted(pd.Timestamp(st["start_date"])))
    n = len(idx)
    sim_cfg = dict(cfg, CAPITAL=pc["ACCOUNT"], BACKTEST_START=st["start_date"], COST=pc["MODEL_COST"], APPLY_TAX=pc["APPLY_TAX"])
    try:
        eq, _ = v4.simulate(f, sim_cfg)
    except Exception as e:
        why = "it needs at least 30 trading days after the start" if "Not enough price history" in str(e) else f"{type(e).__name__}: {e}"
        return dict(error=f"comparison with the backtest starts once there is enough history ({why}).")
    last = pd.Timestamp(daily["date"].iloc[-1])
    rows = [("1  Backtest model (flat cost, no slippage, fractions)", float(eq.loc[:last].iloc[-1]), "")]
    curves = {"Backtest model": eq.loc[:last]}
    steps = [("frac_exact", "2  + exact Zerodha charges and slippage", "costs"),
             ("frac_close", "3  + rupee prices and dividends (not the adjusted index)", "prices/dividends"),
             ("whole", "4  + whole shares, skip names too dear for a slot", "whole shares")]
    for m, label, why in steps:
        s2 = new_state(pc["ACCOUNT"], i0, idx, cfg)
        e2 = Engine(f, data, cfg, pc, m, s2, fill_rule="close")
        e2.step(i0, first=True)
        for i in range(i0 + 1, n):
            e2.step(i)
        dv = pd.DataFrame(e2.daily).set_index(pd.to_datetime(pd.DataFrame(e2.daily)["date"]))["value"]
        rows.append((label, float(dv.loc[:last].iloc[-1]), why))
        curves[label[3:]] = dv.loc[:last]
    paper = daily.set_index(pd.to_datetime(daily["date"]))["value"]
    rows.append(("5  Actual paper book (live filters, real fills, data as at each run)", float(paper.iloc[-1]), "live filters / data revisions / late runs"))
    curves["Paper"] = paper
    tbl = pd.DataFrame(rows, columns=["step", "value Rs", "adds"])
    tbl["return %"] = (tbl["value Rs"] / pc["ACCOUNT"] - 1) * 100
    tbl["change vs row above Rs"] = tbl["value Rs"].diff()
    return dict(table=tbl, curves=curves)

def real_vs_paper(store, pc, folder):
    path = os.path.join(folder, pc["REAL_LOG"])
    if not os.path.exists(path):
        pd.DataFrame(columns=["date", "symbol", "side", "qty", "price", "charges", "note"]).to_csv(path, index=False)
        return "A blank real-trade log was created: " + pc["REAL_LOG"] + " (fill in your actual Zerodha trades to compare them with the paper fills)."
    real = pd.read_csv(path)
    if not len(real):
        return "Real-trade log is empty: nothing to compare yet."
    led = store.read("ledger")
    fills = led[led["type"] == "FILL"].copy()
    out = []
    for _, r in real.iterrows():
        m = fills[(fills["symbol"] == str(r["symbol"]).upper()) & (fills["side"] == str(r["side"]).upper())]
        if len(m):
            m = m.assign(gap=(pd.to_datetime(m["date"]) - pd.Timestamp(r["date"])).abs()).sort_values("gap")
            p = m.iloc[0]
            out.append(dict(date=r["date"], symbol=r["symbol"], side=r["side"], real_price=r["price"], paper_fill=p["fill_price"],
                            paper_date=p["date"], real_vs_paper_pct=100 * (r["price"] / p["fill_price"] - 1) * (1 if str(r["side"]).upper() == "BUY" else -1),
                            real_charges=r.get("charges", np.nan), paper_charges=p["charges"]))
        else:
            out.append(dict(date=r["date"], symbol=r["symbol"], side=r["side"], real_price=r["price"], paper_fill=np.nan,
                            paper_date="no paper fill"))
    df = pd.DataFrame(out)
    return "REAL vs PAPER fills (positive = your real fill was worse than the paper fill):\n" + df.round(3).to_string(index=False)

def report(f, data, cfg, pc, store, st, eng=None, notes=(), lf=None, folder=None, make_chart=True, full=True):
    pd.set_option("display.width", 250, "display.max_columns", 30, "display.max_colwidth", 80)
    daily, led = store.read("daily"), store.read("ledger")
    last = daily.iloc[-1]
    idx = f["idx"]
    print("\n" + "=" * 100)
    print(f"PAPER BOOK  fill rule '{st['fill_rule']}'  |  as of {last['date']} close  |  started {st['start_date']}  |  rules {st['rules_hash']}")
    print("=" * 100)
    for m in notes:
        print("RECOVERED:", m)
    ret = last["value"] / st["account"] - 1
    name, dd = level_status(daily)
    print(f"Paper value Rs {last['value']:,.2f} (cash {last['cash']:,.2f}, holdings {last['holdings_value']:,.2f}) | return since start {100 * ret:+.2f}% | "
          f"peak Rs {last['peak']:,.2f} on {st['peak_date']} | below peak {100 * dd:.2f}%")
    print(f"LEVEL: {name or 'none'}" + (f"  ->  {dict((n_, w) for _, n_, w in pc['LEVELS']).get(name, '')}" if name else "  (no fall level crossed)"))
    if st["stopped"]:
        print(f"*** STOPPED since {st['stop_date']}: no buy orders are made. set os.environ['PAPER_RESUME_REASON'] and run resume after your written review. ***")
    hit = st.get("levels_hit") or {}
    if hit:
        print("Levels crossed so far:", ", ".join(f"{k} on {v}" for k, v in hit.items()))
    print("\nOTHER TRIGGERS")
    for s_, n_, d_ in trigger_checks(store, st, pc):
        print(f"  [{s_.upper():6}] {n_}: {d_}")
    if lf is not None or st.get("live_status"):
        print("\nLIVE FILTERS:", lf.status() if lf is not None else st["live_status"] + " (as at the last run)")
    al = store.read("alerts")
    if len(al):
        recent = al.tail(15 if full else 5)
        print("\nALERTS (latest)")
        print(recent[["date", "level", "kind", "text"]].to_string(index=False))
    if full:
        print("\nHOLDINGS at the last close")
        px = store.read("px")
        pxl = px[px["date"] == last["date"]].set_index("symbol")["used"] if len(px) else pd.Series(dtype=float)
        rows = []
        for c, h in st["holdings"].items():
            cost = sum(l[1] * l[2] for l in h["lots"])
            p = pxl.get(c, np.nan)
            rows.append(dict(symbol=c, qty=h["qty"], avg_cost=cost / h["qty"], last_close=p, value=h["qty"] * p, pnl_pct=100 * (p * h["qty"] / cost - 1),
                             weight_pct=100 * h["qty"] * p / last["value"], sector=str(f["sector"][list(f["cols"]).index(c)]) if c in list(f["cols"]) else ""))
        if rows:
            print(pd.DataFrame(rows).sort_values("value", ascending=False).round(2).to_string(index=False))
        else:
            print("  none: all money is in the liquid fund")
        print(f"  cash / liquid fund: Rs {last['cash']:,.2f}")
        print("\nORDERS WAITING FOR THE NEXT CLOSE (made from the latest signal; place nothing unless you choose to follow the paper run)")
        pend = [o for p in st["pending"] for o in p.get("orders", [])]
        if pend:
            print(pd.DataFrame(pend)[["side", "symbol", "qty", "why"]].to_string(index=False) + f"\n  (signal of {st['pending'][0]['signal_date']}, filled at the close of the next trading day)")
        elif st["pending"]:
            print("  model weights only")
        else:
            print("  none")
        sg = None
        if os.path.exists(store.signals):
            lines = [ln for ln in open(store.signals).read().splitlines() if ln.strip()]
            sg = json.loads(lines[-1]) if lines else None
        if sg:
            print(f"\nLATEST SIGNAL {sg['signal_date']} ({sg['kind']} end)  gate {'ON' if sg['gate'] > 0 else 'OFF'}  exposure {sg['exposure']:.0%}  acted={sg['acted']}  "
                  f"{'LATE' if sg['late'] else ''}")
            if sg["picks"]:
                print(pd.DataFrame(sg["picks"]).to_string(index=False))
            if sg.get("skipped"):
                print("Skipped:", "; ".join(f"{k}: {v}" for k, v in sg["skipped"].items()))
            if sg.get("backups"):
                print("Backups:", ", ".join(sg["backups"]))
            if sg.get("live_status"):
                print("Live checks:", sg["live_status"])
        print("\nRECENT FILLS")
        fl = led[led["type"] == "FILL"].tail(12)
        if len(fl):
            print(fl[["date", "symbol", "side", "qty", "ref_price", "fill_price", "gross", "charges", "vs_signal_pct", "realised_pnl", "note"]].to_string(index=False))
        tot = led[led["type"] == "FILL"]
        print(f"\nCOSTS TO DATE: charges Rs {tot['charges'].sum():,.2f} | slippage Rs {tot['slippage_rs'].sum():,.2f} | "
              f"{len(tot)} fills | total as % of the paper account {100 * (tot['charges'].sum() + tot['slippage_rs'].sum()) / st['account']:.2f}%")
        probs = verify_ledger(store, st)
        print("LEDGER CHECK:", "OK (cash, holdings and value rebuild exactly from the ledger)" if not probs else "PROBLEM: " + " | ".join(probs))
    cmp_ = comparison(f, data, cfg, pc, st, store) if full else None
    if cmp_ is not None:
        if "error" in cmp_:
            print("\nPAPER vs MODEL:", cmp_["error"])
        else:
            print("\nPAPER vs MODEL (each row adds one real-world difference; read the change column)")
            print(cmp_["table"].round(2).to_string(index=False))
            print("  The backtest cannot see live-only filters or your data on the day, so row 5 can differ from row 4 for those reasons only.")
    msg = real_vs_paper(store, pc, folder or store.dir) if full else None
    if msg:
        print("\n" + msg)
    if make_chart and full:
        chart(daily, cmp_, pc, folder or store.dir, last["date"])
    if pc["MONTHLY_FILE"] and full and len(daily):
        d_ = pd.Timestamp(last["date"])
        if (d_ + pd.offsets.BDay(1)).month != d_.month:
            monthly_md(store, st, daily, led, cmp_, pc, folder or store.dir)
    return cmp_

def chart(daily, cmp_, pc, folder, tag):
    try:
        import matplotlib
        if not os.environ.get("DISPLAY") and "google.colab" not in sys.modules:
            matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(2, 1, figsize=(11, 7), sharex=True, gridspec_kw=dict(height_ratios=[3, 2]))
        dd = daily.set_index(pd.to_datetime(daily["date"]))
        ax[0].plot(dd.index, dd["value"], lw=2, label="Paper")
        if cmp_ and "curves" in cmp_:
            m = cmp_["curves"].get("Backtest model")
            if m is not None and len(m):
                ax[0].plot(m.index, m.values, lw=1.2, ls="--", label="Backtest model")
        ax[0].set_ylabel("Rs"); ax[0].legend(); ax[0].grid(alpha=.3); ax[0].set_title("Paper account value")
        ax[1].fill_between(dd.index, dd["drawdown_pct"], 0, alpha=.4)
        for lv, nm, _ in pc["LEVELS"]:
            ax[1].axhline(100 * lv, color="grey", lw=.8, ls=":")
            ax[1].text(dd.index[0], 100 * lv, f" {nm} {lv:.0%}", va="bottom", fontsize=8)
        ax[1].set_ylabel("below peak %"); ax[1].grid(alpha=.3)
        fig.tight_layout()
        os.makedirs(os.path.join(folder, "reports"), exist_ok=True)
        path = os.path.join(folder, "reports", f"chart_{tag}.png")
        fig.savefig(path, dpi=130)
        print("Chart saved:", path)
        if pc["SHOW_CHART"]:
            try:
                plt.show()
            except Exception:
                pass
        plt.close(fig)
    except Exception as e:
        print("Chart skipped:", type(e).__name__, e)

def monthly_md(store, st, daily, led, cmp_, pc, folder):
    d_ = pd.Timestamp(daily["date"].iloc[-1])
    ym = d_.strftime("%Y-%m")
    mon = led[led["date"].str.startswith(ym)]
    fills = mon[mon["type"] == "FILL"]
    name, dd = level_status(daily)
    first = daily[daily["date"].str.startswith(ym)]["value"].iloc[0]
    lines = [f"# Paper trading summary {ym}", "", f"*As of {daily['date'].iloc[-1]} close. Paper book, fill rule '{st['fill_rule']}'. Not investment advice.*", "",
             f"- Value Rs {daily['value'].iloc[-1]:,.2f} (start of month Rs {first:,.2f}; since start {100 * (daily['value'].iloc[-1] / st['account'] - 1):+.2f}%)",
             f"- Below peak: {100 * dd:.2f}%. Level: {name or 'none'}",
             f"- Highest value so far Rs {daily['peak'].iloc[-1]:,.2f} (on {st['peak_date']}); fall from it {100 * dd:.2f}%",
             f"- Total costs paid so far: charges Rs {led[led['type'] == 'FILL']['charges'].sum():,.2f} + slippage Rs {led[led['type'] == 'FILL']['slippage_rs'].sum():,.2f}",
             f"- Fills this month: {len(fills)} (buys {int((fills['side'] == 'BUY').sum())}, sells {int((fills['side'] == 'SELL').sum())})",
             f"- Charges Rs {fills['charges'].sum():,.2f}; slippage Rs {fills['slippage_rs'].sum():,.2f}",
             f"- Realised P&L on sells Rs {fills['realised_pnl'].sum():,.2f}", ""]
    if len(fills):
        lines += ["## Fills", "", "| date | symbol | side | qty | fill | charges |", "|---|---|---|---|---|---|"]
        lines += [f"| {r.date} | {r.symbol} | {r.side} | {r.qty:g} | {r.fill_price:.2f} | {r.charges:.2f} |" for r in fills.itertuples()]
        lines.append("")
    al = store.read("alerts")
    al = al[al["date"].str.startswith(ym)] if len(al) else al
    if len(al):
        lines += ["## Alerts", ""] + [f"- {r.date} [{r.level}] {r.kind}: {r.text}" for r in al.itertuples()] + [""]
    lines += ["## Triggers", ""] + [f"- [{s_}] {n_}: {d__}" for s_, n_, d__ in trigger_checks(store, st, pc)] + [""]
    if cmp_ and "table" in cmp_:
        lines += ["## Paper vs model", "", cmp_["table"].round(2).to_markdown(index=False) if hasattr(cmp_["table"], "to_markdown") and _has_tab() else cmp_["table"].round(2).to_string(index=False), ""]
    os.makedirs(os.path.join(folder, "reports"), exist_ok=True)
    path = os.path.join(folder, "reports", f"summary_{ym}.md")
    with open(path, "w") as fh:
        fh.write("\n".join(lines))
    print("Monthly summary written:", path, "(download a backup of the folder too: PCFG_MODE='backup')")

def _has_tab():
    try:
        import tabulate  # noqa
        return True
    except Exception:
        return False

def backup(folder):
    out = os.path.join(os.path.dirname(os.path.abspath(folder)), f"{os.path.basename(folder)}_backup_{pd.Timestamp.today().strftime('%Y%m%d')}.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(folder):
            for fn in files:
                if not fn.endswith(".pkl"):
                    z.write(os.path.join(root, fn), os.path.relpath(os.path.join(root, fn), os.path.dirname(folder)))
    print("Backup written:", out)
    try:
        from google.colab import files as cf
        cf.download(out)
    except Exception:
        pass
    return out


# ------------------------------------------------------------------ dashboard export -----
def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.bool_, bool)):
        return bool(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else round(float(o), 4)
    if o is pd.NaT:
        return None
    return o

def build_dashboard(f, data, cfg, pc, store, st, cmp_=None, lf=None):
    """Everything the web dashboard shows, as plain JSON-safe data."""
    daily, led, alerts = store.read("daily"), store.read("ledger"), store.read("alerts")
    idx, close = f["idx"], f["close"]
    last = daily.iloc[-1]
    d_last = pd.Timestamp(last["date"])
    iL = int(idx.get_indexer([d_last])[0])
    val = daily.set_index(pd.to_datetime(daily["date"]))["value"]

    def ref_val(kind):
        if kind == "day":
            return float(val.iloc[-2]) if len(val) > 1 else float(val.iloc[0])
        per = {"week": "W", "month": "M"}[kind]
        prev = val[val.index.to_period(per) < d_last.to_period(per)]
        return float(prev.iloc[-1]) if len(prev) else float(val.iloc[0])

    kpi = {}
    for k in ("day", "week", "month"):
        r = ref_val(k)
        kpi[k] = dict(abs=float(last["value"]) - r, pct=100 * (float(last["value"]) / r - 1) if r else 0.0)
    kpi["since_start"] = dict(abs=float(last["value"]) - st["account"], pct=100 * (float(last["value"]) / st["account"] - 1))

    def ref_pos(kind):
        if kind == "day":
            return iL - 1
        per = {"week": "W", "month": "M"}[kind]
        cur = idx[iL].to_period(per)
        ok = np.where(idx.to_period(per) < cur)[0]
        return int(ok[-1]) if len(ok) else 0

    refs = {k: ref_pos(k) for k in ("day", "week", "month")}
    pxu = store.read("px")
    pxl = pxu[pxu["date"] == last["date"]].set_index("symbol")["used"] if len(pxu) else pd.Series(dtype=float)
    fills = led[led["type"] == "FILL"] if len(led) else led
    holdings = []
    for c, h in st["holdings"].items():
        qty = h["qty"]
        cost = sum(l[1] * l[2] for l in h["lots"])
        avg = cost / qty if qty else np.nan
        first = min(l[0] for l in h["lots"]) if h["lots"] else last["date"]
        p = float(pxl.get(c, close.iloc[iL][c]))
        row = dict(symbol=c, qty=qty, avg_cost=avg, last=p, value=qty * p, first_buy=first,
                   total_pnl=qty * p - cost, total_pct=100 * (qty * p / cost - 1) if cost else 0.0,
                   sector=str(f["sector"][list(f["cols"]).index(c)]) if c in list(f["cols"]) else "")
        for k, rp in refs.items():
            ref_date = idx[rp]
            refp = float(close.iloc[rp][c]) if c in close.columns else np.nan
            if pd.Timestamp(first) > ref_date or not np.isfinite(refp):
                refp = avg                       # bought inside the period: measured from the buy price
            row[f"{k}_pnl"] = qty * (p - refp)
            row[f"{k}_pct"] = 100 * (p / refp - 1) if refp else 0.0
        b = fills[(fills["symbol"] == c) & (fills["side"] == "BUY")] if len(fills) else fills
        row["reason"] = str(b["note"].iloc[-1]) if len(b) else ""
        holdings.append(row)
    tot = sum(h["value"] for h in holdings) or 1.0
    for h in holdings:
        h["weight"] = 100 * h["value"] / float(last["value"])
    holdings.sort(key=lambda h: -h["value"])
    sectors = {}
    for h in holdings:
        sectors[h["sector"]] = sectors.get(h["sector"], 0.0) + h["weight"]

    trades = []
    for r in (led[led["type"].isin(["FILL", "CORP_ACTION", "ORDER_FAILED"])] if len(led) else led).itertuples():
        d_ = r._asdict()
        pnl = d_.get("realised_pnl")
        pct = None
        if d_["type"] == "FILL" and d_["side"] == "SELL" and pd.notna(pnl):
            basis = d_["gross"] - d_["charges"] - pnl
            pct = 100 * pnl / basis if basis else None
        trades.append(dict(date=d_["date"], type=d_["type"], side=d_["side"] if isinstance(d_["side"], str) else "", symbol=d_["symbol"], qty=d_["qty"],
                           price=d_["fill_price"] if d_["type"] == "FILL" else d_["ref_price"], gross=d_["gross"], charges=d_["charges"],
                           realised_pnl=pnl, realised_pct=pct, vs_signal_pct=d_["vs_signal_pct"], rank=d_.get("rank"), reason=str(d_["note"])))
    trades.reverse()

    signals = []
    if os.path.exists(store.signals):
        for ln in [x for x in open(store.signals).read().splitlines() if x.strip()][-15:]:
            sg = json.loads(ln)
            signals.append(dict(date=sg["signal_date"], kind=sg["kind"], gate=sg["gate"], exposure=sg["exposure"], acted=sg["acted"],
                                late=sg["late"], vol_scale=sg.get("vol_scale"), equity=sg["equity"], orders=sg.get("orders", []), n_picks=len(sg["picks"]),
                                skipped=sg.get("skipped", {}), backups=sg.get("backups", []), live_status=sg.get("live_status", "")))
        signals.reverse()
    pending = [dict(signal_date=p["signal_date"], side=o["side"], symbol=o["symbol"], qty=o["qty"], reason=o.get("why", ""),
                    signal_close=p["signal_close"].get(o["symbol"])) for p in st["pending"] for o in p.get("orders", [])]

    name, dd = level_status(daily)
    levels = dict(current=name, drawdown_pct=100 * dd, hit=st.get("levels_hit") or {},
                  config=[dict(level=100 * lv, name=nm, action=what) for lv, nm, what in pc["LEVELS"]])
    trig = [dict(status=a, name=b, detail=c) for a, b, c in trigger_checks(store, st, pc)]
    comp = None
    model = []
    if cmp_ and "table" in cmp_:
        comp = _clean(cmp_["table"].to_dict("records"))
        mc = cmp_["curves"].get("Backtest model")
        if mc is not None:
            model = [dict(date=D(d), value=float(v)) for d, v in mc.items()]
    series = [dict(date=r.date, value=r.value, cash=r.cash, peak=r.peak, dd=r.drawdown_pct, held=r.n_holdings)
              for r in daily.itertuples()]
    ch = led[led["type"] == "FILL"] if len(led) else led
    meta = dict(asof=last["date"], started=st["start_date"], account=st["account"], fill_rule=st["fill_rule"], rules_hash=st["rules_hash"],
                generated_at=str(pd.Timestamp.now(tz="Asia/Kolkata").strftime("%Y-%m-%d %H:%M IST")), stopped=bool(st["stopped"]),
                gate_on=bool(daily["gate"].iloc[-1] > 0), cash=float(last["cash"]), n_holdings=len(holdings),
                charges_total=float(ch["charges"].sum()) if len(ch) else 0.0, slippage_total=float(ch["slippage_rs"].sum()) if len(ch) else 0.0,
                n_fills=len(ch), live_status=(lf.status() if lf is not None else st.get("live_status", "")), version=1)
    return _clean(dict(meta=meta, kpi=kpi, series=series, model=model, holdings=holdings, sectors=sectors, trades=trades[:400],
                       signals=signals, pending=pending, alerts=_clean(alerts.tail(40).iloc[::-1].to_dict("records")) if len(alerts) else [],
                       triggers=trig, levels=levels, comparison=comp))

def export_dashboard(f, data, cfg, pc, store, st, cmp_=None, lf=None, folder=None):
    d = build_dashboard(f, data, cfg, pc, store, st, cmp_, lf)
    for target in {os.path.join(store.dir, "dashboard.json"), os.path.join(folder or store.dir, "dashboard.json")}:
        tmp = target + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(d, fh, allow_nan=False)
        os.replace(tmp, target)
    print(f"Dashboard data written: {os.path.join(folder or store.dir, 'dashboard.json')} ({len(d['series'])} days, {len(d['trades'])} trades)")
    return d

# ------------------------------------------------------------------ opens (for fill rule 'open') -----
def fetch_opens(symbols, start, end=None):
    """Open prices from Yahoo for the fill days of the 'open' book. Returns a DataFrame (date x symbol) or None."""
    try:
        v4._ensure("yfinance")
        import yfinance as yf
        x = yf.download([s + ".NS" for s in symbols], start=start, end=end, auto_adjust=False, progress=False, threads=True, group_by="column")
        if not isinstance(x.columns, pd.MultiIndex):
            x.columns = pd.MultiIndex.from_product([x.columns, [s + ".NS" for s in symbols]])
        o = x["Open"].copy()
        o.columns = [c[:-3] for c in o.columns]
        return o
    except Exception as e:
        print("Open prices could not be fetched:", type(e).__name__, e)
        return None

# ------------------------------------------------------------------ entry points -----------
def paper_run(data, cfg=None, pc=None, folder=None, lf=None, opens_fn=None, now=None, show=True):
    """One run. `data` = prices already loaded and refreshed with v4. Returns {rule: (engine, state, store)}."""
    cfg, pc = cfg or v4.CFG, pc or PCFG
    check_supported(cfg)
    diff = spec_diff(cfg)
    if diff:
        msg = "The v4 file differs from the frozen plan spec:\n  " + "\n  ".join(diff)
        if PCFG.get("ALLOW_RULE_CHANGE"):
            print("WARNING: " + msg)
        else:
            raise RuntimeError(msg + "\nThe plan is frozen: use momentum_v4_FINAL_frozen.py unchanged.")
    print("Frozen plan check: the v4 file matches the spec (Frozen_Plan_Spec_for_Paper_Trading.md).")
    folder = folder or PCFG["FOLDER"]
    f = v4.prepare(data, cfg)
    rules = ["close", "open"] if pc["FILL_RULE"] == "both" else [pc["FILL_RULE"]]
    out = {}
    for rule in rules:
        sub = os.path.join(folder, f"book_{rule}") if len(rules) > 1 else folder
        opens = None
        if rule == "open":
            st0 = Store(sub).load()
            if st0:
                start = pd.Timestamp(st0["last_date"]) - pd.Timedelta(days=3)
            elif pc["START_DATE"]:
                start = pd.Timestamp(pc["START_DATE"])
            else:
                start = f["idx"][-1] - pd.Timedelta(days=3)
            opens = opens_fn(list(f["cols"]), start.strftime("%Y-%m-%d")) if opens_fn else fetch_opens(list(f["cols"]), start.strftime("%Y-%m-%d"))
        if lf is None and pc.get("LIVE_FILTERS", True):
            lf = LiveFilters(cfg)
        eng, st, store, notes = run_book(f, data, cfg, pc, sub, rule, lf, opens, now=now)
        cmp_ = report(f, data, cfg, pc, store, st, eng=eng, notes=notes, lf=lf, folder=sub) if show else None
        if pc.get("DASHBOARD", True):
            try:
                export_dashboard(f, data, cfg, pc, store, st, cmp_, lf, folder=folder if rule == rules[0] else sub)
            except Exception as e:
                print("Dashboard export failed (the paper book is fine):", type(e).__name__, e)
                traceback.print_exc()
        out[rule] = (eng, st, store)
    return out

def resume(folder, pc=None, reason=None):
    """Restart buying after a STOP, only under the restart rule: a written reason, the gate ON, and (after the -40% hard stop)
    at least 6 months since the stop."""
    pc = pc or PCFG
    reason = (reason if reason is not None else os.environ.get("PAPER_RESUME_REASON", "")).strip()
    rules = ["close", "open"] if pc["FILL_RULE"] == "both" else [pc["FILL_RULE"]]
    for rule in rules:
        sub = os.path.join(folder, f"book_{rule}") if len(rules) > 1 else folder
        store = Store(sub)
        st = store.load()
        if not st or not st["stopped"]:
            print(sub, ": not stopped, nothing to do.")
            continue
        daily = store.read("daily")
        problems = []
        if not reason:
            problems.append("write down why the stop happened and that you checked it was not a data or execution fault: "
                            "os.environ['PAPER_RESUME_REASON'] = 'your reason' before running resume")
        if len(daily) and float(daily["gate"].iloc[-1]) <= 0:
            problems.append("the Nifty 500 gate is OFF; restart only when it is ON")
        if st.get("stop_level") == "STOP-RETIRE":
            waited = (pd.Timestamp(daily["date"].iloc[-1]) - pd.Timestamp(st["stop_date"])).days
            if waited < pc["RESTART_WAIT_DAYS"]:
                problems.append(f"hard stop (-40%): no restart for at least 6 months ({waited} of {pc['RESTART_WAIT_DAYS']} days so far since {st['stop_date']})")
        if problems:
            print(f"{sub}: NOT restarted.\n  - " + "\n  - ".join(problems))
            continue
        st["stopped"], st["stop_level"] = False, None
        st["peak"], st["peak_date"] = float(daily["value"].iloc[-1]), str(daily["date"].iloc[-1])
        st["levels_hit"] = {}
        store.append(store.alerts, [dict(date=st["last_date"], run_id="resume", level="INFO", kind="RESUME",
                                         text="restarted by you after the STOP review; the peak is reset to today's value. Your reason: " + reason)], ALERT_COLS)
        store.save(st)
        print(f"{sub}: buying restarts at the next week/month-end signal. Peak reset to Rs {st['peak']:,.2f} (the old peak would re-trigger the stop at once). "
              f"Rule: restart with the same Rs {st['account']:,.0f} cap, not more.")

def ensure_universe(folder):
    """Off Colab there is no upload box. Download the Nifty 500 list and keep a copy in the data folder; if the download is
    blocked, use the last saved copy (the list changes only a few times a year). Returns the file path."""
    import requests
    path = os.path.join(folder, "ind_nifty500list.csv")
    for u in ("https://niftyindices.com/IndexConstituent/ind_nifty500list.csv",
              "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
              "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"):
        try:
            r = requests.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
            r.raise_for_status()
            if "Symbol" in r.text.splitlines()[0]:
                os.makedirs(folder, exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(r.text)
                print("Nifty 500 list downloaded and saved:", path)
                return path
        except Exception as e:
            print("Could not fetch", u, "-", type(e).__name__)
    if os.path.exists(path):
        print("WARNING: Nifty 500 list could not be downloaded; using the saved copy", path,
              "(" + pd.Timestamp(os.path.getmtime(path), unit="s").strftime("%Y-%m-%d") + ")")
        return path
    raise SystemExit("The Nifty 500 list could not be downloaded and there is no saved copy. Download ind_nifty500list.csv from "
                     "niftyindices.com and upload it into the data folder of the repository.")

def main():
    mode = os.environ.get("PAPER_MODE") or globals().get("PCFG_MODE") or PCFG["MODE"]
    if mode == "selftest":
        ok = selftest()
        raise SystemExit(0 if ok else 1)
    pc, cfg = PCFG, v4.CFG
    on_colab = "google.colab" in sys.modules or os.path.isdir("/content")
    folder = os.environ.get("PAPER_FOLDER") or PCFG["FOLDER"]       # GitHub: PAPER_FOLDER=data
    if not on_colab:
        folder = os.path.abspath(folder)
    cache_dir = os.path.abspath(os.environ["PAPER_CACHE_DIR"]) if os.environ.get("PAPER_CACHE_DIR") else folder   # resolved before the chdir below
    if on_colab and not os.path.isabs(folder):
        try:
            from google.colab import drive
            if not os.path.isdir(PCFG["DRIVE_ROOT"]):
                drive.mount("/content/drive")
            folder = os.path.join(PCFG["DRIVE_ROOT"], PCFG["FOLDER"])
        except Exception:
            pass
    os.makedirs(folder, exist_ok=True)
    os.chdir(folder)
    if mode == "backup":
        backup(folder); return
    if mode == "resume":
        resume(folder, pc); return
    os.makedirs(cache_dir, exist_ok=True)               # big cache files live here (GitHub: the Actions cache)
    cfg = dict(cfg, ACCOUNT=pc["ACCOUNT"], HOLDINGS=None, CACHE=os.path.join(cache_dir, "momentum_prices.pkl"),
               SURV_CACHE=os.path.join(cache_dir, "surveillance_cache.json"), FUND_CACHE=os.path.join(cache_dir, "fundamentals_cache.pkl"))
    if not on_colab and not cfg.get("UNIVERSE_CSV"):
        cfg["UNIVERSE_CSV"] = ensure_universe(folder)
    data = v4.load_data(cfg)
    data = v4.refresh_prices(data, cfg)
    if pc.get("NSE", True):
        try:
            import nse_data
            data = nse_data.patch_bench(data)
            data = nse_data.patch_stocks(data)
        except Exception as e:
            print("NSE step skipped:", type(e).__name__, e)
    if mode == "report":
        f = v4.prepare(data, cfg)
        rules = ["close", "open"] if pc["FILL_RULE"] == "both" else [pc["FILL_RULE"]]
        for rule in rules:
            sub = os.path.join(folder, f"book_{rule}") if len(rules) > 1 else folder
            store = Store(sub); st = store.load()
            if st is None:
                print("No paper book yet in", sub, "- run with PCFG_MODE='run' first."); continue
            cmp_ = report(f, data, cfg, pc, store, st, folder=sub)
            if pc.get("DASHBOARD", True):
                export_dashboard(f, data, cfg, pc, store, st, cmp_, None, folder=folder if rule == rules[0] else sub)
        return
    paper_run(data, cfg, pc, folder)

# =============================================================================
# SELF-TESTS (synthetic data; no internet; about a minute)
# =============================================================================
def make_synth(n_stocks=70, n_days=1000, seed=11):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2021-01-04", periods=n_days)
    reg = np.r_[np.full(450, 0.0008), np.full(170, -0.0012), np.full(n_days - 620, 0.0009)]
    mkt = reg + rng.normal(0, 0.008, n_days)
    syms = [f"S{k:02d}" for k in range(n_stocks)]
    beta = rng.uniform(0.6, 1.4, n_stocks)
    alpha = rng.normal(0.0004, 0.0006, n_stocks)
    vol = rng.uniform(0.010, 0.022, n_stocks)
    ret = mkt[:, None] * beta + alpha + rng.normal(0, 1, (n_days, n_stocks)) * vol
    p0 = np.exp(rng.uniform(np.log(80), np.log(3000), n_stocks))
    close = p0 * np.exp(np.cumsum(np.log1p(ret), axis=0))
    close = np.round(close, 2)
    high = np.round(close * (1 + np.abs(rng.normal(0, 0.006, close.shape))), 2)
    low = np.round(close * (1 - np.abs(rng.normal(0, 0.006, close.shape))), 2)
    volu = rng.uniform(1.5e6, 6e6, close.shape)
    # dividends: every stock pays about 1% a year in two ex-dates
    adj = close.copy()
    for k in range(n_stocks):
        for day in rng.choice(np.arange(60, n_days - 1), 4, replace=False):
            dps = close[day - 1, k] * rng.uniform(0.004, 0.012)
            adj[:day, k] *= (1 - dps / close[day - 1, k])
    mk = 10000 * np.exp(np.cumsum(np.log1p(mkt)))
    gold = pd.Series(30 * np.exp(np.cumsum(rng.normal(0.0002, 0.006, n_days))), index=idx)
    mk_s = pd.Series(mk, index=idx)
    data = {"High": pd.DataFrame(high, idx, syms), "Low": pd.DataFrame(low, idx, syms), "Close": pd.DataFrame(close, idx, syms),
            "Adj Close": pd.DataFrame(adj, idx, syms), "Volume": pd.DataFrame(volu, idx, syms),
            "bench": pd.DataFrame({"High": mk_s * 1.003, "Low": mk_s * 0.997, "Close": mk_s}), "gold": gold,
            "sector": {s: f"IND{k % 12}" for k, s in enumerate(syms)}, "members": None}
    return data

def cut(data, last_i):
    idx = data["Close"].index
    keep = idx[:last_i + 1]
    out = {k: (v.loc[keep] if isinstance(v, (pd.DataFrame, pd.Series)) else v) for k, v in data.items()}
    return out

class FakeLF:
    """Stands in for LiveFilters: nothing is flagged unless asked."""
    def __init__(self, bad=(), fail=False):
        self.surv, self.bad, self.fail, self.problems = {}, set(bad), fail, []
    def flags(self, syms):
        if self.fail:
            raise RuntimeError("Screener is down")
        return {s: {"reasons": ["loss-making last financial year"] if s in self.bad else [], "note": "", "pledged": 0.0, "roe": 10.0, "de": 0.1} for s in syms}
    def status(self):
        return "FAKE live filters"

def selftest(verbose=True):
    import tempfile
    results = []
    def check(name, ok, detail=""):
        results.append((name, bool(ok), detail))
        if verbose:
            print(("PASS  " if ok else "FAIL  ") + name + (f"  [{detail}]" if detail else ""))
    cfg = dict(v4.CFG, ACCOUNT=50_000, HOLDINGS=None, CACHE=None, SURV_CACHE=None, FUND_CACHE=None, FUND_SOURCE="none", SURV_SOURCE="none")
    pc = dict(PCFG, SHOW_CHART=False, LIVE_FILTERS=False, MONTHLY_FILE=False, DASHBOARD=False)
    tmp = tempfile.mkdtemp(prefix="paper_selftest_")
    old = os.getcwd()
    os.chdir(tmp)
    try:
        data = make_synth()
        N = len(data["Close"])
        # ---------------- 1. costs ----------------
        b, s_ = charges("BUY", 5000, pc), charges("SELL", 5000, pc)
        # by hand: STT 5.00, exch 0.161, SEBI 0.005, stamp 0.75, GST 18% of (0.161+0.005+0.0000005)=0.0299
        exp_b = 5.00 + 0.161 + 0.005 + 0.75 + 0.0299
        exp_s = 5.00 + 0.161 + 0.005 + 0.0299 + 15.34
        check("costs: Rs 5,000 buy matches the hand calculation within Rs 1", abs(b["total"] - exp_b) < 1, f"{b['total']:.2f} vs {exp_b:.2f}")
        check("costs: Rs 5,000 sell (incl. DP fee) matches within Rs 1", abs(s_["total"] - exp_s) < 1, f"{s_['total']:.2f} vs {exp_s:.2f}")
        check("costs: brokerage is zero and stamp duty is buy-side only", b["brokerage"] == 0 and s_["stamp"] == 0 and b["dp"] == 0)
        # ---------------- 2. levels ----------------
        lv = PCFG["LEVELS"]
        def name_at(x):
            nm = ""
            for l, n_, _ in lv:
                if x <= l:
                    nm = n_
            return nm
        got = [name_at(x) for x in (-0.1499, -0.15, -0.2999, -0.30, -0.3499, -0.35, -0.3999, -0.40)]
        want = ["", "NOTE", "NOTE", "REVIEW", "REVIEW", "STOP", "STOP", "STOP-RETIRE"]
        check("levels fire at -15/-30/-35/-40% and not before", got == want, str(got))
        # ---------------- 3. model equals the backtest ----------------
        f = v4.prepare(data, cfg)
        i0 = 334
        for tax in (False, True):
            pcx = dict(pc, APPLY_TAX=tax)
            sim_cfg = dict(cfg, CAPITAL=50_000, BACKTEST_START=D(f["idx"][i0]), COST=pcx["MODEL_COST"], APPLY_TAX=tax)
            eq, _ = v4.simulate(f, sim_cfg)
            e = Engine(f, data, cfg, pcx, "model", new_state(50_000, i0, f["idx"], cfg))
            e.step(i0, first=True)
            for i in range(i0 + 1, N):
                e.step(i)
            mine = pd.Series([r["value"] for r in e.daily], index=pd.to_datetime([r["date"] for r in e.daily]))
            diff = float((mine - eq).abs().max())
            nfills = sum(1 for r in e.events if r["type"] == "FILL")
            check(f"model mode (0 slippage, fractions, tax={'on' if tax else 'off'}) equals v4.simulate", diff < 1e-6 and nfills > 20,
                  f"max difference Rs {diff:.2e} over {len(mine)} days, {nfills} fills")
        # ---------------- 4. idempotent, restart, accounting ----------------
        def rows(store):
            led = store.read("ledger").drop(columns=["run_id"])
            return led, store.read("daily").drop(columns=["run_id"])
        iA, iB = 334 + 5 * 8, 334 + 5 * 30
        folA = os.path.join(tmp, "A")
        pcs = dict(pc, START_DATE=D(f["idx"][334]))
        out = paper_run(cut(data, iA), cfg, pcs, folA, lf=None, show=False, now=f["idx"][iA] + pd.Timedelta(hours=19))
        _, stA, storeA = out["close"]
        l1, d1 = rows(storeA)
        paper_run(cut(data, iA), cfg, pcs, folA, lf=None, show=False, now=f["idx"][iA] + pd.Timedelta(hours=19))
        l2, d2 = rows(Store(folA))
        check("running twice on the same day duplicates nothing", l1.equals(l2) and d1.equals(d2), f"{len(l1)} ledger rows, {len(d1)} days")
        fills = l1[l1["type"] == "FILL"]
        check("the paper run made fills (test is meaningful)", len(fills) >= 5, f"{len(fills)} fills by day {iA}")
        paper_run(cut(data, iB), cfg, pcs, folA, lf=None, show=False, now=f["idx"][iB] + pd.Timedelta(hours=19))   # restart in a new call from the files
        lA, dA = rows(Store(folA))
        folB = os.path.join(tmp, "B")
        paper_run(cut(data, iB), cfg, pcs, folB, lf=None, show=False, now=f["idx"][iB] + pd.Timedelta(hours=19))
        lB, dB = rows(Store(folB))
        check("stop and restart gives the same ledger and values as one run", lA.equals(lB) and dA.equals(dB),
              f"{len(lA)} rows; last value {dA['value'].iloc[-1]:,.2f} vs {dB['value'].iloc[-1]:,.2f}")
        storeB = Store(folB)
        stB = storeB.load()
        probs = verify_ledger(storeB, stB)
        check("value = cash + holdings at the last close, to the paisa (rebuilt from the ledger alone)", not probs, "; ".join(probs))
        check("whole shares only in the paper book", all(abs(q - round(q)) < 1e-9 for q in lB[lB["type"] == "FILL"]["qty"]))
        check("cash never negative", (dB["cash"] >= -1e-9).all())
        # ---------------- 5. failures do not crash ----------------
        held = list(stB["holdings"])
        check("paper book holds something for the failure tests", len(held) > 0, str(held))
        d2_ = cut(data, iB + 5)
        victim = held[0]
        d2_["Close"] = d2_["Close"].copy()
        d2_["Adj Close"] = d2_["Adj Close"].copy()
        i_n, i_s = iB + 2, iB + 4
        d2_["Close"].iloc[i_n, d2_["Close"].columns.get_loc(victim)] = np.nan          # a missing price
        spike = held[1] if len(held) > 1 else held[0]
        d2_["Close"].iloc[i_s, d2_["Close"].columns.get_loc(spike)] *= 1.9              # a bad print, +90%
        try:
            paper_run(d2_, cfg, pcs, folB, lf=FakeLF(fail=True), show=False, now=f["idx"][iB + 5] + pd.Timedelta(hours=19))
            crashed = False
        except Exception as e:
            crashed = True
            traceback.print_exc()
        al = Store(folB).read("alerts")
        check("missing price, +90% price jump and a failing Screener do not crash the run", not crashed)
        check("the missing price is logged", len(al) and al["kind"].eq("MISSING PRICE").any())
        check("the price jump is logged and not trusted", len(al) and al["kind"].eq("PRICE JUMP").any())
        dd_ = Store(folB).read("daily")
        sj = dd_.iloc[-1]
        check("account value is not distorted by the bad print", abs(sj["value"] / dd_.iloc[-2]["value"] - 1) < 0.2, f"{dd_.iloc[-2]['value']:,.0f} -> {sj['value']:,.0f}")
        # ---------------- 6. split detected ----------------
        st3 = Store(folB).load()
        h3 = list(st3["holdings"])
        if h3:
            sym = h3[0]
            d3 = cut(data, iB + 10)
            for key in ("Close", "Adj Close", "High", "Low"):
                d3[key] = d3[key].copy()
                d3[key].iloc[:, d3[key].columns.get_loc(sym)] /= 2.0                      # after a 2:1 split Yahoo shows the whole history at the new, halved level
            q_before = st3["holdings"][sym]["qty"]
            paper_run(d3, cfg, pcs, folB, lf=None, show=False, now=f["idx"][iB + 10] + pd.Timedelta(hours=19))
            st4 = Store(folB).load()
            ca = Store(folB).read("ledger")
            ca = ca[ca["type"] == "CORP_ACTION"]
            q_after = st4["holdings"].get(sym, {}).get("qty", 0)
            sold = Store(folB).read("ledger")
            check("a 2:1 split in the price history doubles the paper quantity and is logged", len(ca) and abs(q_after - 2 * q_before) <= 1.5 or
                  (len(ca) and sym not in st4["holdings"]), f"{sym}: {q_before:g} -> {q_after:g}")
            check("the ledger still rebuilds after the corporate action", not verify_ledger(Store(folB), st4))
        else:
            check("a 2:1 split in the price history doubles the paper quantity and is logged", False, "no holding to test")
        # ---------------- 7. interrupted run recovers ----------------
        folC = os.path.join(tmp, "C")
        paper_run(cut(data, iA), cfg, pcs, folC, lf=None, show=False, now=f["idx"][iA] + pd.Timedelta(hours=19))
        stc = Store(folC)
        with open(stc.ledger, "a") as fh:
            fh.write("2099-01-01,x,FILL,JUNK,BUY,1,1,1,1,0,0,0,0,0,0,0,0,0,,,,,0,0,partial run\n")
        paper_run(cut(data, iB), cfg, pcs, folC, lf=None, show=False, now=f["idx"][iB] + pd.Timedelta(hours=19))
        lC, dC = rows(Store(folC))
        check("an interrupted run leaves no junk and the next run continues cleanly", "JUNK" not in set(lC["symbol"].astype(str)) and lC.equals(lB) and dC.equals(dB))
        # ---------------- 8. frozen rules ----------------
        try:
            paper_run(cut(data, iB), dict(cfg, N=12), pcs, folB, lf=None, show=False)
            check("changed strategy rules are refused", False)
        except RuntimeError as e:
            check("changed strategy rules are refused", "frozen" in str(e).lower())
        try:   # a rule outside the spec list but inside the day-1 fingerprint
            paper_run(cut(data, iB), dict(cfg, SHORTLIST=cfg["SHORTLIST"] + 5), pcs, folB, lf=None, show=False)
            check("a change caught only by the day-1 fingerprint is refused", False)
        except RuntimeError as e:
            check("a change caught only by the day-1 fingerprint is refused", "fingerprint" in str(e).lower())
        # ---------------- 9. STOP at -30% ----------------
        folS = os.path.join(tmp, "S")
        pcS = dict(pcs, LEVELS=[(-0.02, "WARNING", "w"), (-0.04, "REVIEW", "r"), (-0.05, "STOP", "s"), (-0.5, "STOP-RETIRE", "x")])
        outS = paper_run(cut(data, 334 + 5 * 60), cfg, pcS, folS, lf=None, show=False, now=f["idx"][334 + 5 * 60] + pd.Timedelta(hours=19))
        stS = Store(folS).load()
        ledS = Store(folS).read("ledger")
        dS = Store(folS).read("daily")
        if stS["stopped"]:
            s_day = stS["stop_date"]
            after = ledS[(ledS["date"] > s_day) & (ledS["type"] == "FILL")]
            check("after STOP: everything is sold and no buy is made", not stS["holdings"] and not (after["side"] == "BUY").any(), f"stopped {s_day}")
            stoS = Store(folS)
            dly = pd.read_csv(stoS.daily); dly.loc[dly.index[-1], "gate"] = 0.0; dly.to_csv(stoS.daily, index=False)
            resume(folS, pcS, reason="")
            check("resume is refused without a written reason", stoS.load()["stopped"])
            resume(folS, pcS, reason="test: data checked")
            check("resume is refused while the gate is OFF", stoS.load()["stopped"])
            dly.loc[dly.index[-1], "gate"] = 1.0; dly.to_csv(stoS.daily, index=False)
            st_ = stoS.load(); st_["stop_level"] = "STOP-RETIRE"; st_["stop_date"] = str(dly["date"].iloc[-1]); stoS.save(st_)
            resume(folS, pcS, reason="test: data checked")
            check("after the -40% hard stop, resume is refused for 6 months", stoS.load()["stopped"])
            st_ = stoS.load(); st_["stop_level"] = "STOP"; stoS.save(st_)
            resume(folS, pcS, reason="test: data checked")
            check("resume works with a reason, gate ON, and clears the stop and resets the peak", not stoS.load()["stopped"])
        else:
            check("STOP test could not trigger on this synthetic path (loosen the test levels)", False, f"min drawdown {dS['drawdown_pct'].min():.2f}%")
        # ---------------- 10. comparison ladder runs ----------------
        cmpr = comparison(f, data, cfg, pc, stB, storeB)
        check("paper vs model table is produced", cmpr is not None and "table" in cmpr and len(cmpr["table"]) == 5)
        try:
            dash = build_dashboard(f, data, cfg, pc, storeB, stB, cmpr, None)
            txt = json.dumps(dash, allow_nan=False)
            need = {"meta", "kpi", "series", "holdings", "trades", "signals", "pending", "alerts", "triggers", "levels", "comparison"}
            ok = need <= set(json.loads(txt))
            buys = [t_ for t_ in dash["trades"] if t_["side"] == "BUY" and t_["type"] == "FILL"]
            sells = [t_ for t_ in dash["trades"] if t_["side"] == "SELL" and t_["type"] == "FILL"]
            ok = ok and len(buys) > 0 and all(len(t_["reason"]) > 20 for t_ in buys + sells)
            check("dashboard.json is valid and every buy and sell carries a reason", ok, f"{len(buys)} buys, {len(sells)} sells")
            fl = storeB.read("ledger"); fl = fl[fl["type"] == "FILL"]
            fb = fl[fl["side"] == "BUY"]
            check("every fill logs gate state and vol scale; every buy logs its rank",
                  len(fl) > 0 and fl["gate"].notna().all() and fl["vol_scale"].notna().all() and fb["rank"].notna().all(),
                  f"{len(fl)} fills; vol scale {fl['vol_scale'].min():.2f} to {fl['vol_scale'].max():.2f}")
            day = dash["kpi"]["day"]["abs"]
            dv = storeB.read("daily")["value"]
            check("dashboard 'today' gain/loss equals the last two daily values", abs(day - (dv.iloc[-1] - dv.iloc[-2])) < 0.005, f"{day:.2f}")
        except Exception:
            traceback.print_exc()
            check("dashboard.json is valid and every buy and sell carries a reason", False)
    except Exception:
        traceback.print_exc()
        check("self-test ran to the end", False)
    finally:
        os.chdir(old)
        shutil.rmtree(tmp, ignore_errors=True)
    bad = [r for r in results if not r[1]]
    print(f"\nSELF-TEST: {len(results) - len(bad)} passed, {len(bad)} failed")
    return not bad

if __name__ == "__main__":
    main()
