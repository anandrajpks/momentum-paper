# Daily OHLC step, run by the workflow after the paper tool. Independent of the paper book: if it fails, nothing else is affected.
#   PAPER_MODE=run     -> download and store daily OHLC for every Nifty 500 stock + the index, rebuild weekly/monthly, write docs/ohlc.json
#   PAPER_MODE=report  -> only rebuild docs/ohlc.json from what is already stored
import os, sys
import pandas as pd
import ohlc_tools

mode = os.environ.get("PAPER_MODE", "run")
folder = os.path.abspath(os.environ.get("PAPER_FOLDER", "data"))
docs = os.path.join(os.path.dirname(folder), "docs")
if mode not in ("run", "report"):
    print("OHLC step not needed for mode", mode); sys.exit(0)

def expected_last_close():
    now = pd.Timestamp.now(tz="Asia/Kolkata").tz_localize(None); d = now.normalize()
    if now.hour < 18 or d.weekday() >= 5:
        d -= pd.Timedelta(days=1)
    while d.weekday() >= 5:
        d -= pd.Timedelta(days=1)
    return d

if mode == "run":
    syms = pd.read_csv(os.path.join(folder, "ind_nifty500list.csv"))["Symbol"].astype(str).str.strip().tolist()
    ohlc_tools.capture(folder, syms, expected_last_close())
ohlc_tools.export_json(folder, docs)
import analytics_tools
analytics_tools.build(folder, docs)
