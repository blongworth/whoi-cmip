# To do

Open items only; done items are removed (last pruned 2026-12-28; git
history has them). Details and numbers: `docs/audit-findings.md`. Nothing here moves, renames, or deletes
anything on `/proj/cmip6`; cleanup items are proposals that go through plan,
approval, apply (`docs/audit-runbook.md`). Remove an item when it is done.

## Catalogs and site

- [ ] **Page check of the live site** (built with every enabled
      catalog; current release in `/proj/cmip6/site/LATEST`): the Products page lists every product
      (listed-only ones as "path only") with their citations, Store contents
      totals look right, and a HYCOM or ECCO dataset page shows the Notes block
      with the open options.
- [ ] **Shut down cmip6.whoi.edu (task 6.3).** Decided 2026-12-28: IT leaves
      cmip6.whoi.edu as a CNAME to cmip.whoi.edu, with no redirect rules (C-14).
      Old page links land on the home page; old `/data/` and `/search/` links 404. Steps: set the date in
      `site/blog/posts/2027-01-old-site-shutdown/index.qmd` (title, text,
      folder name), remove `draft: true`, build and publish; on the day, remove
      `old_site_url` (`site/_variables.yml`) and the "Old site" navbar entry
      (`site/_quarto.yml`), and update the "stays up" wording in `about.qmd`,
      `blog/posts/2026-12-live` and the post itself. Then check that
      `curl -I http://cmip6.whoi.edu/` returns a 301 to `https://cmip.whoi.edu/`.
      Keep the per-dataset `.json` files that fed Solr until the old server is
      gone (`docs/audit-findings.md`).
