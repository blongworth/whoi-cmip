# Audit findings

What the audit of `/proj/cmip6` found that is still open: decisions to make,
problems to fix, and caveats users need. Keep each entry to what was seen,
how it was checked, and what is still open. When an item is done, move its
details to `docs/archive/audit-log.md` (repair and run logs, inventories,
the level log) and leave a one-line status here. Run outputs are in
`runs/<date>_<level>/` on hydra (gitignored).

Status: **open** (needs action or a decision), **report-only** (noted, no
action planned), **resolved**.

## Summary (2026-12-22)

**Scope.** CMIP6 in four levels, from one file to the full store (L1-L4,
2026-11-12); the non-CMIP6 trees `era5`, `ocean_reanalysis`, `cmems`, `prism`
(X1-X4, 2026-11-13 to 14); a disk-use cross-check of `/proj/cmip6/data`
(2026-11-16); a shallow look at `/proj/cmip6/cmip5`. The audit itself was
read-only; repairs since went through reviewed move manifests.

**Size** (2026-11-16). 286.55 TB (apparent) and 1,346,890 `.nc` under
`/proj/cmip6/data`; 3.6 TB is non-`.nc`; CMIP5 adds 18 TB outside `data/`.
16 catalogs are enabled (`manifests/catalogs.yaml`). Disk and catalogs agree
apart from each catalog's invalid list. Not cataloged: PRISM and cfsr932
(listed on the site), `emu`.

**Health.**
- CMIP6: of 14,462 empty files, 14,455 were re-fetched from ESGF (2026-11-30
  to 12-03); 3 `CESM2-WACCM` have no reachable copy (quarantined) and the 4
  `KACE-1-0-G` ones were misfiled placeholders (quarantined 2026-12-23). The
  invalid list is empty since 2026-12-23 (`docs/cmip6-invalid-plan.md`):
  native CESM moved to `data/cesm`, SAM0-UNICON's published underscore names
  accepted. Overlaps and gaps: partly sorted (2026-12-10).
- Non-CMIP6: of 36 damaged files, HYCOM and ECCOv5 are repaired; the 12
  truncated GREP daily files have no like-for-like source. ERA5 mixes old-
  and new-CDS formats, so some datasets open only with a preprocess step.
- Tooling: threaded opens crash on hydra, and long runs need
  `use_cftime=True`; both affect users.

**Open decisions** (details below; actions in `docs/todo.md`).
- CMIP6 version dir renames (numeric `1`, bare-date dirs): later.
- Native CESM output, now in `/proj/cmip6/data/cesm` (2026-12-23): listed
  on the Products page, not catalogued (decided 2026-12-23). `CESM_HR` is
  from iHESP, with no stated licence.
- GREP daily: freeze v2 as incomplete, and/or add the `202311` release.
- Cleanup proposals (quarantines, duplicates, stray files) and the owner
  questions, waiting on approval.
- Unsettled: cfsr932, `emu`, the CMIP5 tree; rebuild cadence for non-CMIP6
  catalogs.

## Store layout

### Version directories (open)
- **Numeric** (`.../gn/1/`, not `vYYYYMMDD`): the usual layout here, and in the
  old server's file list (L1, 2026-11-12). `drs.py` accepts them as `ok` (scan
  column `version_scheme` = `numeric`), so `reorg` never moves them. They will
  not match ESGF versions as names. Decision (2026-11-30): match them to ESGF
  by file name and size and repair in place (same name, same `1/` dir);
  `check_esgf` writes `esgf_version_map.parquet` (`single` / `mixed` /
  `none` per dir). Renaming `1/` to `vYYYYMMDD` from that map is a separate,
  later decision (`audit-runbook.md` step 4).
- **Bare date** (`20201224`, no `v`): `CMIP/CAS/CAS-ESM2-0` and possibly others
  (count `version_scheme = 'bare_date'` in the scan). They scan as `ok` and are
  not reorganized. The DRS path is just `v` + the dir name, so they are a safe
  `reorg` candidate and would match ESGF. Decide: rename?

### Disk use (2026-11-16; open: VAST physical use)
`du` over `/proj/cmip6/data` (Slurm 358247) against the catalogs: allocated
equals apparent, so the 286.55 TB is logical size; physical use after VAST
compression and dedup is not visible from hydra. Open: ask the VAST admin or
IT for the capacity/quota figure. Per-product numbers:
`docs/archive/audit-log.md`, "X4 inventory", and the level log.

### Stray files (open, cleanup needs approval)
- `.DS_Store`/`._.DS_Store` in `cmip6/CMIP/`, `CMIP/NCAR/`, `data/`, `era5/`,
  `era5/reanalysis/*`, `ocean_reanalysis/`, `ECCOv5/`, `ORAS5/`. Scan as
  `not_nc`. Harmless.
- Empty `logs/` and `runs/2026-11-12_L3/` in `/proj/cmip6/data/cmip6`, made
  2026-11-12 by a `mkdir` run inside the store. They show up as scan shards.
  Remove with `rmdir` (refuses if not empty).
- `ocean_reanalysis/NWA_downscaling`: empty.
- ERA5 `*.nc.lck` lock files (2023-01-14); `ORAS5/wget_oras5.sh`. (HYCOM
  `index.html`, `wget-log` files and the `GOFS30/1999/1992/` dir were
  quarantined 2026-12-07.)

## Tooling

HDF5 file locking fails on VAST ("NetCDF: HDF error"): every reader sets
`HDF5_USE_FILE_LOCKING=FALSE` (resolved; `docs/archive/audit-log.md`).

