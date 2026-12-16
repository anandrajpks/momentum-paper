"""What if the Nifty 500 falling below its 200-day average did not sell everything at once?

Research file. The frozen v4 file is never edited: its simulate() source is read and patched in memory, and with the switch off
the patched copy must give exactly the frozen result (checked by run_all).

Gate-off behaviour (the market gate is Nifty 500 close vs its 200-day average, checked weekly):
  "sell_all"  frozen plan: sell every stock, hold the liquid fund.
  "freeze"    no new buys and no reselection; sell nothing because of the gate. A stock leaves only when it closes below its own
              200-day EMA at a week end (the plan's existing weekly exit test).
  "losers"    as "freeze", and also sell any holding priced below its average purchase cost; winners stay while they are in profit
              and above their own 200-day EMA.
  "no_gate"   reference only: gate switched off completely (never sells because of the market).
When the gate comes back on, the book is rebuilt from the frozen ranking at once (held names that still rank are kept).
"""
import inspect, importlib.util, numpy as np, pandas as pd

def load_v4(path="momentum_v4_FINAL_frozen.py"):
    spec = importlib.util.spec_from_file_location("v4", path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

SOFT_BLOCK = '''        elif level == 0 and SOFT in ("losers", "freeze"):
            was_off = True
            if held:
                up = f["trend"][cfg["STOCK_TREND"]].iloc[i]
                keep = [c for c in held if bool(up[c])]
                if SOFT == "losers":
                    def _avg(j):
                        u = sum(l[1] for l in lots[j])
                        return sum(l[1] * l[2] for l in lots[j]) / u if u > 0 else 0.0
                    keep = [c for c in keep if price[i, pos[c]] >= _avg(pos[c])]
                val = cash + units @ px(i)
                tw = np.zeros(n + 2)
                for c in keep:
                    tw[pos[c]] = units[pos[c]] * price[i, pos[c]] / val
                sleeve = pd.Series({c: tw[pos[c]] for c in keep}, dtype=float)
                sleeve = sleeve / sleeve.sum() if len(keep) else pd.Series(dtype=float)
                exposure, gold_w, bond_w = float(tw[:n].sum()), 0.0, 0.0
                if len(keep) < len(held):
                    queue.append((i + 1 + cfg["EXEC_DELAY"], tw))
            continue
        elif level == 0:
'''

def patched_simulate(v4):
    src = inspect.getsource(v4.simulate)
    def rep(a, b):
        nonlocal src
        assert src.count(a) == 1, "frozen simulate() changed, patch no longer applies: " + a[:50]
        src = src.replace(a, b)
    rep("    cyc, tlog = {}, []", "    cyc, tlog = {}, []\n    was_off = False\n    SOFT = cfg.get('GATE_OFF_MODE')")
    rep("reselect = level > 0 and (review or not held)", "reselect = level > 0 and (review or not held or was_off)")
    rep('full = idx[i].month in cfg["FULL_REWEIGHT_MONTHS"] or not held', 'full = idx[i].month in cfg["FULL_REWEIGHT_MONTHS"] or not held or was_off\n            was_off = False')
    rep("        elif level == 0:\n", SOFT_BLOCK)
    ns = v4.__dict__
    exec(src, ns)
    return ns["simulate"]

def run_all(v4, data, cfg=None):
    cfg = dict(cfg or v4.CFG)
    f = v4.prepare(data, cfg)
    frozen = v4.simulate
    sim = patched_simulate(v4)
    base, _ = frozen(f, cfg)
    check, _ = sim(f, cfg)
    assert np.allclose(base.values, check.values), "patched copy does not reproduce the frozen result"
    print("patched copy reproduces the frozen result exactly", flush=True)
    variants = [("A Frozen: sell everything when the gate is off", {}),
                ("S1 Freeze: no new buys, stocks leave on their own 200 EMA", {"GATE_OFF_MODE": "freeze"}),
                ("S2 Keep winners: sell the losers, no new buys", {"GATE_OFF_MODE": "losers"}),
                ("R Reference: no market gate at all", {"GATE": "none"})]
    out, curves = {}, {}
    for name, ch in variants:
        eq, info = sim(f, dict(cfg, **ch))
        out[name] = dict(v4.metrics(eq, cfg["CASH_RATE"]), **{"Turnover x/yr": info["turnover"], "In stocks %": 100 * info["exposure"], "Tax paid": info["tax"]})
        curves[name] = eq; print("done:", name, flush=True)
    start = next(iter(curves.values())).index[0]
    out["Nifty 500 (price index)"] = v4.metrics(f["bench"].loc[start:], cfg["CASH_RATE"]); curves["Nifty 500 (price index)"] = f["bench"].loc[start:]
    return pd.DataFrame(out).T, curves, f
