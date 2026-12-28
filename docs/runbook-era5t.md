# ERA5T runbook: the rolling archive of the last 3 months

Operations for `era5t`, the preliminary ERA5 data for the months final ERA5
(`era5/reanalysis`) does not hold yet. It runs by itself once a week; this is
what it does, what to check, and what to do when it fails. Design history
and the build phases (T1-T3): `docs/archive/era5t-plan.md`. Open items:
`docs/todo.md`.

## At a glance

| | |
|---|---|
| Store tree | `/proj/cmip6/data/era5t`, same subtree layout as ERA5 |
| Product manifest | `manifests/products/era5t.yaml` |
| Catalog | `whoi_era5t` (`manifests/catalogs.yaml`), promoted by the job |
| Job | `slurm/update_era5t.sbatch` |
| Schedule | Mondays 03:00 UTC, cron on hydra-l1 (`slurm/schedule.cron`, installed by `scripts/schedule.sh`) |
| Run dirs | `/proj/cmip6/updates/era5t/<ISO week>/` (`report.md` first) |
| Staging | `/proj/cmip6/tmp/staging/era5t/<ISO week>/` |
| Logs | `/proj/cmip6/logs/`: `cron.log` (the submit), `update_era5t_<job id>.out` (the job); `wcmip logs era5t` |
| Failure mail | Slurm mails `$CMIP_NOTIFY_EMAIL` (set in `~/.bashrc`; written into the cron line) |
| Credentials | `~/.cdsapirc` (mode 600) of the account that owns the crontab |
| On disk | ~85 GB (2026-12-28), no quarantine |

`era5t` never writes under `era5/reanalysis`, and the ERA5 jobs never touch
`data/era5t`. The one link is read-only: expiry checks that ERA5 holds a
period as final before deleting the ERA5T copy.

## What the weekly run does

`MODE=refresh EXPIRE=execute`, in order:

1. **Plan** the window (`plan_product.py --refresh`): every missing day and
   month file, plus a refresh sample (below).
2. **Download** from the CDS (`download_product.py --month-requests`: one
   request per variable and month, split into day files). Days at the newest
   edge that the CDS doesn't serve yet are `not_yet_available`, not errors.
3. **Install additions** (`plan_moves.py install --auto-approve`,
   `apply_moves.py`): only if every file passed its checks
   (`auto_install: additions`); otherwise nothing is installed and
   `moves-add.yaml` waits for review.
4. **Refresh compare** (`compare_refresh.py`): re-fetched files against the
   store. Differences get an unapproved `moves-replace.yaml`.
5. **Expire** (`expire_rolling.py --execute`): delete files that are before
   the window and held as final by ERA5 (see "Expiry").
6. **Catalog**: if anything was installed or deleted, rebuild `whoi_era5t`,
   check it against live, back up live into the run dir
   (`catalog/live-before/`), promote with `--allow-drop`.
7. **Freshness**: the newest hourly day on the store.
8. **Report**: `report.md` in the run dir.

The job exits 1, and Slurm mails, on: a failed download or check, a
refresh difference, an expiry problem (a re-check that kept a file, the
per-run cap, an unreadable store), a failed catalog check or refused
promotion, or a stale store (newest day more than `STALE_DAYS`, 16, old).
The time limit (12 h) also mails. `tests/test_update_jobs.py` checks each of
these paths.

## Window and contents

- **Start:** the day after ERA5's newest final month (3 months back).
  **End:** today minus 6 days (`latency_days`). So: the current month and
  the two before it. Monthly means appear around the 6th of the next month.
- **expver:** ERA5T is `0005`; a period the CDS already serves as final
  (`0001`) is accepted. Anything else is `content_bad`.
