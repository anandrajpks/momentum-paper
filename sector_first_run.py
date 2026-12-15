"""Run the sector-first backtest on the full cached price history and write a report. Does not touch the paper book."""
import os, sys, hashlib, datetime as dt
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
import sector_first_test as sf

OUT = os.environ.get("SF_OUT", "data/research/sector_first")
CACHE = os.environ.get("SF_CACHE", os.path.join(os.environ.get("PAPER_CACHE_DIR", "cache"), "momentum_prices.pkl"))

def main():
    v4 = sf.load_v4()
    if not os.path.exists(CACHE):
        print(f"No price cache at {CACHE}. Run the daily workflow once first so the history is saved."); return 2
    cfg = dict(v4.CFG, UNIVERSE_CSV=os.environ.get("SF_UNIVERSE", "data/ind_nifty500list.csv"), CACHE=CACHE, MODE="full")
    data = v4.load_data(cfg)
    if os.environ.get("SF_START"): cfg["BACKTEST_START"] = os.environ["SF_START"]
    tab, curves, f = sf.run_all(v4, data, sf.standard_variants(v4), cfg)
    os.makedirs(OUT, exist_ok=True)
    stamp = f["idx"][-1].strftime("%Y-%m-%d")
    cols = ["CAGR %", "Vol %", "Sharpe", "Max DD %", "Longest under water (yrs)", "CAGR 1st half %", "CAGR 2nd half %", "Last 2 yrs %", "Turnover x/yr", "In stocks %", "Rs 1 became"]
    tab = tab[[c for c in cols if c in tab.columns]]
    tab.round(2).to_csv(f"{OUT}/summary.csv")
    yr = pd.DataFrame(curves); yr = yr.groupby(yr.index.year).last(); yr = (yr / yr.shift(1) - 1) * 100
    yr.round(1).to_csv(f"{OUT}/calendar_years.csv")
    ov = {}
    for name, sel, ch in sf.standard_variants(v4)[2:]:
        ov[name] = sf.pick_overlap(v4, f, dict(cfg, **ch), sel)
    pd.DataFrame(ov).T.round(2).to_csv(f"{OUT}/pick_overlap.csv")
    fig, ax = plt.subplots(figsize=(11, 5.5))
    for k, v in curves.items(): ax.plot(v.index, v / v.iloc[0], label=k, lw=2 if k.startswith(("A", "C")) else 1.1)
    ax.set_yscale("log"); ax.legend(fontsize=8); ax.set_title("Growth of 1 rupee, after costs and tax (log scale)"); ax.grid(alpha=.3)
    fig.tight_layout(); fig.savefig(f"{OUT}/curves.png", dpi=110)
    md = [f"# Sector-first test, data to {stamp}", "",
          f"Frozen file fingerprint: `{hashlib.sha256(open('momentum_v4_FINAL_frozen.py','rb').read()).hexdigest()[:16]}`. Backtest from {cfg['BACKTEST_START']}; "
          f"{f['p'].shape[1]} stocks in the price file; sector labels are today's NSE industries applied to all years (no point-in-time labels or membership).", "",
          "Six variants were tried, so any win has to be judged against that many tries.", "",
          "## Results (after costs and tax)", "", tab.round(2).to_markdown(), "",
          "## Calendar years, %", "", yr.round(1).to_markdown(), "",
          "## How different the picks are from the frozen plan (every 21st day, no holdings carried)", "", pd.DataFrame(ov).T.round(2).to_markdown(), ""]
    open(f"{OUT}/REPORT.md", "w").write("\n".join(md))
    print("\n".join(md)); return 0

if __name__ == "__main__":
    sys.exit(main())
