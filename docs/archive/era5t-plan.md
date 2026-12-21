# ERA5T plan: rolling archive of the last 3 months

Working plan for an agent (or person) on hydra. Status: 2026-12-17, T1-T3 done (window filled, `whoi_era5t` live); weekly and fully automated by decision of 2026-12-17. Read
`CLAUDE.md` first; its rules win over anything here. Background:
`docs/era5-plan.md` (ERA5, final data), `docs/audit-runbook.md` "Updating
ERA5", `docs/archive/audit-log.md` "ERA5 runs and decisions",
`docs/era5-variables.md`. Open items: `docs/todo.md`.

ERA5 on the store (`era5/reanalysis`, catalog `whoi_era5`) is final ERA5 only
and runs about 3 months behind real time. This plan adds a separate rolling
collection, `era5t`, with the preliminary ERA5T data for the months ERA5 does
not hold yet. Each file is deleted once it is out of the window and final ERA5
for the same period is on the store.

Phases run in order: T1 code, T2 pilot, T3 fill, T4 schedule and watch
the first runs, T5 unattended, T6 site. Each has a gate; don't start the next until it passes.
Record each result (date, job id, counts, problems) in
`docs/audit-findings.md` under ERA5, and tick `docs/todo.md`.

## Decisions (2026-12-11)

- Go ahead. Not waiting on the PI question (`era5-plan.md` 4a); the PI
  message tells them `era5t` is coming.
- Store location `/proj/cmip6/data/era5t`.
- Expiry **deletes directly**, no quarantine (the data is superseded by
  final ERA5 already on the store). This is the one exception to "never
  delete on `/proj/cmip6`", and only for the expiry step below.
- Republication check: a weekly sampled refresh.
- **Weekly, fully automated** (2026-12-17; replaces the daily runs and the
  two-week trial by hand). One scheduled run each Monday 03:00 UTC (`MODE=refresh`):
  new days and month files, the republication sample, install of the
  additions if every check passed (`auto_install: additions`), expiry with
  `--execute` (also the first one), catalog rebuild, check and promote.
  Anything that fails (a download or content check, a refresh difference,
  an expiry problem, a catalog check, a stale store, the time limit) leaves
  that step undone and exits 1, and Slurm mails `$CMIP_NOTIFY_EMAIL`
  (written into the cron line by `schedule.sh`, which refuses to install
  without it; 2026-12-18); nothing is
  installed from a run with a failed file. The newest day on the store is
  6-13 days old. Scheduled with cron on hydra-l1 (`scrontab` is disabled on
  hydra).
- Jobs run under the maintainer's account (its `~/.cdsapirc` and crontab) for
  now; a service account later (`scripts/schedule.sh` makes the move
  one command on each account).

## Rules for the agent

- **STOP** points (marked below) need the maintainer: approving a move
  manifest, any `apply_moves.py --execute`, `promote_catalog.py --execute`,
  the first `expire_rolling.py --execute`, `schedule.sh --install` or
  `--remove`, creating the store dir, editing `~/.cdsapirc`.
- Separation from ERA5:
  - `era5t` never writes under `era5/reanalysis`, and the ERA5 job never
    reads or writes `data/era5t`.
  - Each has its own product manifest, run dirs, staging, catalog and job
    script.
  - The only link is read-only: expiry checks that the final file is in
    `era5/reanalysis`.
- Nothing on `/proj/cmip6` is moved, renamed or deleted except by
  `expire_rolling.py --execute` under `data/era5t`, with the safeguards in
  "Expiry".
- Anything longer than a few seconds runs as a Slurm job. Dry runs first.
- Never print, copy or log the CDS key.
- If a result differs from the "Expect" line, stop and report.
- T2 on runs from `main` (`merra2` and `era5t` merged 2026-12-11).

## Facts

