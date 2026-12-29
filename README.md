# whoi-cmip

Code and operations for WHOI's shared climate-data store: the CMIP6 and
reanalysis holdings on VAST (`/proj/cmip6`), their intake-esm catalogs, and
the static site at `cmip.whoi.edu` (Quarto, in `site/`).

This page is the starting point for a maintainer: what runs where, how to
set up an account, what to do when something fails, and where the details
are. Agents also read `CLAUDE.md` (rules for automated work in this repo).

## How it fits together

```
providers (ESGF, CDS, PSL, NASA, Globus, ...)
   │  plan_product → download_product → plan_moves → apply_moves   (HPC)
   ▼
/proj/cmip6/data        the store (VAST), CMIP DRS / provider layout
   │  build_catalog → check_catalog → promote_catalog              (HPC, Slurm)
   ▼
/proj/cmip6/catalog/live  intake-esm CSV + JSON, one per product
   │  summarize_catalog → quarto render → publish_site             (HPC, Slurm)
   ▼
/proj/cmip6/site        site releases + LATEST
   │  pull_site.sh every 15 min                                    (VM)
   ▼
https://cmip.whoi.edu   Apache on a WHOI VM; also serves .nc downloads
```

Everything that changes the store is planned first, written to a manifest,
and applied only with `--execute` after review. Data-touching scripts are a
dry run by default.

## Where things run

| Where | What |
|---|---|
| hydra login node | `uv sync`, planning, small downloads, `sbatch` |
| hydra-l1 | the only node running `crond`: scheduled jobs (`scrontab` is disabled on hydra) |
| Slurm compute nodes | builds, checks, scans, large downloads; jobs use `uv run --frozen` |
| hydra DTN | ESGF queries (needs outbound HTTPS) |
| VM (`cmip.whoi.edu`) | Apache; `/vast/cmip6` is `/proj/cmip6` mounted read-only; `cmip-pull.timer` |
| GitHub Actions | checks only (`.github/workflows/check.yml`; `apache.yml` when `infra/apache/` changes); never deploys |

## What runs, and when

| Job | Trigger | Entry point | Writes | On failure |
|---|---|---|---|---|
| ERA5T rolling archive | cron, Mondays 03:00 UTC, hydra-l1 | `slurm/update_era5t.sbatch` (installed by `scripts/schedule.sh` from `slurm/schedule.cron`) | `/proj/cmip6/updates/era5t/<ISO week>/` (incl. `report.md`), `data/era5t`, `catalog/live/whoi_era5t.*` | Slurm mails `$CMIP_NOTIFY_EMAIL`; see `docs/runbook-era5t.md` |
| ERA5 monthly update | by hand for now (cron line commented out in `slurm/schedule.cron`) | `wcmip update era5 --submit` (`slurm/update_product.sbatch`) | `/proj/cmip6/updates/era5/<date>/`, additions in `data/`, `catalog/live/whoi_era5.*` | `docs/era5-plan.md`, `docs/audit-runbook.md` "Updating ERA5" |
| Catalog rebuild | by hand | `wcmip catalog build` (`slurm/build_catalog.sbatch`), then `wcmip catalog promote` | `/proj/cmip6/updates/<product>/<date>_catalog/`, then `catalog/live` | `docs/audit-runbook.md` 8 |
| Site build and publish | by hand | `wcmip site --submit` (`scripts/submit_site_build.sh`, `slurm/build_site.sbatch`) | `/proj/cmip6/site/releases/<stamp>/`, `LATEST` | `docs/runbook-site.md` |
| Site pull | systemd timer on the VM, every 15 min | `infra/vm/pull_site.sh` | `/srv/cmip/{staging,current}` | `journalctl -u cmip-pull`; `docs/runbook-site.md` |

How often the non-CMIP6 catalogs are rebuilt (on a schedule or on demand) is
not decided yet (`docs/todo.md`, "Data updates").