### Threaded dataset opens segfault on hydra (open, affects users)
`check_catalog` died (exit 139, SIGSEGV; later 135, SIGBUS) when `to_dask()`
opened a multi-file dataset. `python -X faulthandler` puts the crash in dask's
thread pool, several threads in `netCDF4_.open_store_variable` at once. Single
files open fine, and the largest smoke-catalog dataset (CESM2 `ta850`, 438,000
daily steps) opens with `dask.config.set(scheduler="synchronous")`. So this
netCDF4/HDF5 build is not safe for concurrent opens.

Seen with uv's standalone Python 3.14.10, `netcdf4` 1.7.5.1.post1 (PyPI wheel,
bundled HDF5), xarray 2026.9.0, dask 2026.8.0, intake-esm 2025.7.9. Not tested
with a module or conda HDF5, which might not crash; the workaround works either
way. `check_catalog.py` now uses the synchronous scheduler and
`HDF5_USE_FILE_LOCKING=FALSE`.

Open: `site/catalog.qmd` and `site/browse.qmd` show
`to_dataset_dict()`/`to_dask()` with the default scheduler. Document the
workaround on the site. Done 2026-12-17: the notebooks (`quickstart`,
`20crv3`, `era5`) pass `threaded=False`, and `slurm/build_site.sbatch` sets
`ITK_ESM_THREADING=False` (intake-esm's switch for the same thing), after
`era5.ipynb` failed three of four site builds (jobs 463361, 464153, 464167:
`NetCDF: Can't open HDF5 attribute` in dask's thread pool).
Done 2026-12-22: the notebooks also set `dask.config.set(scheduler="synchronous")`
(reads, not just opens); the snippets on `catalog.qmd`, `access.qmd`,
`dataset.qmd` and the Browse page set locking off, the synchronous scheduler
and `threaded=False`; `site/reading-netcdf.qmd` (Learn menu) explains both
issues for users. Still open: confirm in a site build.

Engine and worker tests (2026-11-23, Slurm jobs on hydra, 8 cpus, 1,000-file
EC-Earth3-Veg piControl Amon datasets, locking off; ad hoc scripts, not in
the repo):
- Benchmark (job 411810; each method run twice; total = open + full ~6 GB
  read): `netcdf4` synchronous 96 s; `h5netcdf` with 8 worker processes × 1
  thread 98 s (slower opens, faster reads); `h5netcdf` synchronous 136 s;
  `h5netcdf` threaded 171 s. Failed: `netcdf4` threaded (exit 135, 139) and
  `netcdf4` with worker processes (`NetCDF: HDF error`). All passing methods
  agree on the mean. Job 411788 had already shown `h5netcdf` (h5py 3.16.0,
  its own HDF5 2.0.0; h5py must be installed explicitly) does not crash
  threaded.
- Worker check (job 411843): every worker had `HDF5_USE_FILE_LOCKING=FALSE`,
  so locking is not the cause. Single opens in workers pass; the intake-esm
  open crashes a worker even with `threads_per_worker=1`. The trace shows a
  task thread in `nc_open` while xarray's `CachingFileManager.__del__` closes
  another file from a different thread; the crash is in HDF5's shared API
  context (`H5CX_pop`), which this non-thread-safe build does not protect.
  A dask worker is never single-threaded for netCDF calls.
- Conclusion: with `netcdf4`, only the synchronous scheduler is safe (no
  threads, no workers); it is also the fastest here. For heavy parallel work,
  `h5netcdf` (h5py serializes all HDF5 calls) with process workers. A
  thread-safe HDF5 alone would not fix `netcdf4`: netCDF-C is not thread-safe.

Test (by hand on a hydra login node; repeat after any change to Python,
`netcdf4`, dask or xarray, or on a module build):
1. Build a catalog with a many-file dataset (`build_catalog.py --root
   .../CMIP/NCAR/CESM2`). One-file datasets never crash.
2. Pick the dataset with the most files: read the CSV with
   `infer_schema_length=0` (keeps `version` a string), count by `master_id`,
   `version`; the key is `master_id.version`.
3. In two processes, with `HDF5_USE_FILE_LOCKING=FALSE` and `python -X
   faulthandler`, run `intake.open_esm_datastore(<json>)[key].to_dask()`: with
   the default scheduler (bug present: exit 135 or 139), then synchronous
   (exit 0). Check `${PIPESTATUS[0]}`; a `tail` hides the exit code.

Not automated: the laptop and CI have other HDF5 builds and no multi-file VAST
data (macOS never crashed). A regression test would open a few small synthetic
files threaded in a subprocess on hydra, skipped off-HPC.

### Long runs need `use_cftime=True` (open, affects users)
`to_dataset_dict()` on `CMIP6.CMIP.CNRM-CERFACS.CNRM-CM6-1.piControl.r1i1p1f2.Eday.hus850.gr.1`
(4 `ok` files) fails with `Cannot combine along dimension 'time' with mixed
types. Found: DatetimeGregorian, Timestamp`. Years past 2262 don't fit
datetime64[ns], so some files decode to cftime and some to Timestamp. Not a
data problem. Fix: `xarray_open_kwargs={"use_cftime": True}`. `check_catalog`
passes it; the site docs should say so for piControl and other long runs.

### `columns_with_iterables` (resolved by not using it)
intake-esm 2025.7.9 with polars 2.1 can't open a catalog that sets it
(`json_decode() missing ... 'dtype'`). Generic catalogs store a multi-variable
`variable_id` as a comma-joined string, so `cat.search(variable_id=...)` needs
the exact string. Revisit when intake-esm is fixed.

### Other (report-only)
- `check_nc --deep` prints `UserWarning: missing_value not used since it cannot
  be safely cast to variable data type` (CESM2 `tas`: double `missing_value`,
  float variable). Harmless; not suppressed.
- A stat-only scan of `ocean_reanalysis/emu` (>100k entries) over the SMB mount
  did not finish in 30 minutes. Scan non-CMIP6 trees on HPC.

## Dataset findings

CMIP6, from the L4 scan, `check_nc` and `find_gaps`. "2022 list" is the old
server's file list (Feb 2022).

### Problem register (2026-11-30, `cmip6_issues.py` on L4; Slurm 439584)
`runs/2026-11-30_repair0/issues.{parquet,md}`. Every count that can be
compared matches the audit. "Datasets" means distinct dirs.

| Class / reason | Rows | Datasets | Note |
|---|---:|---:|---|
| `broken / nc_empty` | 14,462 | 129 | none has a readable same-named copy elsewhere in the scan, so every one is an ESGF re-fetch |
| `duplicated / overlap` | 661 | 379 | 370 have overlap as their gap status; the other 9 also have gaps |
| `missing / gap` | 279 | 106 | |
| `missing / gap_hidden` | 3 | 2 | all `EC-Earth3-CC`. Only counts holes between readable files; datasets that are wholly empty, or empty at either end, don't show here |
| `mislabeled` | 7 + 8 | 6 + 7 | |
| `nonstandard_name` | 2,216 | 45 | |
| `not_nc / .json` | 31,030 | 31,030 | one per dataset dir, every model, named `<var>_<table>_<source>_<exp>_<member>_<grid>.json`: a dataset's CMIP6 global attributes plus an `id` hash (checked on one file). Probably what the old server's Solr index was fed from, so leave them while the old server runs |
| `not_nc` other | 11 | | 9 `.DS_Store` (CESM2, LENS, `CMIP/`); `CMIP/NCAR/LENS/diatChl/.md5_results` (921 B, 2024-11-21; keep, may help check LENS); one `.nc.copy`: an `r3i1p1f1` FGOALS-f3-L `mrso` file (104.7 MB, 2019-09-27) inside the `r1i1p1f1` dir. Proposal: compare with the `r3i1p1f1` file, then quarantine |
| `suspect / bulk_event_mtime` | 169 | 166 | read ok, mtime 2022-02-03/04 (UTC): `KACE-1-0-G` 148 (abrupt-4xCO2 52, 1pctCO2 52, amip 44), `FGOALS-g3` 10, `FIO-ESM-2-0` 6, `FGOALS-f3-L` 2, `KIOST-ESM`, `CAS-ESM2-0`, `E3SM-1-0` 1 each. Proposal: deep-read and checksum them |

**Empty files by dataset**: 124 of the 129 datasets are **all empty**
(14,278 files), so they are missing datasets with placeholder names, not
damaged files: `EC-Earth3-CC` 1pctCO2 46 (7,426 files) and abrupt-4xCO2 43
(6,767), historical 1; `CAS-ESM2-0` 23; `SAM0-UNICON` 4; `CESM2-WACCM` 3;
`KACE-1-0-G` 4. Five are partly empty: `EC-Earth3-CC` abrupt-4xCO2, 4
datasets (183 of 660 files empty), and 1pctCO2, 1 (1 of 165).

Consequences for the repair plan:
- An all-empty `1/` dir maps to no ESGF version (`none`: sizes can't match),
  so its empties are matched to the **latest** ESGF version by name, and
  missing files are not looked for. If the latest version has different file
  names (re-chunked), the empties come out `report_only`
  (`corrupt_not_on_esgf`). Proposal: for all-empty dirs, fetch the whole
  latest ESGF version into the dir and quarantine all the placeholders.
  Built 2026-11-30 (`all_empty` map status).
- The 4 `KACE-1-0-G` empties are the `day` files in `Amon` dirs
  (`path_filename_mismatch`). Repairing them in place would put correct
  `day` data back under `Amon`, so leave them out of the first pass and
  decide the label question first. Pilot on `CESM2-WACCM` (3 all-empty
  datasets, numeric dirs), then `CAS-ESM2-0` (bare-date dirs).

### Zero-byte files: 14,462 (14,455 repaired; 4 quarantined; 3 open)
All from one bulk event (mtimes 2022-02-03/04): `EC-Earth3-CC` 14,378,
`SAM0-UNICON` 44, `CAS-ESM2-0` 33 (all re-fetched from ESGF and replaced in
place, 2026-11-30 to 12-03), `KACE-1-0-G` 4, `CESM2-WACCM` 3. Open: the 3
`CESM2-WACCM` `Ofx` files have no reachable copy on ESGF (quarantined
2026-12-06; the dataset is missing). The 4 `KACE-1-0-G` empties (daily-named files in
1pctCO2/abrupt-4xCO2 `Amon` dirs) were quarantined 2026-12-23
(`docs/cmip6-invalid-plan.md`, phase 1). `find_gaps` reads filenames only,
so empty files hide gaps; build worklists from `ncinfo` (`nc_status =
empty`), not the catalog's invalid list. Repair logs:
`docs/archive/audit-log.md`, "CMIP6 repairs".

### Non-standard filenames: 2,216 `bad_filename` (resolved 2026-12-23)

Resolved by `docs/cmip6-invalid-plan.md` (moves in
`manifests/moves/2026-12-23-*.yaml`, logs in `runs/2026-12-23_invalid/`):
the 578 native CESM files moved to `/proj/cmip6/data/cesm/{LENS,CESM_HR,CESM2-LE}`
(215.72 GB). The 1,638 SAM0-UNICON files are ESGF's own names: the latest
version (v20190910) publishes `_`-separated ranges for years 281-700, and
every local file matched ESGF by name and size (Slurm 472985). `drs.py`
accepts that form for SAM0-UNICON only (`UNDERSCORE_RANGE_SOURCES`), which
replaces the rule below of not loosening the parser. The same 39 dirs held
the superseded v20190323 files for those years (offset chunks, 1,638 files,
0.44 TB), which the catalog had been serving: quarantined
(`/proj/cmip6/tmp/quarantine/20261223T155030Z`). `whoi_cmip6` rebuilt
(Slurm 473018): 729,966 files, 31,148 datasets, 0 invalid.

Before (history):
Excluded from the catalog. Do not loosen the parser or `reorg` them.

- **Native CESM output under `CMIP/NCAR`** (578): `LENS` 254, `CESM_HR` 254,
  `CESM2-LE` 70, with names like
  `b.e11.B20TRC5CNBDRD.f09_g16.001.cam.h0.PSL.185001-200512.nc` and
  `cesm2_historical_aice_member_r10i1181p1f1.nc`. Added after the 2022 list.
  One file from each has no CMIP6 global attributes: `LENS` is CESM1/CAM5
  (CMIP5 era, 2013), `CESM_HR` has no CMIP metadata, `CESM2-LE` is native CICE
  output with CMIP6-style member names. Not published CMIP6, don't fit the DRS.
  Decision (2026-11-30): move them out of the CMIP6 tree to a sibling of
  `data/cmip6` (proposed `/proj/cmip6/data/cesm/{LENS,CESM_HR,CESM2-LE}`;
  name to confirm), keeping their layout. Plan with `plan_moves.py
  relocate` (`audit-runbook.md` 7c); needs approval. Whether to list or
  catalog them there is a later decision.
- **SAM0-UNICON** (1,638, all in the 2022 list): an underscore between
  six-digit dates (`tauuo_Omon_SAM0-UNICON_piControl_r1i1p1f1_gn_055101_056012.nc`).
  Open: upstream names or a WHOI rename? Cataloging them needs a reviewed rename.

### Label mismatches (report-only)
All in the 2022 list. The 8 `path_filename_mismatch` files below were
quarantined 2026-12-23 (`/proj/cmip6/tmp/quarantine/20261223T153724Z`): the
4 KACE files were 0-byte placeholders (the daily data are in the `day`
dirs), the 3 SAM0 `fx` files older copies beside correctly named ones, the
FIO file a test file. The 4 KACE `attr_mismatch` files are still open.
- **`KACE-1-0-G` `tasmax`/`tasmin`** mix table labels: 4 `attr_mismatch` files
  (`historical`, `ssp585`) are named and filed `Amon` but have `table_id = day`;
  4 `path_filename_mismatch` files are named `…_day_…_gr_18500101-20001230.nc`
  in `Amon` dirs (and are 0 bytes).
- **`SAM0-UNICON` `fx`** (3): random filename suffixes (`…_gnRx4IoZ65553.nc`),
  so both `path_filename_mismatch` and `attr_mismatch` (`grid_label`).
- **`FIO-QLNM/FIO-ESM-2-0/piControl`** (1):
  `thetao_Omon_PCMDI-test-1-0_piControl-withism_r3i1p1f1_…`, a test file for
  another model and experiment.

Totals: 8 `path_filename_mismatch`, 7 `attr_mismatch`.

### Overlaps (370 datasets) and gaps (106) (open, Phase B)
From filenames (`find_gaps`, no `--core`, empty files counted as present).
- Overlaps: `NorESM2-MM` 97, `TaiESM1` 59, `FGOALS-f3-L` 53, `FGOALS-g3` 34,
  `ScenarioMIP/NorESM2-LM` 21, about 20 more models with 1-16. Typically two
  files in one `/1/` dir with nearly the same span (`000101-001012` beside
  `000102-001012`; `185001-199912` beside `185001-200912`). Likely more than one
  ESGF version downloaded into `1`; not confirmed.
- Gaps: `NorESM2-LM` 19, `SAM0-UNICON` 12, `CESM2-WACCM-FV2` 10, `E3SM-1-0` 9,
  `CESM2-FV2` 8, `IITM-ESM` 7, `CNRM-CM6-1-HR` 6, `TaiESM1` 6, `GISS-E2-1-G` 5,
  about 12 more. Real missing chunks (e.g. `CIESM` ssp585 `rtmt` 210012 ->
  402901). False gaps not ruled out: the `julian` calendar (3,728 files) was not
  checked.
- The biggest groups have the same counts in the 2022 list, so they predate
  the reorganization.

Cases looked at (all report-only):
- **CESM2 abrupt-4xCO2 `day/pr`, `day/prc`**: `…_01410101-01510101.nc` has
  3,651 steps (a `noleap` decade is 3,650), so 0151-01-01 is also in the next
  file. Both `ok`. Dated Jan 29 2020, its neighbors Sep 2019. `prc` inferred
  from the gap table, not inspected. Open: same filename on ESGF?
- **MIROC-ES2L past1000 `Amon/tas`**: stub `…_085001-085011.nc` (11 steps,
  260 KB) beside `…_085001-104912.nc`, duplicating its first 11 months. Both
  dated Oct 19 2021, both in the 2022 list. Time axes compared, not values.
  Open: on ESGF? If not, quarantine after a value comparison.
- **GISS-E2-1-G lig127k r1i1p1f1** (`Amon/{tas,tasmax,tasmin,ts}`,
  `Omon/tos`): years 3000-3099 (two 50-year files) missing in all five; the
  2022 list has the same four `tas` files. Same in every variable, so a source
  or download cause, not corruption. Open: on ESGF? Then a `plan_repairs`
  candidate.

Open: ESGF is needed to pick which overlapping file to keep and which gaps are
upstream.

Status (2026-12-10): `check_esgf --issue-class duplicated` sorted the 379
overlap dirs; 113 extra files fully covered by the ESGF version were
quarantined and `whoi_cmip6` rebuilt. Next steps (the 95 `mixed` dirs, the 17
unmapped) are in `docs/todo.md`.

## Non-CMIP6 holdings

Trees under `/proj/cmip6/data` besides `cmip6/` and `reanalysis/20crv3`:
`era5/`, `ocean_reanalysis/`, `cmems/`, `prism/`. Inventory and health check
2026-11-13 to 14 (X1-X4); catalogs built 2026-11-20. Decision (2026-11-13):
catalog in place, no moves; anything below that implies a move is a
**proposal** and goes through plan, approve, apply. Inventory tables, the
damaged-file list and the catalog build: `docs/archive/audit-log.md`,
"Non-CMIP6".

### Classification (open, confirm)

| Tree / dir | Class | What it is |
|---|---|---|
| `era5/reanalysis` | catalog (curated, `products/era5.yaml`) | ERA5 single and pressure levels, 1hr/3hr/6hr/daily/monthly |
| `era5/quarantine_2022_20260807T140218` | deleted 2026-12-23 | partial 2022 monthly means, replaced |
| `era5/download-scripts` | archived 2026-12-23 | CDS download and merge scripts (provenance); now `/proj/cmip6/archive/old-scripts/download-scripts` |
| `ocean_reanalysis/glorys12v1` | catalog | GLORYS12V1 daily means, 1993-2024 |
| `cmems/GLOBAL_REANALYSIS_PHY_001_030` | catalog | GLORYS12V1 monthly means 1993-2024, plus statics |
| `ocean_reanalysis/CMEMS_ENSAMBLE/daily` | catalog | GREP v2 daily (4 members per file), 1993-2011 |
| `ocean_reanalysis/ORAS5/oras5/monthly/global-reanalysis-phy-001-031` | catalog | GREP v2 **monthly** 1993-2019 (not ORAS5) |
| `ocean_reanalysis/ORAS5/oras5/monthly/oras5` | catalog (`oras5`) | ORAS5, extracted from yearly `.tar.gz` archives to NetCDF4 (2026-12-10; archives deleted) |
| `ocean_reanalysis/bran2020` | catalog | BRAN2020 daily (north/south halves) and monthly |
| `ocean_reanalysis/sodav3122` | catalog | SODA 3.12.2, 5-day and monthly, regridded and native |
| `ocean_reanalysis/HYCOMvGOFS30`, `HYCOMvGOFS31` | catalog | HYCOM reanalysis daily snapshots, global and NW Atlantic subset |
| `ocean_reanalysis/ECCOv5` | catalog | ECCO v5 alpha, lat-lon and nctiles |
| `ocean_reanalysis/cfsr932` | decide | CFSR (ds093.2) GRIB converted to `.grb2.nc`, `.gz`, wget scripts, `good/new/old` dirs |
| `ocean_reanalysis/emu` | exclude | EMU (ECCO Modeling Utilities) install: software, container, inputs |
| `ocean_reanalysis/NWA_downscaling` | exclude | empty |
| `prism/netcdf` | listed | PRISM monthly precipitation, decadal NetCDF 1895-2019 (no coordinates; see PRISM) |
| `prism/bil` | exclude (source) | the PRISM `.bil.zip` the NetCDF was made from |
| `.DS_Store`, `._*` | exclude | macOS litter |

Every `catalog` entry is in `manifests/catalogs.yaml` and enabled
(2026-11-20). Decision (2026-11-13): catalog ERA5 plus one or two ocean
products and list the rest. Chosen 2026-11-15: ERA5, GLORYS12V1 daily (1
dataset, 11,681 files) and SODA 3.12.2 (3 datasets, 5,586 files), all
enabled, 0 invalid, `check_catalog.py` passing. Extended 2026-11-18 to every
NetCDF product (see "Non-CMIP6 catalogs"). The disabled `prism` and the
`listed:` entry `cfsr932` are on the Other holdings
page (`site/holdings.qmd`) with path, years, caveats and citation.
Check/rebuild cadence per product is undecided.

### Damaged files (open: 12 GREP daily)
X4 `check_nc` found 36 damaged of 614,746 `.nc`. HYCOM (23) and ECCOv5 (1)
were repaired 2026-12-07 (HYCOM `analysis/` 2013-08-02 has no source). Left:
the 12 truncated GREP daily files (see GREP). Catalogs list damaged files as
invalid.

### ERA5
**Two time formats in one dataset** (open, affects users). Old-CDS files use
dim `time` (`gregorian`); new-CDS files (2022 monthly means, all 2023-2025)
use `valid_time` (`proleptic_gregorian`) plus `number` (scalar) and `expver`
(string). 50 of 145 variable dirs mix the two (5 pressure-level monthly means,
39 single-level monthly means, 6 of the 1hr variables). `ncinfo` finds either
(`time_name`) and the header gap check treats the calendars as one after 1582.
Tested on HPC (2026-11-15, `reanalysis.era5.mon.sfc.2m_temperature`, 47
files): a plain `to_dataset_dict()` fails, and so does the rename alone with
`use_cftime=True` (`DatetimeGregorian` vs `DatetimeProlepticGregorian`, `Cannot
combine along dimension 'time' with mixed types`). Two recipes work (564
steps, 1979-01 to 2025-12, sorted, unique):
- without `use_cftime` (ERA5 starts in 1979, so both decode to `datetime64`),
  `preprocess` renames `valid_time` to `time` and drops `number` and `expver`;
- with `use_cftime=True`, also `ds.convert_calendar("standard", dim="time",
  use_cftime=True)`.

Pressure-level monthly means also differ in level: old `level` (int32,
`millibars`, 1 to 1000), new `pressure_level` (float64, `hPa`, 1000 to 1), and
`z` is float64 vs float32. The time fix alone fails ("Coordinate variable level
is neither monotonically increasing nor decreasing"); renaming `pressure_level`
to `level` and `sortby("level")` combines all 47 files (561 steps; the 3
missing months are the 2022 gap). The result keeps the first file's `level`
units. `check_catalog.py` (3 sampled datasets, `use_cftime=True`) failed 2 of 3
on `whoi_era5`; it now retries with `check_catalog.normalize_cds` (rename,
drop, sort levels, convert calendar) and reports "only with preprocess". The
user recipe is on `site/catalog.qmd`. Don't rewrite files.

**Two grids.** Long-name dirs are 0.25 deg (1440 x 721; 37 pressure levels).
Short-name dirs are 1 deg (360 x 181): `3hr/{T2m,mfd,olr,sp,tcw,uv10m,vert-int}`,
`pressure-levels/3hr/uvq` (37 levels), `pressure-levels/6hr/Z` (200, 500,
850 hPa); `mfd` is a regional subset (160 x 76). The manifest maps them to CDS
names (T2m -> 2m_temperature, olr -> top_net_thermal_radiation (holds `ttr`),
mfd -> vertically_integrated_moisture_divergence, Z -> geopotential) with level
`sfc-1deg` / `plev-1deg` / `plev3-1deg`, so they are their own datasets and
don't mix grids.

**File granularity.** `single-levels/1hr`: daily files 1979-2022; 7 variables
(`10m_u/v_component_of_wind`, `2m_temperature`, `mean_sea_level_pressure`,
`sea_surface_temperature`, `surface_latent_heat_flux`, `geopotential`) are held
twice for 2023-2025, as daily files *and* yearly `YYYY_<var>.nc` (17,170 files
= 16,071 days 1979-2022 + 1,096 days + 3 yearly). Decision (2026-11-15):
catalog the daily files; the 21 yearly files are dropped from
`products/era5.yaml`. Quarantined 2026-12-23 (`docs/era5-plan.md` 1c'). `6hr`: monthly files (single levels), daily files (pressure
levels). `daily/surface_latent_heat_flux`: 2022-2023 only.

**Coverage** (live catalog, 2026-12-28): 1hr 1979 to 2026-09-30, except wave
variables (from 2015) and `geopotential` (2023-2025); monthly means 1979 to
2026-09; 6hr pressure levels to 2022-10-31; 3hr 1 deg to 2021-03/05/08.

**Gaps and bad files** (resolved):
- Pressure-level monthly means 2022 stop at September (`geopotential`,
  `specific_humidity`, `temperature`): old 9-month downloads. Replaced; the
  2022 files hold 12 months (checked 2026-12-28).
- 6hr `volumetric_soil_water_layer_4`: `1998-11_...nc` holds October 1998;
  moot, since 6hr soil water is dropped (`docs/era5-plan.md`, "Variable
  changes").
- `1hr/evaporation/1993-05-03_evaporation_corrupted.nc` beside a good
  `1993-05-03_evaporation.nc`; reads `ok`, the catalog's name pattern leaves it
  out. Quarantined 2026-12-23 (`docs/era5-plan.md` 1c').
- `monthly-means/evaporation/x.nc`: another 9-month 2022 file, same size as the
  quarantined one but different bytes (a second download); catalog-invalid.
  Quarantined 2026-12-23 (`docs/era5-plan.md` 1c').

**Quarantine** (resolved; deleted by the maintainer 2026-12-23).
`era5/quarantine_2022_20260807T140218/single-levels/monthly-means/<var>/2022_<var>.nc`,
28 files of 9 months each (2022-01 to 2022-09, dim `time`), written 2022-12-02/03
by `grib_to_netcdf` (old CDS). The live file at the same path under
`era5/reanalysis` holds 12 months (`valid_time`, new CDS, `cfgrib` history
2026-07-29), mtime 2026-08-07 18:03-18:11, uid 17588, the quarantine dir's
owner (created 14:02 that day). Size and sha256 differ for all 28
(`runs/2026-11-13_X3/quarantine/compare.parquet`). The 11 wave-field variables
weren't quarantined: their 2022 files were complete (fetched 2023-01-14). So
the incomplete files were re-fetched and the old ones set aside; nothing in the
quarantine is needed. Outside the catalog root. Deleted by the maintainer
2026-12-23.

**CDS variable rename** (2026-12-15): the CDS request value for
`evaporation` is now `total_evaporation` (`source.request_names` in the
product manifests); store paths, catalog and the name in the files (`e`)
are unchanged. Confirmed 2026-12-28: a new ERA5T fetch (1hr, 2026-12-21)
still holds `e` (`check_fetched` reports `content_bad` if not).

Decided and done: ERA5 holds final data only (2026-11-18; ERA5T is its own
product, `docs/runbook-era5t.md`); the L2 repair replaced the ERA5T found in
2025 and 2022 files (2026-12-04/07); the 1 deg and 6hr deletion proposal was
dropped (2026-12-11). Runs, numbers and the PI question: `docs/archive/audit-log.md`,
"ERA5 runs and decisions".

### GLORYS12V1 (cataloged; open: duplicates)
- **Monthly: 36 duplicate `_(1).nc` files.** 2019-2021 each have 24 files,
  `mercatorglorys12v1_gl12_mean_YYYYMM.nc` and `..._(1).nc`. Two pairs compared
  with `cmp` (2019-01, 2019-06): byte-identical, 1.29 GB each; the `(1)` copies
  are older (2023-11-19 vs 2024-01-22). ~46 GB. They show as `duplicate` in the
  gap check. Proposal: quarantine the `(1)` copies after a full checksum pass on
  HPC. 2024 has only January. The `glorys12v1_monthly` catalog lists the
  copies as invalid (`exclude`).
- **Daily: naming and product change.** 1993-2019
  `mercatorglorys12v1_gl12_mean_YYYYMMDD_RYYYYMMDD.nc`; from 2020
  `cmems_mod_glo_phy_my_0.083deg_P1D-m_..._YYYY-MM-DD.nc`; from mid-2021
  `cmems_mod_glo_phy_myint_...` (interim, 184 of 2021's files). Check on HPC
  that variables and units match across the change; note the my/myint switch on
  the site. 2024: 359 days.
- Daily and monthly are different products (daily vs monthly means of
  GLOBAL_(MULTIYEAR|REANALYSIS)_PHY_001_030), same grid and variables. Not
  duplicates.

### GREP (cataloged; open: gaps)
- **Daily** (`CMEMS_ENSAMBLE/daily`): 4 members x 6 variables per file
  (`*_cglo`, `*_foam`, `*_glor`, `*_oras`), so `variable_id` is long;
  1993-01-01 to 2011-06-01. Besides the 12 truncated files, whole runs are
  missing: 1993-11-22..30, 1995-01-03..02-28, 1996-02-29, **1999-06-26..2001-06-30**,
  2002-05-06..10, 2006-11-07..12-31, 2007-06-05..30, 2007-08-24..31,
  2010-01-03..03-31. Most start at a truncated file and end at a month start:
  monthly downloads that stopped. The last file (2011-06-01) is truncated too,
  so the series probably ends where a download stopped. Proposal: re-fetch from
  CMEMS, or list as incomplete.
- **No like-for-like source (checked 2026-12-07).** The store files are the
  2018 GREP v2 release (`dataset: global-reanalysis-phy-001-031-grepv2-daily`,
  history "Creation 2018-Nov-14"; 4 members x 6 variables, ~2.2 GB/day).
  CMEMS STAC for `GLOBAL_MULTIYEAR_PHY_ENS_001_031` lists only version
  `202311`: dataset `cmems_mod_glo_phy-all_my_0.25deg_P1D-m_202311`,
  1993-01-01 to 2025-12-31, **3 members** (`cglo`, `glor`, `oras`; FOAM
  dropped) plus `siconc`/`sithick`, native files
  `<year>/<month>/cmems_mod_glo_phy-all_my_0.25deg_P1D-m-YYYYMMDD.nc`
  (~1.4 GB/day). Re-fetching would mix two releases in one dataset, so the
  12 truncated files and the gaps cannot be repaired in place. Options
  (decision open): keep v2 frozen as an incomplete archive (quarantine the 12
  truncated files, no replacement), and/or add `202311` as a separate product
  (full daily 1993-2025 is ~12,000 files, ~17 TB; needs a CMEMS download path
  with the maintainer's login, none exists yet).
- **Monthly** is in the "ORAS5" dir: `ORAS5/oras5/monthly/global-reanalysis-phy-001-031`
  is GREP v2 monthly (27 files, 1993-2019), cataloged as `grep_monthly`.

### BRAN2020 (cataloged 2026-11-20; open: re-fetch)
- **3 daily files with the wrong time** (headers read `ok`; units `days since
  1979-01-01`):

  | File (`daily/global/`) | Should be | Time in file |
  |---|---|---|
  | `1999/bran2020_daily_south_salt_1999_330.nc` | 1999-11-26 | 1984-06-08T07:31:13.83 |
  | `2000/bran2020_daily_north_temp_2000_085.nc` | 2000-03-25 | 1980-03-03T01:18:26.54 |
  | `2003/bran2020_daily_north_temp_2003_229.nc` | 2003-08-17 | 1982-01-20T07:31:13.83 |

  Fractional-second garbage suggests corrupted bytes, so the data is suspect
  too (not deep-read). Proposal: re-fetch from NCI. The catalog excludes
  them meanwhile.
- One file per variable (`eta_t`, `salt`, `temp`, `u`, `v`); daily files come in
  `north`/`south` halves (rules set `level`), which explains the ~7,000
  `duplicate`s per variable.
- Short years: 1998 has 2,325 daily files (to day 258), 2000 has 765 (to day
  85), of a normal 3,285. These are among the 14-16 gaps per variable.
- Time is `ocean_time` (no `axis`/`standard_name`; `ncinfo` finds it by
  units). `lat` units are `"tcell latitude"` (not CF).

### HYCOM (cataloged; open: GOFS 3.0 copies, `analysis/` times)
- GOFS 3.0 (`GLBu0.08` expts 190/191, 1992-2012) and 3.1 (`GLBv0.08_53x`,
  1994-2015). The 3.1 files seen are a NW Atlantic subset (30-60N,
  85.04-40W); 3.1 also has `hycom_bottomtempsaltssh_*` files (NETCDF3) and
  `global/` and `analysis/` dirs (not inspected). Snapshots, not means
  (`field_type: instantaneous`).
- **GOFS 3.0 copies in GOFS31**: 363 files of `HYCOMvGOFS30/1993` (expt 19.0,
  e.g. `hycom_GLBu0.08_190_1993072700_t000.nc`, 1,052.5 GB) are also in
  `HYCOMvGOFS31/global/1994`, same names and sizes (364 shared names in all).
  Byte identity not checked. Proposal: sha256 the pairs, then quarantine the
  GOFS31 copies.
- Gaps: GOFS 3.0 year dirs 9 (mostly 2-15 days), `analysis/` 50 plus 44 files
  whose time is the previous day's; GOFS 3.1 year dirs 44, bottom files 134,
  `analysis/` 11, `global/` 247.
- Layout (mount, 2026-11-18): GOFS 3.1 `analysis/` holds `GLBu0.08` expt
  90.9 files (2015), not GLBv0.08; GOFS 3.0 `analysis/` holds `GLBu0.08`
  2013 files. `global/1994` mixes the 363 GOFS 3.0 copies (`_190_`) with
  325 GOFS 3.1 files (`_530_`); `global/2003` is expts 532 and 533. The
  catalog entries give `analysis/`, `global/` and the NW Atlantic year dirs
  their own `level` and exclude the `_190_` copies.
- Repaired 2026-12-07: 22 of the 23 damaged files replaced, the
  `1999/1992/` stray partial copy quarantined. Open: `analysis/` 2013-08-02
  stays empty (not on the upstream axis), and the 44 `analysis/` files whose
  time is the previous day's may be THREDDS nearest-time substitutes
  (`docs/todo.md`).
- Opens only with `open_kwargs: {drop_variables: [tau]}` (`tau`'s units are
  "hours since analysis", upstream NAVO files). Details:
  `docs/archive/audit-log.md`, "HYCOM repair and build".

### ECCOv5 (cataloged, alpha; open: origin)
- V5 Alpha (LLC270, about 1/3 deg), cataloged as is and labeled alpha; no
  final Version 5 is published (checked 2026-11-18).
- Lat-lon files: `TIME` is `months since 1992-01-01` with no calendar, which
  xarray refuses to decode; the catalog sets `open_kwargs: {decode_times:
  false}`.
- `THETA_1992.nc` was truncated; the complete nested copy was moved into
  place 2026-12-07 (`manifests/moves/2026-12-07-ecco-theta1992.yaml`).
- Open: origin of the lat-lon files is not confirmed (likely upstream V5
  Alpha). To settle: compare one file's listing and checksum on ECCO Drive,
  or ask ecco-support. Details: `docs/archive/audit-log.md`, "ECCOv5".

### SODA 3.12.2 (cataloged 2026-11-15)
`gridded/` (regridded `_reg_`, 2,774 5-day + 38 monthly) and `original/`
(native `_or_`, 2,774 5-day): 3 datasets, 5,586 files, 0 invalid. The monthly
axis is 30-day steps from mid-January, not calendar-month centers (2017:
2017-01-16 to 2017-12-12); a site caveat.

### cfsr932 (open, decision; listed only)
CFSR (NCAR RDA ds093.2) converted from GRIB, `.grb2.nc` names, some still
`.gz`; `pgbhnl` atmospheric files in `air_temp/`;
`ocean_var_monthly/{good,new,old}`; `global/` holds only wget scripts.
`daily` has 1 gap; in `global`, `ocnf.gdas.*` and `ocnh.gdas.*` have the same
times and variables (162 pairs). Decide what, if anything, is the product
(owner question 4).

### Resolved products
- ORAS5: extracted from the yearly archives to NetCDF4 and cataloged
  (`oras5`); archives deleted 2026-12-10
  (`manifests/repairs/2026-12-10-oras5.md`).
- PRISM: listed, not cataloged (no time coordinate; decision 2026-11-18);
  the open recipe is in its `caveats` on the Other holdings page.

## CMIP5 tree `/proj/cmip6/cmip5` (open, decision)
Shallow look on hydra (`ls`, `find -maxdepth 3`, `du`; no scan or headers). A
sibling of `data/`. Owner `finn.wimberly`, group `sg-cmip6-mgr`; `data/` dated
Sep 29.
- **18T** apparent, all under `cmip5/data`; **67,178** files, **6,714** `.nc`
  (the other ~60,000 unidentified).
- `cmip5/data/`: `CMIP5/{output,output1,output1-climate,output1-climodes,output2}`,
  `PMIP3/{output,output1}`,
  `reanalysis/{era.20c,era.interim,ncep.reanalysis.i,noaa.cires.20crv2c}`,
  `stat/makeup`.
- Not checked: per-dir sizes, file types, whether the layout is the ESGF DRS,
  overlap of `reanalysis/` with `data/reanalysis` and `era5/`.
- Not in `manifests/catalogs.yaml` or `site/holdings.qmd`. Decide: list on
  Other holdings, catalog, or leave out.

## Owners (open)
Directory uids (`ls -la`; names not resolved): 12795 `era5/`, `cmems/`,
`prism/`, single-levels data; 17588 `era5/reanalysis` and the quarantine; 15795
`pressure-levels`, `download-scripts`; 13493 `ocean_reanalysis/`,
`glorys12v1`, `NWA_downscaling`; 100747 `CMEMS_ENSAMBLE`, HYCOM, `sodav3122`;
16165 `ECCOv5`, `ORAS5`, `bran2020`, `cfsr932`; 16360 `emu`. Per-file
`uid`/`gid` are in the X4 scan (`owners.parquet`).

Draft questions (not sent):
1. (uid 17588) Resolved 2026-12-23: the maintainer deleted
   `era5/quarantine_2022_20260807T140218` and quarantined
   `monthly-means/evaporation/x.nc`; no question left to send.
2. (ERA5 owners) The 1 deg short-name dirs (`3hr/*`, `pressure-levels/6hr/Z`,
   `3hr/uvq`): where and how were they made (CDS grid option, or regridded
   here)? Is `mfd`'s region intentional? Are the `1hr/geopotential` daily files
   for 2023-2025 still needed beside the yearly ones?
3. (uid 16165) cfsr932: which files are the product (`ocean_var_monthly/good`
   vs `new`/`old`), and can the `.gz` and wget scripts go?
4. (uid 13493 / 100747) GLORYS monthly `_(1).nc` copies: OK to remove after a
   checksum check? HYCOM: is the NW Atlantic subset the whole holding?
5. (uid 16165) BRAN2020 1998 and 2000 daily: stopped downloads or intentional?
6. (uid 16360) `emu`: leave as an install under `ocean_reanalysis`, or move out
   of the data tree (proposal)?
7. License and citation for each product (drafts in `manifests/catalogs.yaml`,
   marked FILL IN / CONFIRM).

Dropped 2026-12-22: the ORAS5 question (archives extracted and deleted
2026-12-10) and the ECCOv5 `THETA_1992.nc` question (the complete nested
copy was moved into place 2026-12-07).
