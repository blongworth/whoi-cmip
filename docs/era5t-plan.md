# ERA5T plan: rolling archive of the last 3 months

Working plan for an agent (or person) on hydra. Status: 2026-12-11. Read
`CLAUDE.md` first; its rules win over anything here. Background:
`docs/era5-plan.md` (ERA5, final data), `docs/audit-runbook.md` "Updating
ERA5", `docs/audit-findings.md` ERA5 "ERA5T on the store",
`docs/era5-variables.md`. Open items: `docs/todo.md`.

ERA5 on the store (`era5/reanalysis`, catalog `whoi_era5`) is final ERA5 only
and runs about 3 months behind real time. This plan adds a separate rolling
collection, `era5t`, with the preliminary ERA5T data for the months ERA5 does
not hold yet. Each file is deleted once it is out of the window and final ERA5
for the same period is on the store.

Phases run in order: T1 code, T2 pilot, T3 fill, T4 daily by hand, T5
automate, T6 site. Each has a gate; don't start the next until it passes.
Record each result (date, job id, counts, problems) in
`docs/audit-findings.md` under ERA5, and tick `docs/todo.md`.

## Decisions (Brett, 2026-12-11)

- Go ahead. Not waiting on the PI question (`era5-plan.md` 4a); the PI
  message tells them `era5t` is coming.
- Store location `/proj/cmip6/data/era5t`.
- Expiry **deletes directly**, no quarantine (the data is superseded by
  final ERA5 already on the store). This is the one exception to "never
  delete on `/proj/cmip6`", and only for the expiry step below.
- Republication check: a weekly sampled refresh.
- Jobs run under Brett's account (his `~/.cdsapirc` and `scrontab`) for
  now; a service account later (`scripts/setup_schedule.py` makes the move
  one command on each account).

## Rules for the agent

- **STOP** points (marked below) need the maintainer: approving a move
  manifest, any `apply_moves.py --execute`, `promote_catalog.py --execute`,
  the first `expire_rolling.py --execute`, `setup_schedule.py --install` or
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
- Code phase (T1): the `merra2` branch changes `manifest.py` (`Source`),
  `plan_product.py` and `download.py`, the same files this needs. Start T1
  after `merra2` merges to `main`, or rebase onto it.

## Facts

| | |
|---|---|
| Store tree | `/proj/cmip6/data/era5t` (`store_dir: era5t`), same subtree layout as ERA5 |
| Product manifest | `manifests/products/era5t.yaml` (new) |
| Catalog | `whoi_era5t` (new entry in `manifests/catalogs.yaml`) |
| Run dirs | `/proj/cmip6/updates/era5t/<stamp>/` |
| Staging | `/proj/cmip6/tmp/staging/era5t/<stamp>/` |
| Expiry | deletes directly; log `<run dir>/expire.jsonl` |
| Jobs | `slurm/update_era5t.sbatch` (new): daily, and weekly refresh |
| Schedule | `manifests/schedule.yaml` + `scripts/setup_schedule.py` (new) |
| CDS datasets | the four already licensed for ERA5; same account and `~/.cdsapirc` |
| HDF5 | `export HDF5_USE_FILE_LOCKING=FALSE` |

## What is kept

The ERA5 groups that are updated (the ones with a `cds` block in
`manifests/products/era5.yaml`):

| Group | Variables | File | Per |
|---|---|---|---|
| `single-levels/1hr` | 32 (the 33 in `era5.yaml` minus frozen `geopotential`) | `{date:%Y-%m-%d}_{variable}.nc`, 24 hours | variable, day |
| `single-levels/monthly-means` | 39 | `{date:%Y-%m}_{variable}.nc` | variable, month |
| `pressure-levels/monthly-means` | 5, 37 levels | `{date:%Y-%m}_{variable}.nc` | variable, month |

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
| Days held | 58 (early in a month) to ~94 (around the 8th, before the oldest month expires) |
| **On disk** | **~50-80 GB, peak ~80 GB** (no quarantine), plus ≤1 GB/day of staging |
| CDS traffic | initial fill ~60 GB; then ~25 GB/month plus ~1 GB/week for the refresh |
| CDS requests | ~32 a day (~1 min each, ~10 min with 4 workers); ~44 monthly-means a month |

## Expiry

A file leaves `era5t` only when **both** of these hold:
1. Its period is before the window start.
2. The matching file in `era5/reanalysis` is `present_ok` with every step
   `expver` `0001` (`cds.status(..., check_expver=True)` on the ERA5
   manifest). For a monthly mean, the ERA5 year file must hold that month as
   final.

Until then the ERA5T file stays. It covers the days after a month turns over
and before the ERA5 monthly run on the 8th has installed the final data.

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
- Per-run cap (40 days × 32 variables plus the monthly means). Above it, the
  script stops and reports instead of deleting.

## Republication