| | |
|---|---|
| Store tree | `/proj/cmip6/data/era5t` (`store_dir: era5t`), same subtree layout as ERA5 |
| Product manifest | `manifests/products/era5t.yaml` (new) |
| Catalog | `whoi_era5t` (new entry in `manifests/catalogs.yaml`) |
| Run dirs | `/proj/cmip6/updates/era5t/<stamp>/` |
| Staging | `/proj/cmip6/tmp/staging/era5t/<stamp>/` |
| Expiry | deletes directly; log `<run dir>/expire.jsonl` |
| Jobs | `slurm/update_era5t.sbatch`: weekly, Mondays 03:00 UTC (`CRON_TZ=UTC`) from the maintainer's crontab on hydra-l1, `MODE=refresh`, `EXPIRE=execute` |
| Schedule | `slurm/schedule.cron` (the cron lines) + `scripts/schedule.sh` (installs them) |
| CDS datasets | the four already licensed for ERA5; same account and `~/.cdsapirc` |
| HDF5 | `export HDF5_USE_FILE_LOCKING=FALSE` |

## What is kept

The ERA5 groups that are updated (the ones with a `cds` block in
`manifests/products/era5.yaml`):

| Group | Variables | File | Per |
|---|---|---|---|
| `single-levels/1hr` | 38 (the 39 in `era5.yaml` minus frozen `geopotential`) | `{date:%Y-%m-%d}_{variable}.nc`, 24 hours | variable, day |
| `single-levels/monthly-means` | 42 | `{date:%Y-%m}_{variable}.nc` | variable, month |
| `pressure-levels/monthly-means` | 5, 37 levels | `{date:%Y-%m}_{variable}.nc` | variable, month |

Decision (2026-12-21): ERA5T follows the ERA5 variable changes
(`docs/era5-plan.md`, "Variable changes"): added surface and TOA net
radiation, turbulent surface stress, and hourly `sshf`; monthly `ishf` and
`land_sea_mask` dropped. Their four stored ERA5T files (2026-10, 2026-11)
belong to no group: expiry lists only the folders of manifest variables, so
it never sees (or deletes) them, and no report mentions them; quarantine
them by hand. New-variable files leave the window as `keep_no_final` until
the ERA5 backfill has them. The size and request figures below are from
the 32-variable set.

Monthly means are one file per month, not ERA5's year files: files don't
grow, nothing needs replacing, and expiry works a month at a time.

Not kept: hourly pressure levels, 6-hourly, 1 deg, daily latent heat flux
(frozen or proposed for deletion in ERA5). A test checks that the `era5t`
variables are the ERA5 updated variables.

## Window

- **Start:** the day after ERA5's newest final month,
  `final_through(today, 3) + 1 day`. On 2026-12-11 that is 2026-10-01.
- **End:** today minus `latency_days` (6; ERA5T is about 5 days behind).
- So the window is the current month and the two before it: exactly what
  `era5` does not hold yet.
- **Monthly means:** the months in the window that have ended and are
  published (around the 6th of the next month).
- **expver:** ERA5T is `0005`. A day or month the CDS already serves as
  `0001` (final came early) is accepted and recorded, so the window has no
  gap. Any other value, or a mix within one day file, is `content_bad`.

## Space and traffic

Measured 2026-12-11 from store neighbors (the 32 1hr files for 2026-06-15,
the 2026 monthly-means year files). Allow about ±15% for the season.

| | |
|---|---|
| 1hr | 828 MB per day, all 32 variables (6-49 MB each; the 11 wave variables ~7 MB, 0.5 deg) |
| Monthly means | ~44 MB/month single levels, ~250 MB/month pressure levels; ≤1 GB held |
| Days held | 58 (early in a month) to ~96 (around the 10th, before the oldest month expires) |
| **On disk** | **~50-80 GB, peak ~80 GB** (no quarantine), plus ≤1 GB/day of staging |
| CDS traffic | initial fill ~60 GB; then ~25 GB/month plus ~1 GB/week for the refresh |
| CDS requests | weekly, with `--month-requests`: ~32-64 for the new days (one per variable and month; edge days separate), 32 refresh days, every monthly-means file in the window (44-88). Queue time, not size, is the limit (T3: hours when the ERA5 backfill shared the account) |

## Expiry