Failure mail: Slurm here has no mail domain, so a job mails no one unless it
is submitted with `--mail-user`. The cron lines and `wcmip` add it; for an
`sbatch` by hand, add `--mail-user=$CMIP_NOTIFY_EMAIL --mail-type=FAIL` and
`-o /proj/cmip6/logs/%x_%j.out`.

Cron runs whatever is checked out in the scheduled checkout on hydra-l1
(clean, on `main`; `scripts/schedule.sh` checks this). After pulling a change
to `slurm/schedule.cron`, run `scripts/schedule.sh --install` there again.
ERA5 backfills share the CDS queue with ERA5T: keep them off Sunday nights
(US Eastern).

## The `wcmip` command

The common jobs, from any directory. `uv sync` installs it in the checkout's
`.venv`; in a clone, use `uv run wcmip`. Commands that submit a job only print
it unless `--submit` is given.

| Command | Does |
|---|---|
| `wcmip status` | checkout, cron, jobs, newest reports, live catalogs, site release |
| `wcmip logs [job or name]` | list the newest logs, or show one |
| `wcmip update era5` / `era5t` | the CDS update jobs |
| `wcmip catalog build [product]`, `wcmip catalog promote ...` | build and check; promote (dry run unless `--execute`) |
| `wcmip vocab`, `wcmip holdings`, `wcmip site` | vocabulary, store inventory, site build |
| `wcmip schedule [--install, --remove]` | the cron block (`scripts/schedule.sh`) |
| `wcmip pull` | update this checkout to `main`; refuses while one of its jobs runs |
| `wcmip run <script> ...` | any script in `scripts/` or `scripts/audit/`, run from the checkout |

## Store layout

```
/proj/cmip6/data/         holdings: cmip6/ (DRS layout), era5/, era5t/, reanalysis/, ocean_reanalysis/, cmems/, prism/, cesm/
/proj/cmip6/catalog/next  built catalogs waiting for promotion
/proj/cmip6/catalog/live  catalogs in use (read by the site build and by users)
/proj/cmip6/site/         site releases (14 kept)
/proj/cmip6/catalog/ncinfo       file header checks, <tree>/<date>/ (check_nc)
/proj/cmip6/catalog/vocab-cache  variable samples for the vocabulary
/proj/cmip6/updates/      every run, <product or audit>/<stamp>/: plans, reports, move logs
/proj/cmip6/logs/         Slurm job logs and cron.log
/proj/cmip6/tmp/          staging (downloads) and quarantine (files set aside, never deleted by scripts)
```

These locations are defined once in `src/whoi_cmip/paths.py`. The sbatch
and shell defaults repeat them, and `tests/test_paths.py` fails if the two
disagree, so a move of the store means editing both.

The store is shared by several accounts: group `sg-cmip6-mgr`, files 664,
directories 2775 (the jobs set `umask 002`; `scripts/audit/fix_modes.py`
repairs old files).

Never move, rename or delete on `/proj/cmip6` by hand: changes go through a
move manifest (`plan_moves.py` → review → `apply_moves.py --execute`,
undo with `rollback_moves.py`). The one automated deletion is ERA5T expiry
(`docs/runbook-era5t.md`, "Expiry").

## Account setup (once per account)

For the service account use `scripts/setup_service_account.sh` and
`docs/service-account.md` instead. For a personal account:

On a hydra login node (details: `docs/audit-runbook.md`, "HPC setup"):

```bash
curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh   # ~/.local/bin/uv
echo 'export PATH="$HOME/.local/bin:$PATH"; export UV_LINK_MODE=copy; umask 002' >> ~/.bashrc
git clone https://github.com/blongworth/whoi-cmip.git && cd whoi-cmip
uv sync --all-groups
```

Then, as needed:

- **Quarto** 1.10.19 in `~/opt/quarto` (same version as CI; `site/README.md`).
- **Notebook filter**, once per clone: the three `git config` lines in
  "Development", "Notebooks in git".
- **Failure mail:** `export CMIP_NOTIFY_EMAIL=<address>` in `~/.bashrc`.
  Slurm here has no mail domain, so without `--mail-user` failure mail
  reaches no one. `submit_site_build.sh` and the cron lines use it.