The CDS can reissue ERA5T without a flag (it did in January 2025). Weekly
refresh run (`MODE=refresh`):
- Re-fetch every monthly-means file in the window (cheap).
- Re-fetch a sample of 1hr files: one day per variable, rotating through the
  window.
- Compare values with the store files and report any difference.
- A difference triggers a full re-fetch of the affected range. It goes
  through the reviewed replace path (`plan_moves.py replace`, **STOP**).

Brett also checks the Copernicus ERA5 known-issues page once a month.

## Phase T1: code (offline, with tests)

Reuse the ERA5 pipeline; no new pipeline.

- `src/whoi_cmip/manifest.py`:
  - `Source`: `window: final | rolling` (default `final`), `latency_days`,
    `accept_expver: list[str]`.
  - `ProductGroup`: allow cds groups with monthly files (`{date:%Y-%m}`)
    besides daily and yearly (the `date_spec` helper exists).
- `src/whoi_cmip/cds.py`:
  - `rolling_window(today, lag, latency_days)`, next to `final_through` and
    `default_window`.
  - `expected()` handles monthly files.
  - `status()` and `check_fetched()` use `accept_expver`.
  - New `expired(m_rolling, m_final, store_root, today)`: the files eligible
    to expire (uses `status()` on the ERA5 manifest).
- `scripts/plan_product.py`: with `window: rolling`, the default window is
  `rolling_window`. The "end after newest final month" refusal applies only
  to `window: final`, so ERA5 is unchanged.
- `src/whoi_cmip/download.py`: at the newest edge, a CDS "not available yet"
  failure is status `not_yet_available`. It is retried next run and is not
  an error.
- `scripts/expire_rolling.py` (new):
  `--product manifests/products/era5t.yaml --final manifests/products/era5.yaml --store-root /proj/cmip6/data [--execute]`.
  Lists `cds.expired()`, applies the safeguards above, deletes with
  `--execute`, writes `expire.jsonl`. No move manifest: there is nothing to
  approve or roll back.
- `manifests/products/era5t.yaml` (new):
  - groups as in "What is kept";
  - `source: {kind: cds, window: rolling, expver: "0005", accept_expver: ["0005", "0001"], final_lag_months: 3, latency_days: 6, auto_install: none}`;
  - citation, licence and acknowledgment as ERA5, plus "preliminary ERA5T"
    wording (CONFIRM Brett).
- `manifests/catalogs.yaml`: an `era5t` entry:
  - root `/proj/cmip6/data/era5t`, builder `reanalysis`, spec
    `products/era5t.yaml`, output `whoi_era5t`;
  - `enabled: false` until it is built and checked;
  - caveats: preliminary; a rolling window; files removed once final ERA5
    has them; can differ from final; cite as ERA5T.
- `slurm/update_era5t.sbatch` (new), in this order:
  1. plan (rolling window);
  2. download;
  3. install additions (auto only from T5);
  4. `expire_rolling.py` (dry run until T5, then `--execute`);
  5. rebuild, check and promote `whoi_era5t`;
  6. write `report.md`.

  `MODE=refresh` runs the weekly re-fetch and compare instead. The steps
  are copied from `slurm/update_product.sbatch`; ERA5's job is not changed.
- **Schedule setup for any account**, so moving to a service account is one
  command on each account:
  - `manifests/schedule.yaml` (new): one entry per job, with `name`, `cron`,
    `command` (an `sbatch --export=...` line run from the repo root),
    `enabled` and `needs` (e.g. `cdsapirc`). The script hard-codes no job
    list. Entries:

    | name | cron | job | enabled |
    |---|---|---|---|
    | `era5t-daily` | `0 9 * * *` | `slurm/update_era5t.sbatch` | yes |
    | `era5t-weekly-refresh` | `0 12 * * 0` | same, `MODE=refresh` | yes |
    | `era5-monthly` | `0 6 8 * *` | `slurm/update_product.sbatch` | no, until `era5-plan.md` phase 3 |

  - `scripts/setup_schedule.py` (new; runs on the hydra login node in
    seconds):
    - Dry run by default: prints the block it would install and a diff
      against the current `scrontab -l`.
    - `--install` writes the block; `--remove` takes it out (the old account,
      after a handover); `--only <name>` limits it to some entries.
    - Owns only a marked block (`# >>> whoi-cmip schedule (managed) >>>` to
      `# <<< whoi-cmip schedule (managed) <<<`) and leaves the account's
      other entries alone. Re-running replaces the block.
    - Writes absolute paths (the repo checkout, `uv`, `logs/`); each entry
      `cd`s to the repo first. It refuses to run from a `.worktrees/`
      checkout or a dirty tree, so jobs run committed code.
    - Preflight, each check reported pass or fail; `--install` is refused if
      any check fails:
      - `scrontab` and `sbatch` are on PATH;
      - `uv sync --frozen` works;
      - `logs/` is writable;
      - for `needs: cdsapirc`, `~/.cdsapirc` exists with mode 600 (checked
        with `stat` only, never read or printed);
      - write access to `/proj/cmip6/updates/<product>`,
        `/proj/cmip6/tmp/staging/<product>`, the product's store dir and
        `/proj/cmip6/catalog/live`;
      - the CDS is reachable (`curl -sI`).

      The CDS licences can't be checked this way. The script reminds the
      user to accept the four ERA5 licences on a new account.
    - Prints the handover steps but never runs them: install on the new
      account, `--remove` on the old one, then read the next `report.md`.