A file leaves `era5t` only when **both** of these hold:
1. Its period is before the window start.
2. The matching file in `era5/reanalysis` is `present_ok` with every step
   `expver` `0001` (`cds.status(..., check_expver=True)` on the ERA5
   manifest). For a monthly mean, the ERA5 year file must hold that month as
   final.

Until then the ERA5T file stays. It covers the days after a month turns over
and before the ERA5 monthly run on the 10th has installed the final data.

Safeguards in `expire_rolling.py`:
- Deletes only paths that resolve under `/proj/cmip6/data/era5t` and match an
  `era5t` group pattern. Refuses anything else, including symlinks.
- Refuses a product whose source is not `window: rolling`, so it can never
  run against `era5`.
- Re-checks both conditions for each file just before deleting it. If the
  ERA5 file is missing, unreadable or not all `0001`, the ERA5T file is kept
  and reported.
- If the ERA5 check fails as a whole (mount problem, manifest error), it
  deletes nothing.
- Dry run by default; `--execute` deletes.
- Each deletion is logged to `expire.jsonl` (path, size, period, and the ERA5
  file that justified it) and summarised in `report.md`.
- Per-run cap (40 days × 38 variables plus the monthly means). Above it, the
  script stops and reports instead of deleting.

## Republication

The CDS can reissue ERA5T without a flag (it did in January 2025). Weekly
refresh, part of every weekly run (`MODE=refresh`):
- Re-fetch every monthly-means file in the window (cheap).
- Re-fetch a sample of 1hr files: one day per variable, rotating through the
  window.
- Compare values with the store files and report any difference.
- A difference triggers a full re-fetch of the affected range. It goes
  through the reviewed replace path (`plan_moves.py replace`, **STOP**).

The maintainer also checks the Copernicus ERA5 known-issues page once a month.

## Phase T1: code (done 2026-12-11)

Built on branch `era5t` (rebased on `merra2`, which changes the same files;
merge `merra2` first). Offline only, no store access. ERA5 is unchanged:
`window: final` is the default and its tests pass as before.

| Piece | What it does |
|---|---|
| `manifest.py` `Source` | `window: final \| rolling`, `latency_days` (6), `edge_days` (3), `accept_expver`; `ProductGroup` allows cds month files (`{date:%Y-%m}`); `FetchItem.accept_expver`, `FetchItem.edge` |
| `cds.py` | `rolling_window`, `window_for`, `edge_from`; month files in `expected()`; `expver_ok` (one accepted expver per file) in `status()` and `check_fetched()` |
| `rolling.py` | `rolling_files`, `final_holds`, `expired`; `refresh_rows`, `same_data`; `newest_day` (freshness) |
| `plan_product.py` | rolling default window, no final-month refusal for rolling; `--refresh`; edge items in the fetch manifest |
| `download.py`, `moves.py` | a failed edge item is `not_yet_available` (its `.bad` dropped); install marks it `deferred`, which does not block auto-approval |
| `scripts/expire_rolling.py` | expiry with the safeguards above; dry run unless `--execute` (needs `--log`); `--max-files` cap |
| `scripts/compare_refresh.py` | compares re-fetched files with the store; `--differs-out` fetch manifest for `plan_moves.py replace` |
| `scripts/rolling_newest.py` | newest daily file on the store, for the job's stale check |
| `manifests/products/era5t.yaml` | the groups in "What is kept" (variable lists copied from `era5.yaml`; a test keeps them equal); citation wording CONFIRM (maintainer) |
| `manifests/catalogs.yaml` | `era5t` entry, `enabled: false` until T3 |
| `slurm/update_era5t.sbatch` | plan, download, install additions, replace plan (refresh: only differing files), expire, catalog, freshness check, `report.md`. `MODE=refresh\|update` (default refresh; `daily` = update), `EXPIRE=dry\|execute` (default dry), `--month-requests` by default, `STAMP` = ISO week (a resubmit that week resumes), stale after `STALE_DAYS` (16) |
| `slurm/schedule.cron`, `scripts/schedule.sh` | the cron lines; the script checks the node and checkout, dry run by default, `--install`, `--remove` (its own marked block only) |
| `tests/test_era5t.py` | window dates, month files, expver, edge, expiry (CLI dry/execute/re-check/cap/refusals), refresh, newest day, plan CLI, the weekly cron line |
| `tests/test_update_jobs.py` | the job itself, every Python step stubbed: steps, flags, exit codes, `report.md` |

