"""Does picking the strong sectors first, then the best stocks inside them, beat the frozen plan?

Separate research file. It imports the frozen v4 file and never edits it. Every variant runs through the same
simulator, costs and tax rules as the frozen plan; only the choice of the ten stocks changes.

Sector score (from the plan's own stock scores, so no sector-index data is needed):
    mean of the top `K_SCORE` eligible stock scores in the sector (a sector needs at least `MIN_ELIG` eligible stocks)
Sector-first pick: take the top `TOP_SECTORS` sectors, then the best stocks by the frozen score inside them, at most
`PER_SECTOR` each, until N stocks. Fewer than N if not enough qualify (the rest stays in the liquid fund, filters are not relaxed).
A holding stays while its stock rank <= EXIT_RANK and its sector rank <= EXIT_SECTOR (the plan's rank buffer, applied to sectors too).
"""
import sys, importlib.util, numpy as np, pandas as pd

def load_v4(path="momentum_v4_FINAL_frozen.py"):
    spec = importlib.util.spec_from_file_location("v4", path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

def make_select(v4, top_sectors, per_sector, k_score=3, min_elig=2, exit_sector=None, how="topk"):
    exit_sector = exit_sector or top_sectors + 3
    def select(f, cfg, i, held):
        s = v4.scores(f, cfg, i, held)
        rank = {c: k + 1 for k, c in enumerate(s.index)}
        pos = {c: j for j, c in enumerate(f["cols"])}
        sec = pd.Series({c: f["sector"][pos[c]] for c in s.index})
        # sector scores use only stocks that pass the full new-buy screen (not the looser holding rules)
        buy_ok = v4.eligible(f, cfg, i); buy_ok = set(buy_ok.index[buy_ok])
        sb = s[[c for c in s.index if c in buy_ok]]
        rows = {}
        for name, grp in sb.groupby(sec.reindex(sb.index)):
            if name == "NA" or len(grp) < min_elig: continue
            rows[name] = grp.head(k_score).mean() if how == "topk" else grp.median()
        sscore = pd.Series(rows, dtype=float).sort_values(ascending=False)
        srank = {n: k + 1 for k, n in enumerate(sscore.index)}
        picks, count = [], {}
        def add(c):
            n = sec[c]
            if count.get(n, 0) >= per_sector: return
            count[n] = count.get(n, 0) + 1; picks.append(c)
        for c in sorted((h for h in held if rank.get(h, 10**9) <= cfg["EXIT_RANK"] and srank.get(sec.get(h), 10**9) <= exit_sector), key=rank.get):
            if len(picks) < cfg["N"]: add(c)
        top = set(list(sscore.index)[:top_sectors])
        for c in s.index:
            if len(picks) >= cfg["N"]: break
            if c not in picks and sec[c] in top and c in buy_ok: add(c)
        return picks, rank, s
    return select

def run_all(v4, data, variants, cfg=None):
    """variants: list of (name, selector or None for the frozen selector, config changes)."""
    cfg = dict(cfg or v4.CFG)
    f = v4.prepare(data, cfg)
    out, curves, orig = {}, {}, v4.select
    for name, sel, change in variants:
        v4.select = sel or orig
        eq, info = v4.simulate(f, dict(cfg, **change))
        out[name] = dict(v4.metrics(eq, cfg["CASH_RATE"]), **{"Turnover x/yr": info["turnover"], "In stocks %": 100 * info["exposure"]})
        curves[name] = eq; print("done:", name, flush=True)
    v4.select = orig
    start = next(iter(curves.values())).index[0]
    out["Nifty 500 (price index)"] = v4.metrics(f["bench"].loc[start:], cfg["CASH_RATE"]); curves["Nifty 500 (price index)"] = f["bench"].loc[start:]
    return pd.DataFrame(out).T, curves, f

def standard_variants(v4):
    return [("A Frozen plan (3 per industry)", None, {}),
            ("B Frozen, 2 per industry (control)", None, {"SECTOR_CAP": 2}),
            ("C Sector-first: top 5 sectors, 2 each", make_select(v4, 5, 2), {}),
            ("D Sector-first: top 4 sectors, 3 each", make_select(v4, 4, 3), {}),
            ("E Sector-first: top 6 sectors, 2 each", make_select(v4, 6, 2), {}),
            ("F Sector-first: top 5, 2 each, median score", make_select(v4, 5, 2, how="median"), {})]

def pick_overlap(v4, f, cfg, sel, step=21):
    """Share of the frozen top-10 that the sector-first rule also holds, and sectors used, on every 21st day (no holdings carried)."""
    start = f["idx"].searchsorted(pd.Timestamp(cfg["BACKTEST_START"]))
    ov, ns, n = [], [], []
    for i in range(max(start, 260), len(f["idx"]), step):
        a, _, _ = v4.select(f, dict(cfg), i, []); b, _, _ = sel(f, dict(cfg), i, [])
        if not a: continue
        pos = {c: j for j, c in enumerate(f["cols"])}
        ov.append(len(set(a) & set(b)) / len(a)); n.append(len(b))
        ns.append(len({f["sector"][pos[c]] for c in b}))
    return dict(overlap=float(np.mean(ov)), picks=float(np.mean(n)), sectors=float(np.mean(ns)))
