# To do

Open items as of 2026-11-15, after the non-CMIP6 audit (X1-X4) and the first
three non-CMIP6 catalogs (`era5`, `glorys12v1`, `soda3122`). Details and
numbers: `docs/audit-findings.md`. Nothing here moves, renames, or deletes
anything on `/proj/cmip6`; cleanup items are proposals that go through plan,
approval, apply (`docs/audit-runbook.md`). Tick items off and date them.

## Catalogs and site

- [x] **Copy the new catalogs to `/proj/cmip6/catalog/live`** (HPC, Brett;
  done 2026-11-15). `whoi_era5`, `whoi_glorys12v1` and `whoi_soda3122` (csv,
  `_invalid.parquet`, json) are in `live`.
- [x] **Write `scripts/promote_catalog.py`** (2026-11-20): dry run unless
  `--execute`; refuses without a passing check report newer than the build,
  or on a dataset drop over 5% vs `live` (`--allow-drop`); temp-and-rename
  copy, JSON last. Dry run against the mounted store checked.
- [ ] **Re-run the site summary and render** with every enabled catalog
  (`sbatch slurm/build_site.sbatch` now uses all enabled catalogs by default;
  summary checked locally 2026-11-17: five catalogs, 31,162 datasets), on HPC
  where the notebooks can execute. Check that
  the Products page lists every product (listed-only ones as "path only") with
  their citations, and that Store contents totals look right.
- [ ] **Generate `site/data/holdings.json`** (file counts of the uncatalogued products on Products and Store contents):
  `summarize_other.py --products manifests/catalogs.yaml --site-json
  site/data/holdings.json` on the X4 scans (`runs/2026-11-14_X4`), then commit.
- [ ] **Licences and citations** (`manifests/catalogs.yaml`, marked FILL IN or
  CONFIRM): licence for `soda3122`, `bran2020`, `hycom_gofs30/31`, `eccov5`,
  `prism`, `oras5`, `cfsr932`; confirm the draft citations and the ERA5 DOIs
  and licence text.
