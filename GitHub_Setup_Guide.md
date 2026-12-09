# Momentum Paper Tool on GitHub: Setup From Scratch

**Date:** 9 December 2026. **Who:** you have no GitHub account yet, so this starts at zero.
**What you get:** the same paper-trading tool, run automatically every weekday after the market closes by GitHub (free), with the dashboard on a web page you can open anywhere. No Colab, no Google Drive, no daily click.

This is a **separate project** from your Colab version. The Colab version keeps running as it is. The GitHub version starts its own paper book. Do not run both against the same data (see Section 9 for moving over later).

Paper tracking only. No orders, no broker. Not investment advice.

---

## 1. How it works

```
 GitHub Actions (free timer) every weekday 18:30 IST, and again at 21:00 IST as a retry
   |  installs Python, restores the price cache, runs momentum_paper_tool.py
   v
 data/ folder in your repository: ledger, daily values, signals, alerts, state, dashboard data
   |  copied to docs/dashboard.json and saved back to the repository
   v
 GitHub Pages web page: https://YOUR-USERNAME.github.io/momentum-paper/
```

- The repository is the memory: every run saves the new rows to `data/`, so history is never lost and every change is visible in GitHub's history.
- Prices are cached between runs by GitHub's cache, so only the first run is slow (10 to 20+ minutes). Later runs take a few minutes.
- A missed or failed run is harmless: the next run replays the missing days and flags any late signal.

## 2. One decision first: public or private repository

GitHub Pages (the free web page) only works on a **public** repository on the free plan.

| | Public repository (this guide) | Private repository |
|---|---|---|
| Web dashboard | free, one link | not on the free plan (needs a paid plan, or another host) |
| Who can see your paper portfolio, picks and ledger | **anyone who finds the link** | only you |
| Real money data | do **not** put real trades in it | fine |

This guide uses **public**. It holds paper money only, no name, no account numbers. If you want to log real Zerodha trades later, or do not want strangers reading the paper book, tell me and I will change the setup (a private repository with the dashboard hosted another way).

Pick a username that does not include your real name if you want the page to be less traceable.

---

## 3. Step 1: Create the GitHub account (5 minutes)

1. Go to **github.com** and click **Sign up**.
2. Enter your email, a password, and a username. The username becomes part of your web page address.
3. Solve the puzzle, then enter the verification code GitHub emails you.
4. Skip the personalisation questions.

## 4. Step 2: Create the repository (2 minutes)

1. Click the **+** at the top right, then **New repository**.
2. **Repository name:** `momentum-paper`
3. Choose **Public**.
4. Tick **Add a README file** (this lets you upload files straight away).
5. Click **Create repository**.

## 5. Step 3: Upload the files (10 minutes)

The files come as a zip, `momentum-paper-github.zip`. Unzip it on your computer. You get a folder with:

```
momentum_paper_tool.py
momentum_v4_FINAL_frozen.py
requirements.txt
.gitignore
GitHub_Setup_Guide.md
Frozen_Plan_Spec_for_Paper_Trading.md
Pause_Stop_Rules_and_Monthly_Checklist.md
docs/index.html
.github/workflows/daily.yml        <- a hidden folder (names starting with a dot are hidden on a Mac)
```

**Show hidden files on a Mac:** open the folder in Finder and press **Cmd + Shift + .** (full stop). The `.github` folder appears.

Upload:

1. In your repository, click **Add file**, then **Upload files**.
2. Drag the **contents** of the unzipped folder into the browser window (select all the files and folders inside it, including `docs` and `.github`). Do not drag the outer folder itself.
3. Wait for every file to appear in the list. Check that `.github/workflows/daily.yml` and `docs/index.html` are listed.
4. Scroll down and click **Commit changes**.

If `.github/workflows/daily.yml` does not upload (some browsers skip hidden folders), create it by hand:

1. **Add file**, then **Create new file**.
2. In the name box type exactly `.github/workflows/daily.yml` (typing the slashes creates the folders).
3. Open `daily.yml` from the unzipped folder in any text editor, copy everything, paste it into the big box.
4. Click **Commit changes**.

Do the same for `docs/index.html` if it is missing.

**Check:** the repository front page now lists `.github`, `docs`, `momentum_paper_tool.py`, `momentum_v4_FINAL_frozen.py`, `requirements.txt` and the others.

## 6. Step 4: Switch on the permissions (2 minutes)