The job promotes `whoi_era5t` with `--allow-drop` (the window moves) and only
once a live copy exists: the first promotion is by hand (T3). A run fails
(exit 1, mail) on download errors, a refresh difference, a re-check that kept
a file, a refused cap, a catalog failure, or no new hourly day for 9 days
(`report.md`: **STALE**).

Schedule notes:
- Each cron line `cd`s to the checkout, adds `~/.local/bin` (uv) to `PATH`
  and runs the `sbatch` line; the submit's output goes to `logs/cron.log`.
- `scripts/schedule.sh` (2026-12-18: replaced the Python
  `setup_schedule.py`, which also handled `scrontab`): before `--install` it
  checks that `crond` runs on this node, the checkout is not a worktree, is
  on `main` with no uncommitted changes, and `~/.cdsapirc` is mode 600
  (permissions only, never read). If hydra enables `scrontab` later, the
  script needs a small change (`scrontab` instead of `crontab`).

## Phase T2: pilot

Shell setup:

```bash
cd <repo>; git pull; uv sync --frozen; mkdir -p logs
export HDF5_USE_FILE_LOCKING=FALSE
P=manifests/products/era5t.yaml; STORE=/proj/cmip6/data
STAMP=<yyyy-mm-dd>_<step>
R=/proj/cmip6/updates/era5t/$STAMP; S=/proj/cmip6/tmp/staging/era5t/$STAMP
mkdir -p $R
```

**STOP**: the maintainer creates `/proj/cmip6/data/era5t` and sets its group and
permissions.

Plan one day and one monthly mean (no network, seconds):

```bash
uv run scripts/plan_product.py --product $P --store-root $STORE \
    --out $R/plan --fetch-out $R/fetch.yaml \
    --reference-product manifests/products/era5.yaml \
    --group single-levels/1hr --variable 2m_temperature \
    --window <a day in the window> <same day>
uv run scripts/plan_product.py --product $P --store-root $STORE \
    --out $R/plan-mon --fetch-out $R/fetch-mon.yaml \
    --reference-product manifests/products/era5.yaml \
    --group single-levels/monthly-means --variable 2m_temperature \
    --window <first of last month> <last of last month>
```

Expect 1 `missing` file each. Download (login node is fine for 2 files):

```bash
uv run scripts/download_product.py --fetch $R/fetch.yaml --staging-root $S \
    --log $R/download.parquet --execute
uv run scripts/download_product.py --fetch $R/fetch-mon.yaml --staging-root $S \
    --log $R/download-mon.parquet --execute
```

Expect `downloaded`. With `ncdump -h`, compare each against its ERA5
neighbor: same variable name, units, grid and `valid_time`, and `expver`
`0005`. Then plan the installs (`plan_moves.py install`) and **STOP**:
the maintainer approves and applies.

Gate: both files installed under `data/era5t`; headers recorded.

## Phase T3: fill the window (done 2026-12-17; `docs/archive/audit-log.md`)

```bash
sbatch --export=ALL,STAMP=<stamp> slurm/update_era5t.sbatch
```

About 32 × ~70 day files plus the monthly means, ~60 GB. Expect every status
`downloaded` or `not_yet_available` (only at the newest edge). The additions
stay unapproved (`auto_install: none`). **STOP**: the maintainer approves and applies
`moves-add.yaml`.

Then build and check `whoi_era5t` (the job does it once files are
installed; or by hand as in `era5-plan.md` 1c with `--product era5t`).
**STOP**: the maintainer sets `enabled: true` in `catalogs.yaml` and runs
`promote_catalog.py --execute`.

