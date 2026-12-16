"""Run the gate-off variants on the full cached price history and write a report. Does not touch the paper book."""
import os, sys, hashlib
import pandas as pd
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
import gate_variants_test as gv

OUT = os.environ.get("GV_OUT", "data/research/gate_variants")
CACHE = os.environ.get("GV_CACHE", os.path.join(os.environ.get("PAPER_CACHE_DIR", "cache"), "momentum_prices.pkl"))

def worst_falls(eq, k=3):
    dd = eq / eq.cummax() - 1; rows, i = [], 0
    while len(rows) < k and dd.notna().any():
        t = dd.idxmin(); 
        if dd[t] > -0.02: break
        p = eq.loc[:t].idxmax(); rows.append((str(p.date()), str(t.date()), round(float(100 * dd[t]), 1)))
        dd = dd.copy(); dd.loc[p - pd.Timedelta(days=200): t + pd.Timedelta(days=200)] = 0
    return rows

def main():
    v4 = gv.load_v4()
    if not os.path.exists(CACHE):
        print(f"No price cache at {CACHE}."); return 2
    cfg = dict(v4.CFG, UNIVERSE_CSV=os.environ.get("GV_UNIVERSE", "data/ind_nifty500list.csv"), CACHE=CACHE, MODE="full")
    data = v4.load_data(cfg)
    if os.environ.get("GV_START"): cfg["BACKTEST_START"] = os.environ["GV_START"]
    tab, curves, f = gv.run_all(v4, data, cfg)
    os.makedirs(OUT, exist_ok=True)
    cols = ["CAGR %", "Vol %", "Sharpe", "Max DD %", "Longest under water (yrs)", "CAGR 1st half %", "CAGR 2nd half %", "Last 2 yrs %", "Turnover x/yr", "In stocks %", "Tax paid", "Rs 1 became"]
    tab = tab[[c for c in cols if c in tab.columns]]; tab.round(2).to_csv(f"{OUT}/summary.csv")
    yr = pd.DataFrame(curves); yr = yr.groupby(yr.index.year).last(); yr = (yr / yr.shift(1) - 1) * 100; yr.round(1).to_csv(f"{OUT}/calendar_years.csv")
    falls = {k: worst_falls(v) for k, v in curves.items()}
    fig, ax = plt.subplots(figsize=(11, 5.5))
    for k, v in curves.items(): ax.plot(v.index, v / v.iloc[0], label=k, lw=2 if k.startswith(("A", "S")) else 1.1)
    ax.set_yscale("log"); ax.legend(fontsize=8); ax.grid(alpha=.3); ax.set_title("Growth of 1 rupee, after costs and tax (log scale)")
    fig.tight_layout(); fig.savefig(f"{OUT}/curves.png", dpi=110)
    md = [f"# Gate-off variants, data to {f['idx'][-1].date()}", "",
          f"Frozen file fingerprint `{hashlib.sha256(open('momentum_v4_FINAL_frozen.py','rb').read()).hexdigest()[:16]}`. Backtest from {cfg['BACKTEST_START']}; {f['p'].shape[1]} stocks; today's Nifty 500 list (survivorship bias).",
          "Two variants were tried besides the frozen rule and a no-gate reference.", "", "## Results (after costs and tax)", "", tab.round(2).to_markdown(), "",
          "## Three worst falls (peak, low, %)", ""] + [f"- {k}: {v}" for k, v in falls.items()] + ["", "## Calendar years, %", "", yr.round(1).to_markdown(), ""]
    open(f"{OUT}/REPORT.md", "w").write("\n".join(md)); print("\n".join(md)); return 0

if __name__ == "__main__":
    sys.exit(main())