1. In the repository click **Settings** (top row).
2. Left side: **Actions**, then **General**.
3. Scroll to **Workflow permissions**, choose **Read and write permissions**, click **Save**.

Then switch on the web page:

1. Left side: **Pages**.
2. Under **Build and deployment**, **Source**: choose **Deploy from a branch**.
3. **Branch:** `main`, and the folder: `/docs`. Click **Save**.
4. Your page address appears at the top: `https://YOUR-USERNAME.github.io/momentum-paper/`. It may take a few minutes to go live.

## 7. Step 5: The first run (10 to 30 minutes)

1. Click the **Actions** tab.
2. If GitHub asks you to enable workflows, click the green button.
3. Left side: click **Daily paper run**.
4. Click **Run workflow** (right side), leave `mode` as `run`, click the green **Run workflow** button.
5. Click the new run to watch it. Click **paper** to open the log.

What the log shows, in order: package install, a cache restore (empty the first time), then the tool's output. The first run downloads about 20 years of prices for 500 stocks, which is slow. Later runs reuse the cache.

Look for these lines in the log:

| Line | Meaning |
|---|---|
| `Frozen plan check: the v4 file matches the spec` | the rules are your frozen plan |
| `Nifty 500 list downloaded and saved` | the stock list worked. If it says `using the saved copy`, the download was blocked and an older copy was used |
| `LIVE FILTERS: ASM/GSM checked: ... names loaded` | NSE surveillance data worked |
| `LIVE FILTERS: WARNING: ASM/GSM list NOT CHECKED` | **NSE blocked GitHub's servers.** The tool continues, but those names were not screened (see Section 10) |
| `LEDGER CHECK: OK` | the books balance |
| `Dashboard data written` | the web page data was made |

When it finishes with a green tick:

1. Open the repository front page: a `data` folder now exists with `ledger.csv`, `state.json`, `daily_value.csv` and others, and `docs/dashboard.json` exists.
2. Open your Pages address. The dashboard shows. (If you get a 404, wait a few minutes and refresh; the first publish is slow.)

The first run starts the account with Rs 50,000 at that day's close and creates the first buy orders. They are **filled at the close of the next trading day**, so the portfolio holds stocks after the second run.

## 8. Step 6: After that, it runs itself

- **When:** Monday to Friday at 18:30 IST, and again at 21:00 IST. The second run changes nothing if the first worked. GitHub's timer can run up to an hour late.
- **Check it:** open the dashboard, or the **Actions** tab (green tick = fine).
- **Failures:** GitHub emails you when a run fails. If a run fails once, the next day's run catches up.
- **Month end:** read `data/reports/summary_YYYY-MM.md` in the repository.
- **Holidays:** the run just finds no new day and shows a stale-price note. Nothing breaks.
- **If it stops:** GitHub pauses timers on a repository with no activity for 60 days. The daily saves count as activity, so this should not happen, but if the Actions tab shows a banner saying workflows are disabled, click the button to enable them again.

**Buttons on the Actions tab (Run workflow):**

| mode | Use |
|---|---|
| `run` | a normal run now (for example if you want to run it by hand today) |
| `report` | reprints the report and rebuilds the dashboard data without a new day |
| `resume` | restart buying after a STOP. Type your written reason in the box. The tool refuses if the gate is OFF, if the reason is empty, or if the -40% hard stop was less than 6 months ago |
| `selftest` | the 31 tests on synthetic data (about a minute); nothing is saved |

**Changing a setting:** open `momentum_paper_tool.py` in the repository, click the pencil icon, edit the `PCFG` block (for example `ACCOUNT`, `FILL_RULE`, `LEVELS`), then **Commit changes**. Decide before the first run, because rules should stay fixed while you collect evidence. Never edit `momentum_v4_FINAL_frozen.py`: the tool saves a fingerprint of the rules on day 1 and stops if they change.

## 9. Moving from Colab later (optional)

Your Colab paper book started on 8 December. The GitHub book starts fresh on the day of its first run, so the two will not match exactly. Two ways to move over:

- **Start fresh on GitHub (simplest).** Run both for a few weeks and compare them. When you trust the GitHub version, stop using Colab. You lose the early Colab history, but you can keep it by downloading the Colab folder's backup.
- **Carry the Colab history across.** Before the GitHub first run, upload these files from your Drive folder `MomentumPaper` into the repository's `data/` folder: `state.json, ledger.csv, daily_value.csv, signals.jsonl, signal_picks.csv, prices_used.csv, alerts.csv, real_trades.csv`. (Add file, Upload files, into a folder named `data`.) Then run the workflow: it continues the same book. From that day **stop running Colab**, or the two copies would diverge.