- **Variables:** the ERA5 groups that are updated, same variables (a test
  keeps `era5t.yaml` equal to `era5.yaml`):

  | Group | Variables | File |
  |---|---|---|
  | `single-levels/1hr` | 38 (ERA5's 39 minus frozen `geopotential`) | `{date:%Y-%m-%d}_{variable}.nc` |
  | `single-levels/monthly-means` | 42 | `{date:%Y-%m}_{variable}.nc` |
  | `pressure-levels/monthly-means` | 5, 37 levels | `{date:%Y-%m}_{variable}.nc` |

## Expiry

The one automated deletion on `/proj/cmip6` (decision 2026-12-11,
`CLAUDE.md`). A file leaves `era5t` only when **both** hold:

1. its period is before the window start;
2. the matching ERA5 file in `era5/reanalysis` holds that whole period with
   every step `expver` `0001` (for a monthly mean, the ERA5 year file holds
   that month as final).

Until then it stays, which covers the gap between a month leaving the window
and the ERA5 monthly run installing it.

Safeguards in `expire_rolling.py`: deletes only regular files under
`data/era5t` that match an `era5t` group (no symlinks); refuses a product
that is not `window: rolling`; re-checks both conditions per file just
before deleting; deletes nothing if the check fails as a whole (mount or
manifest problem); dry run unless `--execute`; per-run cap
(`--max-files`); every deletion logged to `expire.jsonl` with the ERA5 file
that justified it.

Files of variables no longer in the manifest are never listed, so never
deleted, and `expire.md` does not mention them; they show up in
`whoi_era5t_invalid.parquet` ("matches no group in the product manifest").
Quarantine them by hand when a variable is dropped.

## Republication

The CDS can reissue ERA5T with no flag (it did in January 2025). Every
weekly run re-fetches all monthly-means files in the window and one day per
hourly variable (rotating weekly) and compares values. A difference exits 1
and leaves an unapproved `moves-replace.yaml`. Also check the Copernicus
ERA5 known-issues page once a month.

## When a failure mail arrives

Read `report.md` in `/proj/cmip6/updates/era5t/<ISO week>/`, then:

| Report says | Do |
|---|---|
| download exit code not 0 | Look at `download.parquet` (status per file). CDS outages and queue limits pass; resubmit (below) or let next week's run fetch what is missing. |
| additions: NOT approved | Some file failed. Review `moves-add.yaml` and approve and apply by hand, or leave it for next week. |
| replacement moves waiting for review | Refresh difference: read `refresh.md`; **reviewed replace path** (`plan_moves.py replace` output, approve, `apply_moves.py`). |
| expiry problem | Read `expire.md` and the job log (`kept ...` lines). Nothing was deleted that failed its re-check. |
| check_catalog failed / promote refused | Live catalog unchanged. Read `catalog/checks/whoi_era5t.json`. Live files from before are in `catalog/live-before/`. |
| **STALE** | No new hourly day for 16+ days: look at the last few run dirs and `/proj/cmip6/logs/cron.log` (is cron still submitting?). |
| no `report.md` | The job died early or hit the time limit: `/proj/cmip6/logs/update_era5t_<id>.out`. |

Resubmit in the same week (the ISO-week `STAMP` resumes: the plan and
staged files are reused):

```bash
cd ~/whoi-cmip && mkdir -p logs
sbatch -o /proj/cmip6/logs/%x_%j.out --mail-user=$CMIP_NOTIFY_EMAIL --export=ALL,MODE=refresh,EXPIRE=execute slurm/update_era5t.sbatch
```

`MODE=update` skips the refresh compare. There is no dry run of the whole
job: `EXPIRE=dry` only skips deletions; downloads, installs and promotion
still happen. To see what expiry would do without deleting:

```bash
uv run scripts/expire_rolling.py --product manifests/products/era5t.yaml \
    --final manifests/products/era5.yaml --store-root /proj/cmip6/data \
    --out /tmp/expire-check
```

## Schedule

The cron line only submits the job. `scripts/schedule.sh` (dry run by
default) checks that `crond` runs on this node (only hydra-l1; `scrontab` is
disabled on hydra), the checkout is on `main`, clean and not a worktree,
`~/.cdsapirc` is mode 600, and `CMIP_NOTIFY_EMAIL` is set; it then shows the
crontab diff. `--install` writes its own marked block, `--remove` deletes it.

```bash
ssh hydra-l1
cd ~/whoi-cmip && git pull --ff-only && uv sync --frozen
scripts/schedule.sh            # checks and diff
scripts/schedule.sh --install
crontab -l
```

Re-run `--install` after changing `slurm/schedule.cron`, or if hydra-l1 is
rebuilt. Mondays 03:00 UTC (`CRON_TZ=UTC`): night in Europe, off-peak for
the CDS (2026-12-18). Keep our own ERA5 backfill jobs off Sunday nights;
they share the account's CDS queue.

## Changing variables

`era5t.yaml` follows the ERA5 groups that are updated; `tests/test_era5t.py`
fails if they differ. Change both manifests together (and the expiry cap in
`expire_rolling.py`, sized for 38 hourly variables). The next run fetches
added variables for the whole window; files of dropped variables need a
quarantine by hand (see "Expiry").

## Moving to another account

On the new account:
1. CDS account, accept the four ERA5 licences, write `~/.cdsapirc`
   (`chmod 600`).
2. `export CMIP_NOTIFY_EMAIL=...` in `~/.bashrc`; on hydra-l1,
   `scripts/schedule.sh`, then `--install`.
3. On the old account, `scripts/schedule.sh --remove`.
4. Check the next `report.md`.

The ERA5 monthly job (commented out in `slurm/schedule.cron`) moves the same
way. Directories under `data/era5t` need group `sg-cmip6-mgr` and setgid
first (`docs/todo.md`).