Gate: `plan_product.py` shows no `missing` in the window except the newest
edge; catalog checks pass.

## Phase T4: schedule and watch the first runs

1. Merge to `main`; the main checkout (not a worktree) is clean and on
   `main`.
2. Schedule the weekly run (2026-12-17: cron or scrontab, whichever
   is best practice). `scrontab` is the Slurm way and preferred, but it is
   disabled on hydra; cron is allowed for the maintainer's account (`/etc/cron.allow`, from
   2026-12-17) and `crond` runs only on **hydra-l1** (not hydra-l2). So:
   cron on hydra-l1, one line that only submits the sbatch job
   (`slurm/schedule.cron`). From the main checkout (on `main`, clean), on
   hydra-l1:

   ```bash
   ssh hydra-l1
   cd ~/whoi-cmip
   echo "$CMIP_NOTIFY_EMAIL"      # failure mail goes here; set it in ~/.bashrc
   scripts/schedule.sh            # dry run: checks and the crontab diff
   ```

   Read the checks and the diff. **STOP**: the maintainer runs
   `scripts/schedule.sh --install`, then `crontab -l`. The entry runs Mondays 03:00 UTC (`CRON_TZ=UTC` in the block, so
   no daylight-saving shift; Sunday 22:00 or 23:00 US Eastern). Decision
   (2026-12-18): night in Europe, off-peak for the CDS (the CDS publishes no
   busy-hours data); our own ERA5 backfill jobs share the account's CDS
   queue, so keep them off Sunday nights too. It writes
   `logs/cron.log`; the job's own log is `logs/update_era5t_<id>.out`. If
   hydra-l1 is rebuilt or cron moves, run it again on the node that has
   `crond`. By hand any time:
   `sbatch --export=ALL,MODE=refresh,EXPIRE=execute slurm/update_era5t.sbatch`.
3. Read `report.md` of each Monday run (`/proj/cmip6/updates/era5t/<ISO
   week>/`) for the first month. It must cover one month turnover (January 1:
   December monthly means about January 6) and the first expiry (October
   files, once ERA5's October run is on the store; ERA5's monthly run is still
   by hand, `docs/era5-plan.md` phase 3). Check `expire.md`: only files ERA5
   holds as final, nothing inside the window, nothing outside `data/era5t`.

Gate: four clean weekly reports, one expiry that deleted only what it should.

When a run mails a failure: read its `report.md`. A run that timed out can be
resubmitted the same week (the ISO-week `STAMP` resumes it):
`sbatch --mail-user=$CMIP_NOTIFY_EMAIL --export=ALL,MODE=refresh,EXPIRE=execute slurm/update_era5t.sbatch`.
Unapproved `moves-add.yaml` (some file failed): review, approve and apply by
hand, or leave it; the next week's run fetches what is still missing.
Refresh differences: `moves-replace.yaml` (**STOP**, reviewed replace path).

## Phase T5: unattended

After the T4 gate: no more reading every report; look at failure mails
only. Monitoring as in
T4: a failure mail, or a report with `**STALE**` (newest day more than 16
days old).

## Phase T6: site

1. Add `--catalog $L/whoi_era5t.csv` to the summary command in `CLAUDE.md`
   (Commands). `slurm/build_site.sbatch` already reads every enabled catalog.
2. Dataset pages for `era5t` show a "preliminary, rolling 3 months" banner,
   taken from the caveats.
3. In `docs/era5-variables.md`, move the `era5t` bullet from "Proposed" to
   "Current".

## Later: service account

On the new account:
1. Set up the CDS account, accept the four licences, write `~/.cdsapirc`
   (`chmod 600`).
2. Set `export CMIP_NOTIFY_EMAIL=...` in `~/.bashrc` (failure mail; Slurm
   here has no mail domain), then on hydra-l1 run `scripts/schedule.sh`
   (dry run, then `--install`).
3. On the maintainer's account, run `scripts/schedule.sh --remove`.
4. Check the next `report.md`.

The ERA5 monthly job (commented out in `slurm/schedule.cron` until enabled) moves the same way.