When you are done with Google: stop opening the Colab notebook, and delete the Apps Script project if you like. Nothing else in the GitHub project uses Google.

## 10. What could go wrong

| Problem | Cause | What to do |
|---|---|---|
| Log says `NOT CHECKED` for ASM/GSM or Screener | NSE or Screener blocks GitHub's servers (common for cloud addresses) | The run continues. Names in the picks have not been screened for ASM/GSM, pledge or losses: check them by hand on NSE and Screener. Tell me if it happens every day and we look at options (for example fetching the lists another way) |
| `The Nifty 500 list could not be downloaded and there is no saved copy` | niftyindices.com and NSE blocked the first run | Download `ind_nifty500list.csv` from niftyindices.com and upload it into the repository's `data` folder (Add file, Upload files, into `data`), then run again |
| Yahoo errors, many empty downloads, or a very slow first run | Yahoo rate-limits shared servers | Run the workflow again later; the cache keeps whatever was downloaded |
| Red cross on a run | read the red line in the log and send it to me | the next run catches up |
| Dashboard says `dashboard.json not found` | first run has not finished, or Pages is not switched on | finish Step 5, check Settings, Pages |
| Dashboard shows old data | browser cache | refresh; the page asks for fresh data each time it opens |
| `The v4 file differs from the frozen plan` | someone edited the v4 file | restore it from your original download |
| `rules fingerprint differs` | rules changed after day 1 | restore the file; to restart with new rules use a new repository |

**Still unproven:** this setup has been tested on synthetic data and mock prices here, not on GitHub's servers. Your first run is the real test. NSE access from GitHub is the most likely snag. The Colab run showed NSE and Screener worked from Google's servers, but GitHub's are different addresses.

## 11. The files

| File | What it is |
|---|---|
| `momentum_paper_tool.py` | the paper tool (same engine as the Colab version, with GitHub folder handling added) |
| `momentum_v4_FINAL_frozen.py` | your frozen strategy, unchanged |
| `.github/workflows/daily.yml` | the timer and the steps GitHub runs |
| `requirements.txt` | Python packages to install |
| `docs/index.html` | the dashboard page |
| `docs/dashboard.json` | the data the page shows (written by each run) |
| `data/` | the audit trail: `ledger.csv`, `daily_value.csv`, `signals.jsonl`, `signal_picks.csv`, `prices_used.csv`, `alerts.csv`, `real_trades.csv`, `state.json`, `reports/` |
| `data/ind_nifty500list.csv` | the saved Nifty 500 list, used if the download is blocked |

Everything else in this guide for the dashboard, fall levels, triggers and the restart rule works the same as in the Colab guide (`Momentum_Paper_Tool_Implementation_Guide.md`, Sections 8, 10 and 12).

## 12. Moving to private later

You decided to start public and go private later. What to know before you switch:

**While it is public:** anyone with the link can read the paper picks, ledger and dashboard. Keep your real name out of the username and repo, and do not put real Zerodha trades or any account details in it. Only paper data should be in this repository.

**The switch itself** (one minute): repository **Settings**, scroll to **Danger Zone**, **Change visibility**, **Make private**. Two things happen:
1. The free GitHub web page goes offline, because GitHub Pages on a private repository needs a paid GitHub plan. The daily runs keep working.
2. Anything already seen, copied or forked while it was public cannot be taken back, so treat the earlier history as public.

**Private runs use your free allowance:** a private repository gets 2,000 free Actions minutes a month. A normal day is a few minutes (two runs), so this is enough. The first full price download takes longer, but it happens once, and the cache is reused.

**Pick the private viewer before you switch**, so the dashboard has somewhere to go. The four options, and what each costs:

| Option | Login | Cost and catch |
|---|---|---|
| Cloudflare Pages with Cloudflare Access | email code login | free, but Cloudflare asks for a payment method when you set up Access (not charged on the free plan) |
| Cloudflare Pages with a secret link | none (anyone with the long link) | free, no card |
| Google Apps Script reading the private repo | your Google login | free, no card; keeps Google for viewing only |
| GitHub-only report | your GitHub login | free, nothing else; a simpler report with tables and charts, no interactive heat map or toggles |

Tell me which you want and I will build it and update this guide; the data files and daily runs do not change.

---

*Planning and record-keeping tool only. Not investment advice.*
