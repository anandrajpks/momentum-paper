# Daily rank snapshot: where every top stock stands on the strategy's own score, every trading day.
#   data/ranks/ranks_YYYY-MM.csv   date, rank, symbol, score, r6_pct, r12_pct, vol12_pct, sector, held, n_eligible
#   docs/ranks.json                latest board + each stock's rank for the last 60 days (for the dashboard)
# It calls the frozen v4 scoring (v4.scores) read-only: nothing here changes the rules or the paper book.
import os, sys, json, glob
import numpy as np
import pandas as pd

TOP = 40

def snapshot(f, cfg, v4, held, folder, i=None, top=TOP):
    i = len(f["idx"]) - 1 if i is None else i
    s = v4.scores(f, cfg, i, held)
    pos = {c: k for k, c in enumerate(f["cols"])}
    rank = {c: k + 1 for k, c in enumerate(s.index)}
    want = list(s.index[:top]) + [h for h in held if h not in s.index[:top]]
    rows = []
    for c in want:
        k = pos[c]
        g = lambda key: float(f[key].iloc[i].iloc[k]) if key in f else np.nan
        rows.append(dict(date=str(pd.Timestamp(f["idx"][i]).date()), rank=rank.get(c), symbol=c, score=s.get(c, np.nan),
                         r6_pct=g("r6") * 100, r12_pct=g("r12") * 100, vol12_pct=g("vol12") * 100, sector=str(f["sector"][k]),
                         held=c in held, n_eligible=len(s)))
    df = pd.DataFrame(rows)
    d = os.path.join(folder, "ranks"); os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"ranks_{df['date'].iloc[0][:7]}.csv")
    if os.path.exists(path):
        old = pd.read_csv(path, dtype={"symbol": str})
        df = pd.concat([old[old["date"] != df["date"].iloc[0]], df], ignore_index=True)
    df.sort_values(["date", "rank"], na_position="last").to_csv(path, index=False, float_format="%.4f")
    return df

def export_json(folder, docs_dir, days=60, board=30):
    files = sorted(glob.glob(os.path.join(folder, "ranks", "ranks_*.csv")))[-4:]
    if not files or not os.path.isdir(docs_dir):
        return False
    h = pd.concat([pd.read_csv(p, dtype={"symbol": str}) for p in files], ignore_index=True)
    dates = sorted(h["date"].unique())[-days:]
    h = h[h["date"].isin(dates)]
    last = h[h["date"] == dates[-1]].sort_values("rank", na_position="last")
    shown = last[(last["rank"] <= board) | (last["held"] == True)]
    nz = lambda v: None if pd.isna(v) else round(float(v), 2)
    out = []
    for _, r in shown.iterrows():
        hist = h[h["symbol"] == r["symbol"]].set_index("date")["rank"]
        out.append(dict(symbol=r["symbol"], rank=None if pd.isna(r["rank"]) else int(r["rank"]), score=nz(r["score"]), r6=nz(r["r6_pct"]), r12=nz(r["r12_pct"]),
                        sector=r["sector"], held=bool(r["held"]), hist=[None if pd.isna(hist.get(d)) else int(hist.get(d)) for d in dates] if len(hist) else []))
    payload = dict(asof=dates[-1], dates=dates, n_eligible=int(last["n_eligible"].iloc[0]), exit_rank=20, rows=out,
                   updated_at=pd.Timestamp.now(tz="Asia/Kolkata").strftime("%Y-%m-%d %H:%M IST"))
    p = os.path.join(docs_dir, "ranks.json")
    with open(p + ".tmp", "w") as fh:
        json.dump(payload, fh, allow_nan=False, separators=(",", ":"))
    os.replace(p + ".tmp", p)
    return True

def main():
    mode = os.environ.get("PAPER_MODE", "run")
    folder = os.path.abspath(os.environ.get("PAPER_FOLDER", "data"))
    docs = os.path.join(os.path.dirname(folder), "docs")
    if mode == "report":
        print("Rank board rebuilt." if export_json(folder, docs) else "No rank history yet."); return
    if mode != "run":
        return
    cache_dir = os.path.abspath(os.environ.get("PAPER_CACHE_DIR", folder))
    import momentum_paper_tool as m
    v4, pc = m.v4, m.PCFG
    cfg = dict(v4.CFG, ACCOUNT=pc["ACCOUNT"], HOLDINGS=None, CACHE=os.path.join(cache_dir, "momentum_prices.pkl"),
               SURV_CACHE=os.path.join(cache_dir, "surveillance_cache.json"), FUND_CACHE=os.path.join(cache_dir, "fundamentals_cache.pkl"))
    os.chdir(folder)
    if not cfg.get("UNIVERSE_CSV"):
        cfg["UNIVERSE_CSV"] = m.ensure_universe(folder)
    data = v4.refresh_prices(v4.load_data(cfg), cfg)
    f = v4.prepare(data, cfg)
    st = json.load(open(os.path.join(folder, "state.json")))
    held = [c for c, h in st.get("holdings", {}).items() if h.get("qty", 0) > 1e-12]
    df = snapshot(f, cfg, v4, held, folder)
    print(f"Rank snapshot {df['date'].iloc[0]}: {len(df)} rows, {int(df['n_eligible'].iloc[0])} eligible stocks")
    export_json(folder, docs)

if __name__ == "__main__":
    main()