- **Unix group** `sg-cmip6-mgr` (write access to the store).
- **cron** on hydra-l1 needs the account in `/etc/cron.allow` (ask HPC).

Credentials, by name only (never in the repo, logs or chat):

| For | Where it lives | Used by |
|---|---|---|
| Copernicus CDS (ERA5, ERA5T) | `~/.cdsapirc`, mode 600; the four ERA5 dataset licences accepted on the CDS site | `download_product.py`, the update jobs |
| NASA Earthdata (MERRA-2) | `$EARTHDATA_TOKEN`, `~/.config/earthdata/token`, or `~/.netrc` | `opendap.py` |
| Globus (ESGF repairs, large transfers) | `~/.globus` (interactive `download_globus.py login`) | `download_globus.py` |
| GitHub | your own account | merging to `main` |
| VM | sudo on the VM (WHOI IT) | `infra/vm/setup.sh`, `pull_site.sh --rollback` |

## Common tasks

- **Change a site page:** `docs/runbook-site.md`, "Change a page".
- **Rebuild and promote a catalog:** `slurm/build_catalog.sbatch`, then
  `scripts/promote_catalog.py` (dry run, then `--execute`), then the store
  vocabulary and a site build: `docs/audit-runbook.md` 8 and 8b.
- **Refresh the store inventory** (files and TB on the Products and Store
  contents pages): `scripts/submit_holdings_build.sh`, review
  `holdings_changes.md`, promote `whoi_holdings.json` to `live` by hand,
  build the site. After store changes to a non-CMIP6 product, and monthly
  after the ERA5 update: `docs/audit-runbook.md` 8c.
- **Add a product:**
  1. write `manifests/products/<product>.yaml` (copy a similar one);
  2. `plan_product.py`, review `plan.md`;
  3. `download_product.py` into staging (Slurm job above 5 GB);
  4. `plan_moves.py install`, review, fill in `approved_by` / `approved_on`,
     `apply_moves.py --execute`;
  5. add or enable the product in `manifests/catalogs.yaml` (citation and
     licence filled in);
  6. build, check and promote its catalog;
  7. refresh the store inventory (8c), so the product has file counts;
  8. build the site.

  Worked example: `docs/audit-runbook.md`, "Adding a reanalysis product".
- **Repair CMIP6 files from ESGF:** `docs/audit-runbook.md` 3b-7.
- **Roll back the site:** `docs/runbook-site.md`, "Bad release".

## When something fails

- **ERA5T weekly run:** read `report.md` in
  `/proj/cmip6/updates/era5t/<ISO week>/` and the job log
  (`wcmip logs era5t`; `/proj/cmip6/logs/update_era5t_<job>.out`).
  Resubmitting in the same week resumes:
  `wcmip update era5t --mode refresh --expire execute --submit`.
  Files that failed a check are not installed (`moves-add.yaml` waits for
  review); a refresh difference writes an unapproved `moves-replace.yaml`.
  Both are in `docs/runbook-era5t.md`.
- **Site build:** nothing changes on the site until a complete release is
  published. `docs/runbook-site.md`, "A build failed on HPC".
- **VM refuses a release:** the site stays on the previous one.
  `docs/runbook-site.md`, "A release failed its checks".
- **A catalog check fails:** `promote_catalog.py` refuses, and `live` keeps
  the previous catalog. Read the check report. The update jobs copy the old
  `live` files to `<run>/catalog/live-before/` for rollback.
- **Cron itself:** `/proj/cmip6/logs/cron.log` records each submit; `crontab -l` shows the installed block and the
  checkout path.