- Tests:
  - rolling-window dates across month and year ends;
  - monthly-file `expected()`;
  - expver acceptance;
  - expiry on a tmp store:
    - deletes only out-of-window files whose ERA5 file is `0001`;
    - keeps them when the ERA5 file is missing, ERA5T or unreadable;
    - refuses paths outside the tree and non-rolling products;
    - honours the cap;
  - ERA5 planning unchanged;
  - `era5t` variables equal ERA5's updated variables;
  - schedule (with `scrontab` stubbed):
    - block rendering;
    - replace and remove leave other lines alone;
    - disabled entries are left out;
    - a failed preflight blocks `--install`.

Gate: `uv run ruff check && uv run ruff format --check && uv run pytest`
pass. `plan_product.py` for `era5` with a fixed `--today` gives the same
output before and after.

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

**STOP**: Brett creates `/proj/cmip6/data/era5t` and sets its group and
permissions.

Plan one day and one monthly mean (no network, seconds):

```bash
uv run scripts/plan_product.py --product $P --store-root $STORE \
    --out $R/plan --fetch-out $R/fetch.yaml \
    --group single-levels/1hr --variable 2m_temperature \
    --window <a day in the window> <same day>
uv run scripts/plan_product.py --product $P --store-root $STORE \
    --out $R/plan-mon --fetch-out $R/fetch-mon.yaml \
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
Brett approves and applies.

Gate: both files installed under `data/era5t`; headers recorded.

## Phase T3: fill the window

```bash
sbatch --export=ALL,STAMP=<stamp> slurm/update_era5t.sbatch
```

About 32 × ~70 day files plus the monthly means, ~60 GB. Expect every status
`downloaded` or `not_yet_available` (only at the newest edge). The additions
stay unapproved (`auto_install: none`). **STOP**: Brett approves and applies
`moves-add.yaml`.

Then build and check `whoi_era5t` (the job does it once files are
installed; or by hand as in `era5-plan.md` 1c with `--product era5t`).
**STOP**: Brett sets `enabled: true` in `catalogs.yaml` and runs
`promote_catalog.py --execute`.

Gate: `plan_product.py` shows no `missing` in the window except the newest
edge; catalog checks pass.

## Phase T4: daily by hand (about 2 weeks)

Submit the job by hand each day. Include one month turnover and the ERA5
monthly run on the 8th. Expiry runs as a dry run. Read its list:
- it must hold only files ERA5 has as final;
- nothing from inside the window;
- nothing under any other tree.

**STOP**: the first time, Brett runs
`uv run scripts/expire_rolling.py --product $P --final manifests/products/era5.yaml --store-root $STORE --execute`
by hand.

Run `MODE=refresh` once and check the comparison report.

Gate: no gaps in the window, catalog checks pass every day, and the expiry
list was right.

## Phase T5: automate

1. Set `auto_install: additions` in `era5t.yaml` (commit) and switch the job
   to `expire_rolling.py --execute` (commit).
2. On Brett's account, from the main checkout (not a worktree), run the dry
   run:

   ```bash
   uv run scripts/setup_schedule.py --only era5t-daily --only era5t-weekly-refresh
   ```

   Read the preflight and the block. **STOP**: Brett runs the same command
   with `--install`.
3. Every run writes `report.md`. Flag a run with failures, a deletion over
   the cap, a refresh that found differences, or no new day for more than
   3 days.

Gate: a week of unattended runs with clean reports.

## Phase T6: site

1. Add `--catalog $L/whoi_era5t.csv` to the summary step
   (`CLAUDE.md` Commands, the nightly build).
2. Dataset pages for `era5t` show a "preliminary, rolling 3 months" banner,
   taken from the caveats.
3. In `docs/era5-variables.md`, move the `era5t` bullet from "Proposed" to
   "Current".

## Later: service account

On the new account:
1. Set up the CDS account, accept the four licences, write `~/.cdsapirc`
   (`chmod 600`).
2. Run `scripts/setup_schedule.py` (dry run, then `--install`).
3. On Brett's account, run `scripts/setup_schedule.py --remove`.
4. Check the next `report.md`.

The ERA5 monthly job (`era5-monthly`, once enabled) moves the same way.