- [ ] **Check the Linux SMB mount example** in `site/access.qmd` on a Linux
      machine (written from the old site's instructions, not yet tried).

- [ ] **Re-run the site summary and render** with every enabled catalog
      (`sbatch slurm/build_site.sbatch` now uses all enabled catalogs by default;
      summary checked locally 2026-11-17: five catalogs, 31,162 datasets), on HPC
      where the notebooks can execute. Check that
      the Products page lists every product (listed-only ones as "path only") with
      their citations, that Store contents totals look right, and that a HYCOM or
      ECCO dataset page shows the Notes block with the open options (last
      release `20261207T221423Z`; page check still to do).
- [ ] **Store inventory in `live`** (`docs/audit-runbook.md` 8c): seed
      `catalog/live/whoi_holdings.json` from
      `runs/2026-11-17_holdings/whoi_holdings.json` so site builds keep the
      counts, then run `scripts/submit_holdings_build.sh` (the November counts
      predate the ORAS5 extraction and the ERA5 variable changes), review
      `holdings_changes.md`, promote and rebuild the site.
- [ ] **Licences and citations** (`manifests/catalogs.yaml`, marked FILL IN or
      CONFIRM): licence for `soda3122`, `bran2020`, `hycom_gofs30/31`, `eccov5`,
      `prism`, `oras5`, `cfsr932`; confirm the draft citations and the ERA5 DOIs
      and licence text.
- [ ] **Plotly figures in dark mode**: notebook plots keep plotly's light
      template and show as light panels on the dark theme. Fix when the
      notebooks are next executed (e.g. a template that follows the page).
- [ ] **Intermittent test** in `tests/test_promote_catalog.py`:
      `test_execute_copies_json_last_and_leaves_no_temp` sometimes fails on the
      second `promote` (seen 2026-12-28, also on a clean `HEAD`). Likely
      `filecmp.cmp` reusing a cached result; confirm, then fix.
- [ ] **Store README** (`/proj/cmip6/README.md`): add `data/cesm/` to its
      layout (maintainer).
- [ ] Optional: `check_nc.py --deep` (reads the last time step of every file)
      on the catalogued products.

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

    | intake-esm                        | Parquet                            | CSV list + `columns_with_iterables`         |
    | --------------------------------- | ---------------------------------- | ------------------------------------------- |
    | 2025.7.9, polars 2, pandas 3      | fails to open                      | fails to open (`json_decode` needs a dtype) |
    | 2025.12.12, polars 1.32, pandas 2 | works                              | works                                       |
    | 2025.12.12, polars 1.32, pandas 3 | opens; variable search errors      | same                                        |
    | 2024.2.6, pandas 2                | fails to open (no Parquet support) | works                                       |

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
getting new data into the store. What runs today is in `README.md` ("What
runs, and when"); the rest needs planning in `docs/deploy-plan.md` and
`docs/audit-runbook.md` first.

- [ ] **Decide the update policy per product**: which products get updates,
      how often (regular or on demand), who runs them. ERA5 decided 2026-11-18:
      monthly, final ERA5 only (`docs/audit-runbook.md`, "Updating ERA5").
- [ ] **Decide how often catalogs are checked and rebuilt** (regular or on
      demand, per product). Nothing in the docs assumes a nightly rebuild.
- [ ] **ERA5 monthly updates** (`docs/era5-plan.md`, phase 3; setup, repair,
      backfill and variable changes done by 2026-12-23, final ERA5 through
      2026-09-30). Next: the October 2026 run by hand on 2027-01-08
      (`sbatch --export=ALL,PRODUCT=era5 slurm/update_product.sbatch`). Preview
      2026-12-28: 1,178 new 1hr files and 47 monthly-means year files to
      replace. Review and apply additions and replacements, rebuild and promote.
      Then check the first ERA5T expiry (below). After two clean manual months:
      `auto_install: additions` and cron on the 10th (00:00 UTC).
- [ ] **ERA5T rolling archive** (`docs/runbook-era5t.md`; built T1-T3
      2026-12-11 to 17, `docs/archive/era5t-plan.md`): weekly and unattended
      since 2026-12-17. Left:
  - Watch the first runs: read `report.md` of each Monday run for a month,
    covering one month turnover (December monthly means about January 6)
    and the first expiry (October files, once ERA5's October run is on the
    store; ERA5's monthly run is still by hand). Check `expire.md`: only
    files ERA5 holds as final, nothing inside the window, nothing outside
    `data/era5t`. Then read failure mails only.
  - Site: check that the `era5t` dataset pages show the "preliminary,
    rolling window" caveats, and check the ERA5T sections of
    `site/notebooks/era5.ipynb`.
- [ ] **`/proj/cmip6/data/era5t` permissions**: the root is
      `sg-cmip6-mgr` 755 without setgid, so subdirectories made by the installs
      are `blongworth:domain_users` 755 (ERA5's are `sg-cmip6-mgr`, `rwxrwsr-x`).
      maintainer: `chgrp -R sg-cmip6-mgr` and `chmod g+ws` on the directories before
      the service account takes over (`scripts/audit/fix_modes.py`;
      `docs/service-account.md`, section 2). `data/cesm` and `data/reanalysis` also have
      group `domain_users` (seen 2026-12-28).
- [ ] **Service account**: code ready 2026-12-28; requests, permissions, setup,
      trial and cutover are in `docs/service-account.md`. Not before the ERA5
      October run (2027-01-08).
- [ ] **Project-owned CDS and Earthdata accounts** for the service account
      (dataset licenses accepted there; Earthdata tokens last about 60 days). It
      starts with the maintainer's own keys.
- [ ] **Retention** for `/proj/cmip6/logs` and `/proj/cmip6/updates`: nothing
      clears them.
- [ ] **Alert when cron stops submitting**: nothing reports a missed Monday run.
- [ ] **ERA5T files of dropped variables**: the four files were quarantined
      2026-12-28 (`/proj/cmip6/tmp/quarantine/20261228T135652Z`). Left
      (maintainer): `rmdir` the two empty dirs under
      `era5t/single-levels/monthly-means`, delete the quarantine after the hold.
      The next weekly run (2027-01-04) should show 0 invalid.
- [ ] **ERA5 from NCAR GDEX** (option, 2026-12-02): ds633.x over Globus
      (`source.kind: globus`, built). Pilot one file (runbook 6, ladder G-E1) and
      compare it with the CDS file; GDEX names, layout and variables differ, so
      the recommendation is a separate tree (`reanalysis/era5_gdex/`) with its own
      catalog entry, not mixed into `era5`. The ERA5 backfill came from the CDS
      (done 2026-12-21), so this is only for new needs: keep or drop.
- [ ] **ERA5 1hr waves before 2015**: the 11 wave variables start in 2015
      (monthly means in 1979). Decide whether to backfill 1979-2014.
- [ ] **MERRA-2** (2026-12-11; `manifests/products/merra2.yaml`, runbook
      "Adding a reanalysis product"): monthly means, same variables as 20CRv3
      (T2M, QV2M, SLP, EFLUX, HFLUX, PRECTOT, PRECTOTCORR, U, V, OMEGA; no 2 m
      RH in MERRA-2). Downloaded and installed 2026-12-11. Steps:
  1. maintainer: Earthdata Login account, authorize "NASA GESDISC DATA ARCHIVE",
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
      datasets, added alongside) and `scripts/audit/plan_additions.py` (new datasets
      from `core.yaml`). Still needed: requirements in `manifests/core.yaml`,
      and a decision on what happens to superseded versions once the new one is
      installed.
- [ ] **Generic products** (GLORYS, SODA): new files stay invalid until
      `check_nc.py` is re-run on them; make that a required update step.
      `build_catalog.sbatch` now reads `/proj/cmip6/catalog/ncinfo/<tree>/<date>/`
      by default. Still proposed: an incremental `check_nc.py`
      mode that reads only new paths or ones whose size or mtime changed.
- [ ] **Runbook section "Updating a product"** (`docs/audit-runbook.md`), once
      the above is decided: plan, download, approve, move, `check_nc` (generic),
      rebuild, check and promote, site news post.
- [ ] Quarantine growth: monthly-means year-file rewrites move ~3 GB a month
      to `/proj/cmip6/tmp/quarantine`; nothing clears it. Decide a retention.

## CMIP6 repairs (plan 2026-11-30; runbook 3b-7)

Numeric `1/` dirs are matched to ESGF by name and size and repaired in place
(tooling done 2026-11-30: `esgf.compare` version map and `local_dir`,
`plan_repairs` in-place paths and `version_unknown` reports,
`scripts/audit/cmip6_issues.py`).

- [ ] Check whether `/proj/cmip6/tmp/cmip6/nc-file-list.txt` records sizes
      or versions (second source for the version map; were the empties ever
      non-empty?).
- [ ] Julian-calendar datasets (3,728 files): confirm their gaps are real.
- [ ] Deep-read and checksum the 169 `suspect` files (148 KACE-1-0-G).
- [ ] Next `check_esgf.py --issues`: the gap source_ids (`--issue-class
missing`) and overlap source_ids (`--issue-class duplicated`) done
      2026-12-08; still to do: the whole store (version map for every `1/` dir).
- [ ] Checksums on a candidate set: bulk-event files, overlap and gap
      datasets, a 0.1% random sample.
- [ ] **Globus setup** (`manifests/globus.yaml`, runbook 6). Done
      2026-12-02: native app `client_id` (`whoi-cmip`); VAST destination
      (mapped collection, `/cmip6/tmp/staging`, writes owned by the signed-in
      account); the ORNL bridge returns `globus:` URLs in File records (ANL
      `eagle.alcf.anl.gov` and ORNL collections, ids in `globus.yaml`). Left:
      GDEX collection id and ds633.x terms.
- [ ] Clean up staging: the G1 trial copy in `/proj/cmip6/tmp/staging/g0`
      and the empty `CMIP/NCAR/CESM2-WACCM/` dirs left by the pilot.
- [ ] `plan_moves.py --verify`: print progress (hashing a large batch is
      silent for tens of minutes).
- [ ] Later: an unattended Globus identity (client credentials) for
      scheduled updates, with IT and HPC sign-off; the secret goes in a file
      only root can read on HPC, never the repo.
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
- [ ] **CMIP6 invalid list** (`docs/cmip6-invalid-plan.md`): done and live
      since 2026-12-23 (0 invalid). Left: a licence for the
      `cesm` `CESM_HR` files (iHESP states none; the project ended in 2022, so ask
      Texas A&M or NCAR), and KACE-1-0-G `Amon` files with `table_id = day` (3e).
- [ ] Then decide: `mixed` dirs' files not in the latest version
      (quarantine), upstream gaps (list on site), KACE labels, stray `logs/`/`runs/` dirs, version dir
      renames.

## Cleanup proposals (need approval)

Re-fetch from the source (repair plan):

- [ ] Damaged files (`docs/audit-findings.md`, "Damaged files"): only the 12
      truncated GREP daily files are left, with no like-for-like source (see the
      GREP item below). HYCOM and ECCOv5 were repaired 2026-12-07.
- [ ] HYCOM `analysis/`: 44 files whose time is the previous day's. Check
      whether they are NCSS nearest-time substitutes (time not on the upstream
      axis) and relabel or list them.
- [ ] BRAN2020: 3 files with wrong times (`south_salt_1999_330`,
      `north_temp_2000_085`, `north_temp_2003_229`).
- [ ] GREP daily gaps (longest 1999-06-26 to 2001-06-30), or list as incomplete.
      2026-12-07: CMEMS no longer serves GREP v2 (only `202311`: 3 members, FOAM
      dropped), so the 12 truncated files and the gaps have no like-for-like
      source (`audit-findings.md`, GREP). Decide: freeze v2 (quarantine the 12
      truncated files), and/or add `202311` as a separate product (~17 TB daily).

Set aside after a checksum pass (quarantine, never delete):

- [ ] ERA5 quarantine `/proj/cmip6/tmp/quarantine/20261223T124934Z` (2,740
      files, 429 GB) and `20261223T134635Z` (43 ERA5 `.lck` files): delete after
      the hold (maintainer).
- [ ] Litter: `.DS_Store`, `._*`, `*.nc.lck`, `index.html` and `wget-log` under HYCOM.
      HYCOM part (12 `wget-log*`, `GOFS30/1995/index.html`, and a saved FTP
      listing named U+F021 in `HYCOMvGOFS30/`) quarantined 2026-12-07 (cleanup
      moves); `HYCOMvGOFS30/1999/1992/` removed. The rest of the store is left.

Decide what to do with:

- [ ] `cfsr932` (which files are the product; `.gz` and wget scripts).
- [ ] `emu` (leave under `ocean_reanalysis`, or move out of the data tree).

## Messages to send (drafts, not sent)

- [ ] The owner questions in `docs/audit-findings.md`, "Owners" (1-7).
      Claude drafts; the maintainer sends.