There is no alert yet for a cron job that stops submitting, for VM pull
failures, or for certificate expiry (`docs/runbook-site.md`, "Alerts and
checks").

## Handing over to another account

Scheduled jobs, failure mail and the CDS key belong to the account that runs
them (currently a personal account). The move to a service account, step by
step: `docs/service-account.md`. In short:

1. On the new account: the setup above, a clean checkout of `main`, CDS
   licences and `~/.cdsapirc`, `CMIP_NOTIFY_EMAIL`, group membership, and
   `/etc/cron.allow` on hydra-l1.
2. On hydra-l1, first `scripts/schedule.sh --remove` on the old account, then
   on the new one `scripts/schedule.sh` (dry run) and `--install`. In the
   other order both could run the job.
3. Check the next ERA5T `report.md`.

Also hand over:

- the GitHub repository: it is under a personal account; transfer it (or
  move it to a WHOI organization) and update `github_repo` in
  `site/_variables.yml`, the navbar link in `site/_quarto.yml`, and the HPC
  checkout's remote;
- the CDS and Earthdata accounts, if they are personal;
- the VM contacts at IT (patching, certificate renewal: `docs/runbook-site.md`,
  "Upgrades");
- the open decisions in `docs/audit-findings.md` ("Summary", "Owners") and
  `docs/todo.md`.

## Repository

```
src/whoi_cmip/   library: drs.py (DRS facets), catalog_schema.py (catalog and site
                 columns), manifest.py (all YAML schemas), cds/opendap/products
                 (fetch backends), moves/movelog (store changes), catalog/ (builders),
                 cli.py (the wcmip command)
scripts/         pipeline tools; scripts/audit/ audit and repair tools (below)
slurm/           sbatch jobs; each file's header says how to submit it
manifests/       YAML: catalogs.yaml, products/, core.yaml, globus.yaml (inputs);
                 moves/, repairs/, fetch/ (per-run manifests; manifests/README.md)
vocab/           variable-definition sources for the store vocabulary
site/            Quarto site (site/README.md)
infra/           VM: Apache config, pull timer, setup script
tests/           pytest; fixtures in tests/fixtures/
docs/            runbooks, plans, findings (index below)
```

`scripts/`: the pipelines and their tools: `plan_product`,
`download_product`, `plan_moves`, `apply_moves`, `rollback_moves`,
`compare_refresh`, `expire_rolling`, `rolling_newest`, `check_nc` (ncinfo
for generic catalogs), `build_catalog`, `check_catalog`, `promote_catalog`,
`enabled_catalogs`, `summarize_catalog`, `summarize_other` (store
inventory `whoi_holdings.json`), `submit_holdings_build.sh` (rebuilds it),
`write_site_config`, `localize_site_scripts` (Quarto
post-render), `publish_site.sh`, `submit_site_build.sh`, `schedule.sh`,
`setup_service_account.sh`, `build_vocab`, `scan_var_attrs`, `fetch_vocab_sources`, `vendor_js`, and
`make_sample_catalog` (small catalog for development). `tmux-cmip.sh` is a
personal convenience for long interactive sessions.

`scripts/audit/`: audit and repair tools, run by hand when needed: the
holdings scan (`scan_holdings`, `summarize_scan`, `du_shard.sh`), gap and problem checks (`find_gaps`,
`cmip6_issues`), ESGF repairs and Globus transfers (`check_esgf`, `plan_repairs`,
`plan_additions`, `download_esgf`, `download_globus`, `verify_checksums`),
`extract_archives` (ORAS5), and `fix_modes` (group and modes of shared
files).

## Docs

Operations (how to run and fix what exists):

| Doc | What it is |
|---|---|
| [`docs/runbook-era5t.md`](docs/runbook-era5t.md) | the weekly ERA5T job: what it does, failure mail, expiry, schedule |
| [`docs/service-account.md`](docs/service-account.md) | the service account: requests, setup, cutover, daily use |
| [`docs/runbook-site.md`](docs/runbook-site.md) | the site: build, publish, roll back |
| [`docs/audit-runbook.md`](docs/audit-runbook.md) | commands for every HPC step: scan, check, repair, moves, catalogs, vocabulary, adding and updating products |
| [`docs/audit-findings.md`](docs/audit-findings.md) | what the audit found that is still open; start with "Summary" |
| [`docs/todo.md`](docs/todo.md) | open items |

Plans in progress (step by step, with STOP points):

| Doc | What it is |
|---|---|
| [`docs/service-account-plan.md`](docs/service-account-plan.md) | moving to the service account: progress, reasons, order, dates |
| [`docs/era5-plan.md`](docs/era5-plan.md) | ERA5 repair, backfill and monthly updates (its phase 4 is superseded by the ERA5T runbook) |
| [`docs/js-conversion-plan.md`](docs/js-conversion-plan.md) | moving the OJS pages to plain JavaScript |
| [`docs/deploy-plan.md`](docs/deploy-plan.md) | hosting design: pull deploy (built), VM, decisions and open items; its nightly job is target design, not built |

Reference:

| Doc | What it is |
|---|---|
| [`docs/era5-variables.md`](docs/era5-variables.md) | ERA5 variables on the store (rendered to PDF with Quarto) |
| [`docs/vm-spec.md`](docs/vm-spec.md) | the VM as requested from IT (built) |
| [`site/README.md`](site/README.md) | the Quarto site project |
| [`manifests/README.md`](manifests/README.md) | which manifests are inputs and which are per-run records |
| [`docs/archive/`](docs/archive/README.md) | finished plans, run logs and the audit history, kept for the record |

## Development

```bash
uv sync --all-groups
uv run ruff check --fix && uv run ruff format && uv run pytest
uv run quarto preview site        # local site preview (site/README.md)
```

**Notebooks in git.** Notebooks are committed without outputs. A git filter
(`.gitattributes`, `nbstripout`) strips them on `git add`; your working copy
keeps its outputs, and a site build no longer shows up in `git status`. Git
doesn't copy filter settings, so run this once in each clone, after `uv sync`:

```bash
git config filter.nbstripout.clean 'uv run --no-sync nbstripout --keep-id --extra-keys metadata.language_info'
git config filter.nbstripout.smudge cat
git config filter.nbstripout.required true
```

Without it, outputs can be committed; `tests/test_notebooks_stripped.py`
then fails, in CI too.

CI runs the same checks plus shellcheck, a site render from test fixtures,
browser tests and a link check. The Apache config test (`apache.yml`) runs
only when `infra/apache/` changes, or by hand from the Actions page.
`tests/test_update_jobs.py` runs both update jobs with every Python step
stubbed (`tests/update_job_stub.py`): change a job and its test together. It
needs bash >= 4.4, so it is skipped with macOS's `/bin/bash` and runs in CI.

Conventions (follow them in new code):
- **Writes are opt-in.** A script that writes to the store, staging or live
  catalogs is a dry run unless `--execute` (`apply_moves`, `rollback_moves`,
  `download_product`, `expire_rolling`, `promote_catalog`, and the audit
  downloaders). Store and staging roots are required arguments with no
  default, so every run names its target (catalog `--next`/`--live` default
  to `paths.py`). Store changes go through a reviewed move
  manifest; nothing deletes except ERA5T expiry.
- **Inputs are manifests.** YAML in `manifests/`, validated by the pydantic
  models in `src/whoi_cmip/manifest.py` (`load`/`dump`); no dataset lists in
  code. Internal records are dataclasses.
- **HTTP** clients get their session from `http_session.session()` (retry
  with backoff on connection errors and 429/5xx).
- **Locations** default from `src/whoi_cmip/paths.py`; sbatch defaults must
  match it (`tests/test_paths.py`).
- **Output:** results and reports to files (Parquet for tables, Markdown for
  people), progress and problems to stderr with `print`; no `logging`.
- **Layout:** library code in flat modules under `src/whoi_cmip/` (split by
  job, no subpackages); scripts in `scripts/` (recurring) or
  `scripts/audit/` (one-off audit and repair), each with a docstring that
  `--help` prints (`tests/test_scripts_help.py`); Slurm jobs in `slurm/`
  with usage in the header.
- **NetCDF on VAST:** set `HDF5_USE_FILE_LOCKING=FALSE` before HDF5 loads,
  and open multi-file datasets with the synchronous dask scheduler
  (`docs/audit-findings.md`, "Threaded dataset opens").
HPC jobs run committed code from `main`: merge, then `git pull` in the HPC
checkout.