- [x] **Self-host plotly.js for the notebook figures** (2026-11-20). Quarto
  adds require.js and jQuery for any HTML cell output, and plotly adds
  plotly.js and MathJax, all from CDNs, which the CSP blocks. They are now in
  `site/vendor/` (`vendor.yml`, with the injected URLs as `aliases`), and the
  post-render step `scripts/localize_site_scripts.py` points the pages at
  them and fails the render if any other external script remains. Both
  notebooks executed locally draw their figures with the production CSP and
  no violations. Also: the blog listing no longer loads MathJax (`html-math-method:
  plain`), `catalog.qmd` loads `htl` from `vendor/`, and `infra/apache/cmip.conf`
  allows `data:` fonts (the OJS runtime's icon font). Installed on the VM
  with `infra/vm/setup.sh`, then rebuilt, published and pulled (2026-12-01).
- [ ] **Quickstart notebook: set `HDF5_USE_FILE_LOCKING=FALSE`** (and the
  synchronous Dask scheduler for multi-file datasets) in the setup cell, as
  `20crv3.ipynb` does; users on hydra hit "NetCDF: HDF error" otherwise
  (`docs/audit-findings.md`, "HDF5 file locking on VAST").
- [x] Show a product's `caveats` (and `open_kwargs`) on its dataset page
  (2026-11-20; rendered, not yet checked in a browser).
- [ ] Optional: `check_nc.py --deep` (reads the last time step of every file)
  on the catalogued products.
- [x] Fix the flaky `tests/test_checksums.py::test_select_and_hash`
  (2026-11-24: the sample now takes healthy files only, ranked by `rel_path`,
  so it no longer depends on the mount point or pytest's temp dir).

- [x] **Catalog the remaining generic products** (tooling done 2026-11-18:
  `exclude`, `time_dim`, `start`/`end` rules, repeated `--ncinfo`,
  `--include-disabled`, the dataset-dir collision check; manifest entries
  written). On HPC, per product in this order: `glorys12v1_statics`,
  `grep_monthly`, `glorys12v1_monthly`, `bran2020`, `grep_daily`,
  `hycom_gofs30`, `hycom_gofs31`, `eccov5`: build with `--include-disabled`, then
  `check_catalog.py --sample-datasets 10`. Gates: catalog + invalid rows = X4
  `.nc` count; invalid reasons are only damaged or excluded; check passes;
  datasets match `find_gaps.py`. Rebuild `glorys12v1` and `soda3122` and diff
  them against `live` (should be identical). Then enable, promote, render.
  Done 2026-11-20: all eight promoted to `live` and enabled (`bran2020`
  after opening all 14 datasets in a Slurm array); `glorys12v1` and
  `soda3122` rebuilt identical to `live`.
- [ ] Re-run the site summary and render with the 13 enabled catalogs
  (`sbatch slurm/build_site.sbatch`); check a HYCOM or ECCO dataset page
  shows the Notes block with the open options. Rendered and published
  2026-12-07 (release `20261207T221423Z`); page check still to do.
- [x] Decided 2026-11-18: catalog `eccov5` (alpha, no final V5 exists);
  keep `prism` listed (no coordinates, intake-esm cannot join it).
- [x] `eccov5`: the latlon one-step files load in date order with
  `decode_times=False` (HPC 2026-11-20).
- [x] HPC builds 2026-11-20: `glorys12v1_statics`, `grep_monthly`,
  `glorys12v1_monthly`, `bran2020`, `grep_daily` pass every gate.
- [x] `hycom_gofs30`, `hycom_gofs31` and `eccov5` load with their
  `open_kwargs` (HYCOM `tau`, ECCO lat-lon `months since`; HPC 2026-11-20).
- [ ] Repair proposals: move the complete nested ECCO `THETA_1992.nc` over
  the truncated one (done 2026-12-07, `manifests/moves/2026-12-07-ecco-theta1992.yaml`); ~~quarantine HYCOM `1999/1992/` stray file~~ (done
  2026-12-07).

- [x] **Build the store vocabulary on HPC** (live 2026-11-23;
  `docs/audit-runbook.md` 8b). All ERA5 variables matched the ECMWF
  database: by long name, `GRIB_paramId`, short name, or the
  `p<param>.<table>` names of GRIB1 parameters with no short name
  (`p71.162` = 162071), so no parameter ids are needed in `era5.yaml`.
- [ ] **Vocabulary in the build pipeline.** For now it is a by-hand step of
  catalog promotion (`docs/audit-runbook.md` 8, "Promoting a catalog").
  Make it part of the pipeline: run the vocabulary scan and build after each
  catalog build (`slurm/scan_var_attrs.sbatch` then
  `slurm/build_vocab.sbatch`, chained with `--dependency=afterok`), have
  `promote_catalog.py` promote the vocabulary with the catalogs, and fail
  promotion if `check_catalog.py --vocabulary` does not pass.
- [ ] **Parquet catalogs** (found 2026-11-23). intake-esm 2025.12.12 (current
  on PyPI and conda-forge) opens a JSON whose `catalog_file` is `.parquet`;
  writing Parquet and real list columns (`variable_id`) are merged upstream
  (intake/intake-esm #797, #802) but not released. Blocker: 2025.12.12 pins
  `polars<1.33`, so with our `polars>=2.0.0` uv resolves 2025.7.9 (CSV only),
  and users on a recent polars can't open Parquet; the open refactor (#800)
  moves to `polars>=1.34`. Plan: once a release lifts the cap, raise the
  `intake-esm` pin, time CSV against Parquet on the sample catalog, and have
  the build also write `whoi_<output>.parquet` plus its own JSON next to the
  CSV. Keep CSV as the published default until users can be told a minimum
  intake-esm version; `summarize_catalog.py`, `check_catalog.py`,
  `build_vocab.py` and the docs read `.csv` today.
- [x] **ERA5 variables load as coordinates** (2026-12-10). intake-esm keeps
  as data only the names in the catalog's variable column, which was
  `variable_id` (the CDS name, `2m_temperature`); the files hold `t2m`, so
  every multi-file ERA5 dataset loaded its variable as a coordinate and
  failed `data_vars`. New catalog column `nc_name` (the name inside the
  files; `variable_id` elsewhere, the `nc_names` table in `era5.yaml` for
  ERA5) is now `variable_column_name`; `normalize_cds` also renames the
  old-CDS GRIB codes (`p71.162` -> `viwve`). Every catalog needs one
  rebuild and promote to get the column; `read_catalog` fills it from
  `variable_id` for catalogs built before. Multi-variable files still fail
  `data_vars` (next item); `--accept-failed data_vars` stays for them.
- [ ] **`nc_name` (was `variable_id`) as a list column for multi-variable products** (found
  2026-11-24; GLORYS, GREP, HYCOM, SODA). The generic builder joins a file's
  variables with `,` (`so,thetao,zos`). intake-esm takes that as one variable
  name, so `search(variable_id="thetao")` finds nothing, a search on the
  joined string or a pattern loads no variables, and a dataset of several
  files loads its variables as coordinates (confirmed on HPC with
  `whoi_glorys12v1_monthly`). Interim (2026-11-24): `check_catalog.py` fails
  `data_vars` for these datasets, promoted with `promote_catalog.py
  --accept-failed data_vars`; the Catalog page ("Several variables per
  file"), the browse Python snippet and the dataset page give the
  `reset_coords` workaround. Fix: write `variable_id` as a list and open with
  `columns_with_iterables=["variable_id"]`. Since 2026-12-10 the variable
  column is `nc_name`; the list is needed there (and in `variable_id` for
  search). Tested on a synthetic catalog:
  plain search and loading work with intake-esm 2025.7.9 or 2025.12.12 and
  `polars<1.33` and `pandas<3`, not with polars 2 (`json_decode` needs a
  dtype) or pandas 3 (`.str` accessor on list values). Wait for the release
  in the Parquet item above (list columns are part of it), then switch, drop
  the workarounds and the `--accept-failed`, and check whether the JSON can
  carry `columns_with_iterables` so users need not pass it.

  Tested 2026-11-24 on a synthetic catalog (one dataset of two files, each
  holding `so`, `thetao`, `zos`):

  - intake-esm `main` (GitHub `bf6f91e`, 2026-11-11; `polars>=1.34`, no upper
    cap) with polars 2.1 and pandas 3.1: a Parquet catalog with a list column
    works with no extra argument (detected from the Parquet type); a CSV of
    lists works with `columns_with_iterables`. Search by product loads every
    variable as a data variable; `variable_id="thetao"` loads only `thetao`.
    Today's comma format stays broken on `main` too: the fix needs both the
    new intake-esm and our list column.
  - Older releases reading a list-column catalog:

    | intake-esm | Parquet | CSV list + `columns_with_iterables` |
    |---|---|---|
    | 2025.7.9, polars 2, pandas 3 | fails to open | fails to open (`json_decode` needs a dtype) |
    | 2025.12.12, polars 1.32, pandas 2 | works | works |
    | 2025.12.12, polars 1.32, pandas 3 | opens; variable search errors | same |
    | 2024.2.6, pandas 2 | fails to open (no Parquet support) | works |

    A CSV of lists opened without `columns_with_iterables` behaves like
    today's comma format on every version (no variables, no error).
    2025.7.9 with polars 2 is the newest release pip or uv installs next to a
    current polars, so it is probably the most common setup, and it opens
    neither format.

  Plan:
  1. Don't tell users to install from GitHub. Wait for the release and make
     it the documented minimum version.
  2. Then publish Parquet (list column, no extra argument on the new
     release) as the main catalog, and a CSV of lists with the documented
     `columns_with_iterables` for pandas 2 environments.
  3. Have `check_catalog.py` (and the Catalog page) name the minimum
     intake-esm version, with a clear message on older ones, since 2025.7.9
     with polars 2 fails with an obscure `json_decode` error.
  4. Optional, before the release: pin the build and check environment to
     the GitHub commit and pilot the list column on a real GLORYS catalog on
     HPC, without changing what users get.
- [ ] Vocabulary `nc_check`: optionally treat equivalent unit spellings
  (`psu` = `0.001`, `K` = `degK`) as a match, so only real unit differences
  are reported.
- [ ] **Vocabulary phase 2: concepts across products.** A curated
  `manifests/vocab/concepts.yaml` (label, synonyms, match rules on
  `standard_name` plus level, e.g. "sea surface temperature" =
  `sea_surface_temperature`, or `sea_water_potential_temperature` at the top
  level), a `whoi_cmip_concepts.csv` next to the vocabulary, and a concept
  picker on the site, so one search leads to the matching variable in each
  product.

- [x] **Browse page redesign** (2026-11-23): search box, collection chooser,
  filter chips, checkbox facets with counts ordered by use (variables and CF
  standard names from the store vocabulary; multi-variable datasets listed
  per variable), picks kept across searches, sticky Get data bar. Plain JS
  (`site/js/`), not OJS; same URLs, Python snippet and `urls.txt` as before
  (compared on synthetic data). **Check after the next HPC render** with the
  13 catalogs and `--vocab`: facet sizes, page load time, and that the
  Variables page's "Datasets" links open the right datasets.
- [x] **Browse page UI pass 2** (2026-12-10): full-width layout; filters and
  table as two bordered panes the height of the viewport, ending above the
  Get data bar (visible scrollbars, fades, "Rows a–b of n" line,
  keyboard-scrollable table); applied filters right above the results; Get
  data shows no code or paths until a search, filter or pick. Check on a
  real Mac trackpad and with the full catalog after the next HPC render.
- [ ] **Access page user comments** (2026-12-10, done on the site): SMB
  explained as "network drive", HTTPS meant for up to `https_large_gb`
  (10 GB) with warnings in the browser and on dataset pages, Windows
  download with `curl.exe`, ERA5 points to the WHOI copy first and to the
  Copernicus CDS (deprecated AWS ERA5 link removed). **Still to check on a
  Windows PC:** the share path `\\vast.whoi.edu\proj\cmip6` and the
  PowerShell download loop in `site/download-guide.qmd`, including resuming.
- [ ] **Products page** (2026-12-11, done on the site): `holdings.qmd` is now
  "Products", a plain-JS product guide (`site/js/holdings.js`): one card per
  product or `family`, search, filters (type, realm, coverage, time step, in
  the catalog, provider), compare up to 4, `#<product>` links, Browse links.
  Totals and CMIP6 sizes per model moved to the static `store.qmd` (tables
  printed by a cell from `whoi_cmip.store_stats`, `freeze: false`). Per-product stats come from
  `summarize_catalog.py --products`. Card summaries say what each product is,
  summarized from its provider's or authors' page, with a link to it
  (`summary`, `summary_source`);
  resolution and coverage were checked against the same pages 2026-12-11.
  No source found for `eccov5` (V5 alpha is not on ecco-group.org) or
  `cfsr932` (RDA page down): their cards show the manifest description.
  Labels (`title`, `kind`, `realm`, `provider`) confirmed 2026-12-11.
  `hycom_gofs30` extent (global, 80S-80N), `20crv3` grid and years (1 deg,
  1806-2015) and `cfsr932` grids (NW Atlantic 0.5 deg subsets, global 1 deg
  in `global/`) and `eccov5` grids (0.25 deg lat-lon and LLC270, 50 levels)
  read from sample files on the store 2026-12-11 (20CRv3 opens
  over the SMB mount only with `HDF5_USE_FILE_LOCKING=FALSE`). **Still to
  do:** check the page with the full catalog after the next HPC render.

## Data updates (needs a plan)

Found 2026-11-18: the plans cover a one-time fill and catalog rebuilds, not
getting new data into the store. Only the pieces below exist; the rest needs
planning in `docs/deploy-plan.md` and `docs/audit-runbook.md` first.

- [ ] **Decide the update policy per product**: which products get updates,
  how often (regular or on demand), who runs them. ERA5 decided 2026-11-18:
  monthly, final ERA5 only (`docs/audit-runbook.md`, "Updating ERA5").
- [ ] **Decide how often catalogs are checked and rebuilt** (regular or on
  demand, per product). Nothing in the docs assumes a nightly rebuild.
- [x] **ERA5 fetch path** (code done 2026-11-19, tested offline only): `cds`
  source in `era5.yaml`, `plan_product.py --window/--check-expver`,
  `download_product.py` with `cdsapi` (key in `~/.cdsapirc` only),
  `plan_moves.py install --auto-approve` / `replace`,
  `slurm/update_product.sbatch`. New files are new-CDS format
  (`valid_time`), like 2023 on; the catalog recipe already handles both.
- [ ] **ERA5 rollout** (`docs/audit-runbook.md`, "Updating ERA5"): L0 CDS
  account, licences, `~/.cdsapirc`, reachability from login/compute nodes;
  L1 one day + one monthly file; L2 ERA5T audit over 2022 on and reviewed
  replacement (44 monthly-means files for 2025, 1hr December 2025);
  L3 backfill (1hr from 2022-11/2023-01; 6hr pressure levels dropped
  2026-12-04, so the ~44k requests / ~2 TB estimate is high); L4 `scrontab` on the 8th, then
  `auto_install: additions` after two clean manual months.
- [ ] **ERA5T rolling archive** (`docs/era5t-plan.md`; decided 2026-12-11):
  T1 code done and merged to `main` 2026-12-11. T2 pilot downloaded and
  checked and installed (`audit-findings.md`, "ERA5T pilot"). T3 fill
  installed 2026-12-17 (2,200 files, 52 GB); `whoi_era5t` built and checked.
  `era5t` enabled and `whoi_era5t` promoted to live (Brett, 2026-12-17).
  Weekly and fully automated (Brett, 2026-12-17): one Monday run, installs
  and expiry unattended unless a check fails (failure mails the account).
  Scheduled with cron on hydra-l1 (`scrontab` disabled on hydra; crond only
  on l1): `uv run scripts/setup_schedule.py --only era5t-weekly --install`
  there (Brett). Next: T4 watch the first runs; T6 site (includes checking the ERA5T sections of
  `site/notebooks/era5.ipynb`).
- [ ] **`/proj/cmip6/data/era5t` permissions**: the root is
  `sg-cmip6-mgr` 755 without setgid, so subdirectories made by the installs
  are `blongworth:domain_users` 755 (ERA5's are `sg-cmip6-mgr`, `rwxrwsr-x`).
  Brett: `chgrp -R sg-cmip6-mgr` and `chmod g+ws` on the directories before
  the service account takes over.
- [ ] **ERA5 worktree (`era5-updates`)**: `git merge main` before the next
  ERA5 monthly plan, for the `total_evaporation` request-name fix.
- [ ] **Service account** for the ERA5 and ERA5T jobs (Brett's account for
  now; move with `scripts/setup_schedule.py --install` / `--remove`).
- [ ] **ERA5 1hr `geopotential`**: a constant field (orography), ~23 GB/yr
  if updated daily. Keep it in the updated group, or drop it from updates.
- [ ] **ERA5 caveats on the site**: after the backfill, update `years` and
  `caveats` for `era5` in `manifests/catalogs.yaml` ("final ERA5 through
  <date>, updated monthly").
- [ ] **ERA5 from NCAR GDEX** (option, 2026-12-02): ds633.x over Globus
  (`source.kind: globus`, built). Pilot one file (runbook 6, ladder G-E1) and
  compare it with the CDS file; GDEX names, layout and variables differ, so
  the recommendation is a separate tree (`reanalysis/era5_gdex/`) with its own
  catalog entry, not mixed into `era5`. Decide before the ERA5 backfill (L3)
  whether bulk history comes from GDEX instead of ~44k CDS requests.
- [ ] **MERRA-2** (2026-12-11; `manifests/products/merra2.yaml`, runbook
  "Adding a reanalysis product"): monthly means, same variables as 20CRv3
  (T2M, QV2M, SLP, EFLUX, HFLUX, PRECTOT, PRECTOTCORR, U, V, OMEGA; no 2 m
  RH in MERRA-2). Downloaded and installed 2026-12-11. Steps:
  1. Brett: Earthdata Login account, authorize "NASA GESDISC DATA ARCHIVE",
     token in `~/.config/earthdata/token` on HPC (runbook). Tokens last about
     60 days: renewing is a recurring chore for whoever runs updates.
     Optional: ask WHOI IT whether a service account is allowed for
     unattended jobs (draft on request).
  2. ~~L1/L2~~ done 2026-12-11 (SLP 1980-1981, all variables 2021, in
     staging): units, flux sign (upward positive), sizes confirmed; see the
     manifest comments.
  3. ~~Full plan, Slurm download, approved install~~ done 2026-12-11: 5,620
     files (10 variables x 1980-01..2026-10), 47 GB, in
     `/proj/cmip6/data/reanalysis/merra2`; `manifests/moves/2026-12-11-merra2.yaml`,
     log `runs/2026-12-11_merra2/moves.jsonl`; re-plan verdict complete.
  4. ~~Uncomment `merra2` in `manifests/catalogs.yaml`, build, `check_catalog.py`,
     promote~~ done 2026-12-11 (10 datasets, all checks passed; vocabulary
     rebuilt, 10 rows added). MERRA-2 files carry no standard_name, so the
     vocabulary rows have long_name and units only. Site edits done the
     same day (index, catalog intro, `product` row and changelog, about
     layout, cite section, Products card and caveats, `CLAUDE.md`); site
     published 2026-12-11 (release 20261211T181946Z, commit b0b5b54).
  5. Later: a notebook like `site/notebooks/20crv3.ipynb`; how often to
     re-plan for new months (same open question as the other products).
- [ ] **20CRv3 and other HTTPS products**: updating works by hand (raise
  `years`, `plan_product.py`, download, approve, apply), but files changed
  upstream are only reported (`present_differs`), never re-fetched.
- [ ] **CMIP6**: `check_esgf.py` and the repair path cover new versions and
  retractions of datasets already held. Built 2026-12-02:
  `plan_repairs.py --fetch-new-versions` (latest version of superseded
  datasets, added alongside) and `scripts/plan_additions.py` (new datasets
  from `core.yaml`). Still needed: requirements in `manifests/core.yaml`,
  and a decision on what happens to superseded versions once the new one is
  installed.
- [ ] **Generic products** (GLORYS, SODA): new files stay invalid until
  `check_nc.py` is re-run on them; make that a required update step.
  Proposal for scheduled rebuilds: a persistent ncinfo per tree
  (`/proj/cmip6/catalog/ncinfo/<tree>/`) and an incremental `check_nc.py`
  mode that reads only new paths or ones whose size or mtime changed.
- [ ] **Runbook section "Updating a product"** (`docs/audit-runbook.md`), once
  the above is decided: plan, download, approve, move, `check_nc` (generic),
  rebuild, check and promote, site news post.
- [ ] Then add the update loop to `docs/pipeline-flowchart.html` (not before).
- [ ] Quarantine growth: monthly-means year-file rewrites move ~3 GB a month
  to `/proj/cmip6/tmp/quarantine`; nothing clears it. Decide a retention.

## CMIP6 repairs (plan 2026-11-30; runbook 3b-7)

Numeric `1/` dirs are matched to ESGF by name and size and repaired in place
(tooling done 2026-11-30: `esgf.compare` version map and `local_dir`,
`plan_repairs` in-place paths and `version_unknown` reports,
`scripts/cmip6_issues.py`).

- [ ] Check whether `/proj/cmip6/tmp/cmip6/nc-file-list.txt` records sizes
  or versions (second source for the version map; were the empties ever
  non-empty?).
- [ ] Julian-calendar datasets (3,728 files): confirm their gaps are real.
- [x] ESGF `--index-url`: ORNL bridge
  `https://esgf-node.ornl.gov/esgf-1-5-bridge`, used from hydra login nodes
  and compute nodes (2026-11-30, runbook 4).
- [x] Problem register run (2026-11-30, job 439584; `audit-findings.md`
  "Problem register"). 124 of 129 empty-file datasets are all empty.
- [x] All-empty dirs are refilled from the latest ESGF version in place
  (`all_empty` map status; 2026-11-30).
- [ ] Deep-read and checksum the 169 `suspect` files (148 KACE-1-0-G).
- [x] `check_esgf.py` pilot `CESM2-WACCM` (2026-11-30): plan correct, but
  the 3 `Ofx` files 404 at UCAR with no replica (`audit-findings.md`, "ESGF
  pilot"). Empties left in place.
- [x] The 3 CESM2-WACCM `Ofx` empties (no reachable copy): quarantined
  without a replacement (decision 2026-12-06, applied 2026-12-07;
  `manifests/moves/2026-12-06-cesm2-waccm-ofx.yaml`); empty dirs removed.
- [x] `CAS-ESM2-0` repaired in place (2026-11-30): 33 empties re-downloaded,
  quarantined and replaced; `check_nc` 33/33 ok (`audit-findings.md`).
- [x] `whoi_cmip6` rebuilt and promoted after the CESM2-WACCM `Ofx`
  quarantine (2026-12-07; invalid 2,304 -> 2,301, datasets unchanged).
- [x] `whoi_cmip6` rebuilt, checked and promoted with the repaired
  CAS-ESM2-0 and SAM0-UNICON files, site rebuilt (2026-12-02). Post-repair
  ncinfo passed after the L4 ncinfo (last dir wins); no rescan needed.
- [x] `SAM0-UNICON` repaired (2026-11-30): 44 empties replaced, 71 missing
  files added (piControl `tasmax`, 1pctCO2 `sos`) via ORNL/ANL replicas;
  `check_nc` 14,623/14,623 ok (`audit-findings.md`).
- [x] `check_esgf.py --issues` on `EC-Earth3-CC` (2026-12-02).
- [ ] Next `check_esgf.py --issues`: the gap source_ids (`--issue-class
  missing`) and overlap source_ids (`--issue-class duplicated`) done
  2026-12-08; still to do: the whole store (version map for every `1/` dir).
- [x] Commit the repair manifests from hydra (2026-12-03): CAS-ESM2-0,
  SAM0-UNICON, the CESM2-WACCM pilot and the EC-Earth3-CC batches
  (`manifests/repairs/2026-1*-*.yaml`, `manifests/moves/2026-1*-*.yaml`).
- [x] Replica URL fallback in `download_esgf` (built 2026-11-30, after the
  SAM0-UNICON batch failed on an unreachable SNU data node): `urls` in
  `esgf_files`, `mirrors` in redownload actions, tried in order, a host that
  can't connect is skipped for the rest of the run, `url` in the log.
- [ ] Checksums on a candidate set: bulk-event files, overlap and gap
  datasets, a 0.1% random sample.
- [x] `plan_repairs.py` → review → download to staging for the empty-file
  batches (CAS-ESM2-0 and SAM0-UNICON over HTTPS, EC-Earth3-CC over Globus;
  2026-11-30 to 2026-12-03).
- [x] Globus downloads into staging (built 2026-12-02; runbook 6, "Globus
  transfers"): `scripts/download_globus.py` (plan, login, submit, status,
  finalize), `src/whoi_cmip/globus.py`, `manifests/globus.yaml`,
  `slurm/finalize_globus.sbatch`; `globus:` URLs kept in
  `esgf_files.globus_urls` and `RepairAction.globus`.
- [ ] **Globus setup** (`manifests/globus.yaml`, runbook 6). Done
  2026-12-02: native app `client_id` (`whoi-cmip`); VAST destination
  (mapped collection, `/cmip6/tmp/staging`, writes owned by the signed-in
  account); the ORNL bridge returns `globus:` URLs in File records (ANL
  `eagle.alcf.anl.gov` and ORNL collections, ids in `globus.yaml`). Left:
  GDEX collection id and ds633.x terms.
- [x] Globus rollout ladder G0-G3 (runbook 6) and the EC-Earth3-CC repair
  over Globus: G0-G2b passed 2026-12-02, G3 (14,212 files) done 2026-12-03;
  all 14,378 placeholders replaced, `whoi_cmip6` promoted
  (`audit-findings.md`, "ESGF repair over Globus: EC-Earth3-CC"). For later
  batches, decide Globus or HTTPS from `plan` (files and GB per source
  collection).
- [ ] Clean up staging: the G1 trial copy in `/proj/cmip6/tmp/staging/g0`
  and the empty `CMIP/NCAR/CESM2-WACCM/` dirs left by the pilot.
- [ ] `plan_moves.py --verify`: print progress (hashing a large batch is
  silent for tens of minutes).
- [ ] Later: an unattended Globus identity (client credentials) for
  scheduled updates, with IT and HPC sign-off; the secret goes in a file
  only root can read on HPC, never the repo.
- [x] Empties replaced in place, with SAM0-UNICON's missing files (incl.
  the `tasmax` 9): CAS-ESM2-0, SAM0-UNICON (2026-11-30), EC-Earth3-CC
  (2026-12-03); 14,455 of 14,462 fixed, `whoi_cmip6` promoted. Left:
  KACE-1-0-G 4 (after its label decision). CESM2-WACCM 3 (no copy)
  quarantined 2026-12-07.
- [x] Apply the gap batch (written approval per manifest, `--limit 2`
  first): missing files into `single` dirs. `check_nc` on touched dirs,
  rebuild, check and promote `whoi_cmip6`. 2026-12-08: `check_esgf.py
  --issues --issue-class missing` (Slurm 458190, `runs/2026-12-08_esgf_gaps/`,
  new `slurm/check_esgf.sbatch`): of 108 gap dirs, 13 fillable, 83 missing
  upstream too (incl. GISS lig127k 3000-3099, TaiESM1, CNRM-CM6-1-HR,
  NorESM2-LM), 5 `mixed` (CIESM, IPSL), 6 `none` (CESM2 ssp585 day
  tasmax/tasmin, GISS-E2-1-G-CC), 1 not on ESGF (IITM-ESM); per dir in
  `gap_outcomes.parquet`. Manifest `manifests/repairs/2026-12-08-gaps.yaml`
  (hand-edited: EC-Earth3-CC and KACE removed): 104 redownloads (49 GB;
  FGOALS-g3 59 incl. 3 truncated, E3SM-1-0 45), 3 quarantines. Download
  to staging done (Slurm 458194, all checksums ok). Moves
  `manifests/moves/2026-12-08-gaps.yaml` (107: 3 quarantine, 104 install;
  `--verify` passed, dry run clean) applied 2026-12-08; ncinfo of the 104
  installed files all ok. `whoi_cmip6` rebuilt in `catalog/next` (Slurm
  458352): 730,079 files (+178), 31,148 datasets (+25), invalid 2,301 ->
  2,224; promoted 2026-12-08. The build's NCINFO now lists every post-repair
  dir (L4, CAS, SAM0, EC-Earth3-CC, gaps): the 2026-12-03 and 2026-12-07
  builds had left out CAS and SAM0, so their 77 repaired files showed as
  `excluded` in live.
- [ ] Overlaps: `check_esgf.py --issues --issue-class duplicated` 2026-12-08
  (Slurm 458563, `runs/2026-12-08_esgf_overlaps/`, `overlap_outcomes.parquet`):
  379 dirs: 191 single version + files in no ESGF version, 95 `mixed`, 39
  overlap as published, 36 NorESM2-MM not on ESGF, 17 not mapped (E3SM-1-1-ECA
  16), 1 `none`. Of the 191 extra files (`extra_files.parquet`): 115 fully
  covered by the ESGF version's files; quarantine moves for 113 (KACE 2 left
  out) `manifests/moves/2026-12-08-overlaps.yaml` (10 GB); approved and
  applied 2026-12-10 (113/113, `moves.jsonl`); rebuild in `catalog/next`
  (Slurm 459613): 729,966 files (-113), 31,148 datasets, 2,224 invalid, all
  checks pass; promoted 2026-12-10, site release 20261210T150002Z. 68
  extend beyond the ESGF version (FGOALS-f3-L 46, FGOALS-g3 21, E3SM-1-0 1) and 8 E3SM-1-0 sit in ESGF holes: keep. Then:
  the 95 `mixed`, the 17 unmapped.
- [ ] List the 83 upstream gaps on the site (dataset page or a known-issues
  table), and look at the 5 `mixed` and 6 `none` gap dirs.
- [ ] **Move native CESM out of `cmip6/`** (decision 2026-11-30; runbook
  7c): confirm the destination name (proposed `/proj/cmip6/data/cesm`),
  check the prefixes against the scan, plan with `plan_moves.py relocate`,
  approve, apply; `rmdir` the old dirs, rescan, rebuild `whoi_cmip6`;
  decide whether to list it on Other holdings.
- [ ] Then decide: `mixed` dirs' files not in the latest version
  (quarantine), upstream gaps (list on site), KACE/SAM0 labels, SAM0
  underscore names, stray `logs/`/`runs/` dirs, version dir
  renames.

## Cleanup proposals (need approval)

Re-fetch from the source (repair plan):
- [ ] 36 damaged files: GREP daily 12 truncated, HYCOM 15 + 4 empty and 4
  truncated, ECCOv5 `THETA_1992.nc` (list in "X4 check_nc: 36 damaged files").
  HYCOM done 2026-12-07: 22 re-fetched; `analysis/` 2013-08-02 (no source)
  quarantined without a replacement
  (`manifests/moves/2026-12-07-hycom-cleanup.yaml`, applied 2026-12-07).
  Left: GREP (no like-for-like source) and ECCOv5 `THETA_1992.nc`. ECCO
  2026-12-07: the nested complete copy reads ok (deep read, 12 months of
  1992; sha256 in `runs/2026-12-07_glorys_ecco/`). Moves
  `manifests/moves/2026-12-07-ecco-theta1992.yaml` (quarantine the truncated
  file, move the copy into its place) applied 2026-12-07, nested dirs
  removed, `catalogs.yaml` exclude rule dropped. `whoi_eccov5` rebuilt:
  10,797 files (THETA nctiles 25 -> 26 years), invalid 2 -> 0.
- [ ] HYCOM `analysis/`: 44 files whose time is the previous day's. Check
  whether they are NCSS nearest-time substitutes (time not on the upstream
  axis) and relabel or list them.
- [ ] BRAN2020: 3 files with wrong times (`south_salt_1999_330`,
  `north_temp_2000_085`, `north_temp_2003_229`).
- [ ] ERA5: pressure-level monthly means 2022 stop in September
  (`geopotential`, `specific_humidity`, `temperature`). (6hr
  `volumetric_soil_water_layer_4` `1998-11`: moot if the 6hr data is deleted.)
- [x] ERA5: the 2022 monthly-means files of the 11 wave variables hold ERA5T
  (old-CDS, `expver` dim 1/5; L2 audit 2026-12-04). Left out of the L2 repair
  (maintainer, 2026-12-04). Re-fetched and replaced 2026-12-07
  (`updates/era5/2026-12-07_L2-wave2022/`).
- [ ] GREP daily gaps (longest 1999-06-26 to 2001-06-30), or list as incomplete.
  2026-12-07: CMEMS no longer serves GREP v2 (only `202311`: 3 members, FOAM
  dropped), so the 12 truncated files and the gaps have no like-for-like
  source (`audit-findings.md`, GREP). Decide: freeze v2 (quarantine the 12
  truncated files), and/or add `202311` as a separate product (~17 TB daily).

Set aside after a checksum pass (quarantine, never delete):
- [x] GLORYS12V1 monthly: 36 `_(1).nc` copies (about 46 GB). sha256
  2026-12-07 (`runs/2026-12-07_glorys_ecco/`): all 36 pairs identical.
  Quarantine moves `manifests/moves/2026-12-07-glorys-dups.yaml` (from
  `manifests/repairs/2026-12-07-glorys-dups.yaml`) applied 2026-12-07.
  `whoi_glorys12v1_monthly` rebuilt: 373 files, invalid 36 -> 0.
- [x] HYCOM: 363 files of `GOFS30/1993` copied to `GOFS31/global/1994` (1.05 TB).
  sha256 2026-12-07 (`runs/2026-12-07_hycom_cleanup/`): all 363 pairs identical.
  Quarantined 2026-12-07 (`manifests/moves/2026-12-07-hycom-dups.yaml`, from
  `manifests/repairs/2026-12-07-hycom-dups.yaml`). The other 325 files in
  `GOFS31/global/1994` stay. Space is freed only when the quarantine is
  emptied (same filesystem).
- [x] Rebuilt, checked and promoted `whoi_hycom_gofs30` and `whoi_hycom_gofs31`
  after the cleanup and duplicate quarantines (2026-12-07,
  `runs/2026-12-07_hycom_cleanup/catalog_*`): files unchanged (9,381; 20,945),
  invalid 1 -> 0 and 363 -> 0, datasets unchanged (3; 4).
- [ ] ERA5: `monthly-means/evaporation/x.nc`,
  `1hr/evaporation/1993-05-03_evaporation_corrupted.nc`, and the 21 yearly 1hr
  files for 2023-2025 (redundant with the daily files; catalog-invalid).
- [ ] `era5/quarantine_2022_20260807T140218` (28 files): delete once the owner
  confirms.
- [ ] Litter: `.DS_Store`, `._*`, `*.nc.lck`, `index.html` and `wget-log` under HYCOM.
  HYCOM part (12 `wget-log*`, `GOFS30/1995/index.html`, and a saved FTP
  listing named U+F021 in `HYCOMvGOFS30/`) quarantined 2026-12-07 (cleanup
  moves); `HYCOMvGOFS30/1999/1992/` removed. The rest of the store is left.

Delete (need approval):
- [ ] ERA5 1 deg and 6-hourly sets: `single-levels/3hr`, `single-levels/6hr`,
  `pressure-levels/3hr`, `pressure-levels/6hr` (incl. `Z`); 97,834 files,
  ~15.1 TB. Decided 2026-12-04; `docs/audit-findings.md`, ERA5, "Proposed
  deletions".

Decide what to do with:
- [x] `ORAS5` yearly `.tar.gz` archives: extracted to NetCDF4, installed and
  verified (2026-12-08/09), catalogued (`oras5` enabled); archives deleted
  2026-12-10 (2.5 TB). Record: `manifests/repairs/2026-12-10-oras5.md`.
- [ ] `cfsr932` (which files are the product; `.gz` and wget scripts).
- [ ] `emu` (leave under `ocean_reanalysis`, or move out of the data tree).

## Messages for Brett to send (drafts, not sent)

- [ ] The owner questions in `docs/audit-findings.md`, "Owners" (1-9), now
  including the ECCOv5 `THETA_1992.nc` question. Claude drafts; Brett sends.
- [x] PI question on ERA5T: no longer a gate; Brett decided to go ahead
  (2026-12-11). The PI message mentions `era5t` as coming
  (`docs/era5t-plan.md`).
