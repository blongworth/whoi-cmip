# Audit log (history)

Finished audit work moved out of `docs/audit-findings.md` on 2026-12-22:
repair and pilot logs, run results, inventories and the level log. Kept for
the record (run dirs, job ids, manifests); nothing here is open. Open items
and decisions are in `docs/audit-findings.md` and `docs/todo.md`.

## Summary before the 2026-12-22 split

**Scope.** CMIP6 in four levels, from one file to the full store (L1-L4,
2026-11-12); the non-CMIP6 trees `era5`, `ocean_reanalysis`, `cmems`, `prism`
(X1-X4, 2026-11-13 to 14); a disk-use cross-check of `/proj/cmip6/data`
(2026-11-16); a shallow look at `/proj/cmip6/cmip5`. All read-only; nothing
on the store was moved, renamed or deleted.

**Size.** 286.55 TB (apparent) and 1,346,890 `.nc` under `/proj/cmip6/data`.
13 catalogs are enabled and in `catalog/live` (2026-11-20). The first 5
(`cmip6`, `20crv3`, `era5`, `glorys12v1`, `soda3122`) hold 1,209,289 files
(211.90 TB). The 8 added on 2026-11-20 hold 111,853 files in 34 datasets
(about 70 TB by the X4 sizes), for 1,321,142 files in all. Not cataloged:
PRISM, ORAS5 and cfsr932 (listed on the site), `emu`, and each catalog's
invalid list. 3.6 TB is non-`.nc`. Disk and catalogs agree exactly apart
from each catalog's invalid list. CMIP5 adds 18 TB outside `data/`.

**Health.**
- CMIP6: 717,672 of 732,134 files (98.0%) read `ok`. The 14,462 empty files
  are almost all `EC-Earth3-CC`, from one bulk event on 2022-02-03/04. 2,216
  files have non-CMIP6 names and are left out of the catalog. 370 datasets
  overlap and 106 have gaps by filename; the largest groups predate the
  reorganization.
- Non-CMIP6: 36 damaged files of 614,746 (GREP daily, HYCOM, ECCOv5), none in
  ERA5, GLORYS, BRAN2020, SODA or PRISM. ERA5 mixes old- and new-CDS formats,
  so some datasets only open with a preprocess step. GREP daily is missing
  about two years; GLORYS monthly and HYCOM hold duplicate copies.
- Tooling: HDF5 locking on VAST (resolved), threaded opens crash on hydra, and
  long runs need `use_cftime=True`. The last two affect users.

**Decisions.**
- 2026-11-13: catalog non-CMIP6 products in place, no moves; catalog ERA5 plus
  one or two ocean products and list the rest.
- 2026-11-15: catalog ERA5, GLORYS12V1 daily and SODA 3.12.2; catalog ERA5's
  1hr daily files, leaving out the 2023-2025 yearly copies.
- 2026-11-18: catalog the remaining NetCDF products with the generic builder,
  ECCOv5 included (alpha, labeled as such); keep PRISM listed.
- 2026-11-20: 8 more catalogs built, checked and enabled (see "Non-CMIP6
  catalogs").

**Main open items.**
- CMIP6 version dir renames (numeric `1` dirs, bare-date dirs): later; repairs
  no longer wait on it (2026-11-30, see "Version directories").
- Repairs: re-fetch CMIP6 empties and gaps from ESGF (plan:
  `docs/audit-runbook.md` 3b-7), and the damaged and missing non-CMIP6 files
  from their sources.
- Out-of-catalog CMIP6 files: native CESM output and SAM0-UNICON names.
- Site docs for users: synchronous dask scheduler, locking off, `use_cftime`.
- Cleanup proposals (quarantines, duplicates, stray files) and the owner
  questions, both waiting on approval.
- Unsettled products: ORAS5 archives, cfsr932, the CMIP5 tree; rebuild
  cadence for non-CMIP6 catalogs.
- HYCOM and ECCOv5 open only with xarray options (`open_kwargs`); the site
  dataset pages show them, not yet checked in a browser.

## Store layout

### Disk use and catalog cross-check (2026-11-16; open: VAST physical use)
`scripts/audit/du_shard.sh` (Slurm job 358247, 26 second-level shards, 0 errors) and
`du_compare.py` (removed 2026-12-18; in git history) against the 5 live catalogs. Output:
`runs/du/358247/compare/`.

- **`/proj/cmip6/data`: 266,870.6 GiB (286.55 TB) apparent, 266,868.8 GiB
  allocated**, 1,541,837 files (1,346,890 `.nc`). Allocated equals apparent, so
  this is logical size; physical use after VAST compression/dedup is not
  visible from hydra. Open: ask the VAST admin or IT for the capacity/quota
  figure.
- **Catalogs: 1,209,289 files, 211.90 TB.** Each catalog equals the `.nc` on
  disk under its root minus its invalid list. 20crv3, glorys12v1, soda3122 and
  cmip6 CFMIP/DAMIP/PMIP/ScenarioMIP match exactly; `cmip6/CMIP` is short
  16,682 files / 658.5 GB (`whoi_cmip6_invalid.parquet`), `era5` 23 files /
  246.7 GB (`whoi_era5_invalid.parquet`).
- **Counts agree with the earlier scans** (cmip6: 732,134 `.nc` + 31,041 other
  = L4's 763,175; every X4 product). No files appeared or vanished.
- **Not cataloged: about 70.1 TB of `.nc`**: HYCOMvGOFS30 21.38,
  HYCOMvGOFS31 19.23, bran2020 15.60, GREP daily 12.58, cmems monthly 0.53,
  ECCOv5 0.42, cfsr932 0.35, ORAS5 0.03, prism 0.005, era5 quarantine 0.0003 TB.
- **Non-`.nc`: about 3.6 TB**, mostly ORAS5 `.tar.gz` (2.3 TiB) and
  `ocean_reanalysis/emu` (160,122 files, 1.05 TiB); also 31,041 files under
  `cmip6` and 625 `prism/bil`.
- **Split rerun** (job 358301, cmems, `CMEMS_ENSAMBLE`, ORAS5 and ECCOv5 one
  level deeper, merged with 358247 as 32 shards;
  `runs/du/merged_358247_358301/compare/`): identical totals. Per product:
  glorys12v1_monthly 409 files / 532.34 GB, glorys12v1_statics 3 / 2.38 GB,
  grep_daily 5,723 / 12,575.8 GB, `ECCOv5/Version5` 10,798 / 416.91 GB,
  `ORAS5/oras5` 135 `.nc` / 32.14 GB + 3,006 other (2,338 GiB). eccov5, oras5
  and grep_monthly still share a shard; a depth-3 split would separate them.

## Tooling

### HDF5 file locking on VAST (resolved)
With HDF5 locking on, good files report `header_error` (`ncdump`: `NetCDF: HDF
error`; `h5ls` fails) and work with `HDF5_USE_FILE_LOCKING=FALSE`. `ncinfo.py`
disables locking for its read-only opens. Do the same in any reader on the
mount.


## CMIP6 repairs

### ESGF pilot: CESM2-WACCM (2026-11-30; empties quarantined 2026-12-06)
`check_esgf --issues ... --source-id CESM2-WACCM` against the ORNL bridge:
4 datasets queried, 0 errors; 6 files `match`, the 3 empties
`size_mismatch`; version map 3 `all_empty` (to `v20190227`), 1 `single`
(piControl `Omon/wo`, `v20190320`). `plan_repairs`: 3 `redownload`, 3
`quarantine`, 1 `time_gap` report (the piControl `wo` gap is in ESGF's copy
of that version too: an upstream gap).

The 3 empties are the historical r1i1p1f1 `Ofx` fields `areacello`,
`deptho`, `volcello`. ESGF lists them (UCAR original, no replicas), but the
download returned **404** for all three, from hydra and from a laptop. Not
found elsewhere: the CEDA index returned 404, DKRZ and IPSL did not answer,
and the AWS `esgf-world` mirror returned 404. The same field from other
CESM2-WACCM experiments and members is reachable, but each file has a
different checksum, so it is not a faithful repair.

- Status: on ESGF, **no reachable copy**. The pilot moves were not planned
  or applied. Only side effect: empty dirs under
  `/proj/cmip6/tmp/staging/CMIP/NCAR/CESM2-WACCM/`.
- 2026-12-06 (decision: quarantine without a replacement): repair manifest
  `manifests/repairs/2026-12-06-cesm2-waccm-ofx.yaml` (the 3 `quarantine`
  actions of the pilot only; with its `redownload`s `plan_moves` would pair
  them and plan nothing), moves `manifests/moves/2026-12-06-cesm2-waccm-ofx.yaml`,
  3 applied, problems=0, log `runs/2026-12-06_cesm2-waccm-ofx/moves.jsonl`.
  The files are under `/proj/cmip6/tmp/quarantine/cmip6/CMIP/NCAR/CESM2-WACCM/`;
  the three `gn/1` dirs in the store are now empty (not removed).
- `download_esgf` used one URL per file (the original's when there is one).
  Replica fallback built 2026-11-30 (see SAM0-UNICON below); it would not
  have helped here, since these files have no replica.
- Next pilot: `CAS-ESM2-0` (33 empties, bare-date dirs).

### ESGF repair: CAS-ESM2-0 (2026-11-30, done)
The first repair applied to the store. `check_esgf --issues` (23 datasets,
0 errors): all 33 files in the store's CMIP `CAS-ESM2-0` (shard
`CMIP__CAS`; every one was empty) are in bare-date dirs
(`20201224`-`20201230`) whose date is an ESGF version, also the latest;
nothing missing locally. `plan_repairs`: 33 `redownload` + 33 `quarantine`
in place (same date dir, same name), 19.16 GB; one `time_overlap` report
(`va` 1pctCO2 `030101-030112` inside `030001-034912`: the same two files
are in ESGF's version, so upstream).

- Download: `download_esgf` in tmux on a login node (~7 MB/s; the Slurm
  job exited at a `pipefail` bug in the sbatch URL check, since fixed): 33
  `downloaded`, size and SHA256 verified.
- Moves: `plan_moves repairs --verify` 66 `planned`; approved 2026-11-30;
  `apply_moves --limit 2` checked by hand, then the rest: done=66,
  problems=0. Empties are in `/proj/cmip6/tmp/quarantine/cmip6/CMIP/CAS/`.
- After: `check_nc` on the shard: 33 of 33 `ok`. Catalog entries change at
  the next `whoi_cmip6` rebuild. Records: `runs/2026-11-30_esgf_cas/`
  (`download.parquet`, `moves.jsonl`, `ncinfo_post/`) on hydra,
  `manifests/repairs/2026-11-30-cas.yaml`,
  `manifests/moves/2026-11-30-cas.yaml`.
- Not touched: the 145 `CAS-ESM2-0` ScenarioMIP files.

### ESGF repair: SAM0-UNICON (2026-11-30, done)
`check_esgf --issues` (16 datasets, 0 errors): 3,492 files `match`, 44
empties `size_mismatch`; version map 4 `all_empty`, 12 `single`; 71 files
missing locally (piControl `Amon/tasmax` 63, including the 9 missing since
the 2022 list; 1pctCO2 `Omon/sos` 8). `plan_repairs`: 115 `redownload`
(2.77 GB), 44 `quarantine`, 15 `time_gap` reports. None of the 71 missing
files has an odd-named (`_YYYYMM_YYYYMM`) twin in its dir, so they are not
held under a non-standard name.

First download: all 115 failed with `ConnectionError`: the manifest URLs
all point to the original data node `dist.nmlab.snu.ac.kr`, which is
unreachable. ESGF lists replicas of every file at ORNL, ANL and DIAS. Built
the replica fallback the same day (`mirrors` in the repair manifest); to
re-run: `check_esgf` without `--compare-only` (rebuilds `esgf_files` with
`urls` from the cache, no new queries), `plan_repairs`, `download_esgf`.

Second download (replica fallback): 115 `downloaded`, size and SHA256
verified, from ORNL (53) and ANL (62); SNU was tried once and skipped.
Moves: `plan_moves repairs --verify` 159 `planned` (44 quarantine + 44
install for the empties, 71 installs of missing files); approved
2026-11-30; applied, done=159, problems=0. Read check (xarray, all files in
the dir): piControl `Amon/tasmax` 70 files, 0001-01 to 0700-12, 8,400
monthly steps; 1pctCO2 `Omon/sos` 15 files, 1850-01 to 1999-12, 1,800
steps: both complete and continuous, matching ESGF. `check_nc` on the
`CMIP__SNU` shard: 14,623 of 14,623 `ok` (includes the 44 replaced files;
the 71 new ones are not in the L4 scan, covered by the read check). Records:
`runs/2026-11-30_esgf_sam0/` on hydra, `manifests/repairs/2026-11-30-sam0.yaml`,
`manifests/moves/2026-11-30-sam0.yaml`.

### Globus transfers: G1 (2026-12-02, passed)
Setup: VAST collection `6bd93eaf-…` is a mapped collection (root `/proj`;
`/cmip6/tmp/staging` writable; folders made through Globus are owned by the
signed-in hydra account). The ORNL bridge's File records carry `globus:`
URLs: in the CAS-ESM2-0 cache (46 responses), ANL `eagle.alcf.anl.gov`
(33 files) and ORNL `esgf-node.ornl.gov` (9); paths start
`/css03_data/CMIP6/`. No `https_prefix` mapping is needed for these nodes.

G1: one file already in the store (CAS-ESM2-0 1pctCO2 `Amon/pr`
020001-035012, 237,568,336 B, repaired over HTTPS 2026-11-30), manifest
`manifests/repairs/2026-12-02-globus-g1.yaml` (`globus_trial`, no
`local_path`), into `/proj/cmip6/tmp/staging/g0`. Task
`ae0bec1b-ee81-11f1-be59-02ffe3faed53` from ANL: `SUCCEEDED`, 1 file, 0
faults. `finalize` run while the task was `ACTIVE` refused, as designed;
after it finished: `downloaded`, size and SHA256 equal to ESGF
(`e05d3ec2…f32`), the same checksum as the store copy. Not installed;
the trial copy is to be removed. Records: `runs/2026-12-02_G1/` on hydra.

### ESGF repair over Globus: EC-Earth3-CC (2026-12-02 to 2026-12-03, done)
`check_esgf --issues --source-id EC-Earth3-CC` (ORNL bridge) and
`plan_repairs`: 14,378 `redownload` (307.25 GB) + 14,378 `quarantine`
(`nc_empty+size_mismatch`), exactly the register's EC-Earth3-CC empties;
every placeholder matched a same-named file in the latest version
(`v20210525` where checked), so no `missing_local`, `corrupt_not_on_esgf` or
`version_unknown`. Repaired in place in the `1/` dirs. Manifest
`manifests/repairs/2026-12-02-ec-earth3-cc.yaml`.

G2 (historical, the one all-empty historical dataset: one file,
`fx/areacella/gr/1/areacella_fx_EC-Earth3-CC_historical_r1i1p1f1_gr.nc`,
57,555 B): Globus from ORNL (task `0d8f8e27-ee85-11f1-8fb0-0effc6…`,
`SUCCEEDED`, 0 faults); upstream mtime kept (2021-08-18); `finalize`
`downloaded` (SHA256 equals ESGF); `plan_moves repairs --verify` 2
`planned`; approved and applied, done=2, problems=0. The 0-byte placeholder
(2022-02-03, owned by another account) is in quarantine. Read check:
`areacella` in `m2`, sum 5.1006e14 m² (Earth's surface area). Records:
`runs/2026-12-02_ecearth3cc/` on hydra,
`manifests/repairs/2026-12-02-ec-earth3-cc-historical.yaml`,
`manifests/moves/2026-12-02-ec-earth3-cc-historical.yaml`.
Note: `plan_moves` reports `not_staged` if `finalize` hasn't run (files are
still `.part`).

G2b (1pctCO2 `Amon/clt`, one full all-empty dataset): 165 files, 0.89 GB,
two Globus tasks (ORNL and ANL; one task 71 files, 382.9 MB at 34.8 MB/s).
`finalize` 165 `downloaded` in 6.2 s (~145 MB/s hashing on the login node).
Installed (330 moves: 165 quarantine + 165 install). Read check: 1,980
monthly steps 1850-01 to 2014-12, `clt` in `%`, first-month global mean
67.2. Manifest `manifests/repairs/2026-12-02-ec-earth3-cc-1pct-clt.yaml`.

Estimate for the rest (~306 GB, ~14,200 files): transfer ~1.5-2.5 h (two
source nodes in parallel; small files, so likely an upper bound),
`finalize` and `plan_moves --verify` ~35-40 min each (Slurm). Over HTTPS
the same batch would take days.

G3 (the rest, 2026-12-03): manifest
`manifests/repairs/2026-12-02-ec-earth3-cc-g3.yaml`, made from the full one
by keeping only actions whose store file was still 0 bytes (14,212
`redownload` + 14,212 `quarantine`), so G2 and G2b files were not sent
again. Globus from ORNL and ANL; `finalize` and `plan_moves --verify` on
Slurm (`plan_moves` prints nothing until it ends: ~40 min of silent
hashing). 28,424 moves applied, problems=0; afterwards none of the 14,378
EC-Earth3-CC placeholders is still empty. Rescan of the EC-Earth3-CC dirs
plus `check_nc`: 99,666 `.nc`, all `ok` (`runs/2026-12-02_ecearth3cc/
{scan_post,ncinfo_post}`). `whoi_cmip6` rebuilt with
`NCINFO=<L4 ncinfo>:<ncinfo_post>`, every check passed, promoted: 31,058 ->
31,123 datasets.
Note: the G3 `apply_moves` runs were logged to
`runs/2026-11-30_esgf/moves.jsonl` (`R` still pointed at the old run in
that shell); the G3 lines are copied to
`runs/2026-12-02_ecearth3cc/moves_g3.jsonl`, the log to use for any
rollback. Set `R` on the same line as the command.

### Zero-byte files: 14,462 (14,455 repaired; 7 open)
2.0% of 732,134 files are 0 bytes (`nc_status = empty`): `EC-Earth3-CC` 14,378,
`SAM0-UNICON` 44, `CAS-ESM2-0` 33, `KACE-1-0-G` 4, `CESM2-WACCM` 3.
`EC-Earth3-CC` empties are single-year monthly files in `1pctCO2` (7,427 of
16,176) and `abrupt-4xCO2` (6,950 of 16,176), plus 1 in `historical`;
`piControl` and `amip` are fine. All are dated 2022-02-03 (12,652) or
2022-02-04 (1,726), as are the `CAS-ESM2-0`/`SAM0-UNICON` samples checked: one
bulk event (failed copy or restore?). Other groups not checked.

- `find_gaps` reads filenames only, so empty files count as present and hide
  real gaps.
- The catalog lists 14,458 as `excluded`; the 4 `KACE-1-0-G` empties are
  `path_filename_mismatch` (see label mismatches). Build the worklist from
  `ncinfo` (`nc_status = empty`), not from the catalog's invalid list.

Status (2026-12-03): 14,455 re-fetched from ESGF and replaced in place
(`CAS-ESM2-0` 33, `SAM0-UNICON` 44, `EC-Earth3-CC` 14,378; sections above).
Open: `CESM2-WACCM` 3 (no reachable copy; leave or quarantine) and
`KACE-1-0-G` 4 (after the label decision).

### Changes since the 2022 list
- **SAM0-UNICON piControl `Amon/tasmax`: 9 files gone** (fixed 2026-11-30):
  `…_054101-055012.nc` to `…_062101-063012.nc` are in the 2022 list; the dir
  started at 063101. Re-fetched from ESGF with the SAM0-UNICON repair (63
  missing `tasmax` files in all; see "ESGF repair: SAM0-UNICON").
- **Only in the scan** (report-only): +651 `.nc` net (660 only in the scan, 9
  only in the list). 73 are the `CAS-ESM2-0` (33) and `SAM0-UNICON` (40)
  empties; `FGOALS-g3` (8) and `ScenarioMIP/CAS-ESM2-0` (1) are non-empty and
  `ok`.


## Non-CMIP6

### Non-CMIP6 catalogs (built 2026-11-20)
Generic builder (`catalog/generic.py`) from the X4 ncinfo, built and checked
on hydra (`build_catalog.sbatch` with `INCLUDE_DISABLED=1`, then
`check_catalog.py --sample-datasets 10 --products manifests/catalogs.yaml`),
promoted to `catalog/live` and enabled. For every product, catalog + invalid
equals the X4 `.nc` count, and the only invalid reasons are damaged
(`nc_status`) or a manifest `exclude`.

| Catalog | Files | Datasets | Invalid | X4 `.nc` | Invalid are |
|---|---:|---:|---:|---:|---|
| `glorys12v1_statics` | 3 | 3 | 0 | 3 | |
| `glorys12v1_monthly` | 373 | 1 | 36 | 409 | `_(1).nc` copies |
| `grep_monthly` | 27 | 1 | 0 | 27 of ORAS5's 135 | |
| `grep_daily` | 5,711 | 1 | 12 | 5,723 | truncated |
| `bran2020` | 64,639 | 14 | 3 | 64,642 | wrong-time files |
| `hycom_gofs30` | 9,367 | 3 | 16 | 9,383 | 15 empty, the `1999/1992/` stray copy |
| `hycom_gofs31` | 20,937 | 4 | 371 | 21,308 | 363 GOFS 3.0 copies, 8 damaged |
| `eccov5` | 10,796 | 7 | 2 | 10,798 | truncated `THETA_1992.nc`, its nested copy |
| **Total** | **111,853** | **34** | **440** | | |

- Opening datasets: `check_catalog.py` opened sampled datasets in every
  catalog, and all 14 BRAN2020 datasets in a Slurm array. HYCOM needs
  `drop_variables: [tau]` and ECCOv5 needs `decode_times: false`
  (`open_kwargs` in `catalogs.yaml`; upstream file issues, see HYCOM and
  ECCOv5). `check_catalog.py --products` applies them, and the site dataset
  pages print them for users.
- Regression: `glorys12v1` and `soda3122` rebuilt with the new code are
  identical to `live`.
- Tooling added for these (2026-11-18 to 20): manifest `exclude` (to the
  invalid list with a reason), `time_dim`, `start`/`end` path rules for
  `time_range`, `open_kwargs`, repeated `--ncinfo`, `--include-disabled`,
  and a build error when one `master_id` spans two directories (it found
  the HYCOM and ECCOv5 strays below).
- PRISM was tried and stays listed (see PRISM).

### X4 inventory (scan, 2026-11-14)
`summarize_other.py --depth era5=3 --depth cmems=2`. `.nc` files and TB
(decimal); "other" is non-`.nc`.

| Product (dir) | `.nc` | other | TB | Note |
|---|---:|---:|---:|---|
| `era5/reanalysis/single-levels/1hr` | 376,656 | 1 | 9.726 | |
| `era5/reanalysis/single-levels/3hr` | 3,568 | 1 | 0.213 | 1 deg short-name dirs |
| `era5/reanalysis/single-levels/6hr` | 13,200 | 1 | 1.601 | |
| `era5/reanalysis/single-levels/daily` | 24 | 0 | 0.002 | |
| `era5/reanalysis/single-levels/monthly-means` | 1,834 | 40 | 0.019 | other: `.lck` etc. |
| `era5/reanalysis/pressure-levels/3hr` | 507 | 0 | 1.786 | `uvq`, 1 deg |
| `era5/reanalysis/pressure-levels/6hr` | 80,559 | 0 | 11.492 | |
| `era5/reanalysis/pressure-levels/monthly-means` | 235 | 6 | 0.083 | |
| **ERA5 total** | **476,583** | | **24.92** | |
| `era5/quarantine_2022_*` | 28 | 0 | 0.0003 | not cataloged |
| `ocean_reanalysis/glorys12v1` | 11,681 | 2 | 19.373 | = every day 1993-01-01 to 2024's 359th |
| `cmems/.../global-reanalysis-phy-001-030-monthly` | 409 | 1 | 0.532 | = 373 months + 36 `_(1).nc` |
| `cmems/.../global-reanalysis-phy-001-030-statics` | 3 | 0 | 0.002 | |
| `ocean_reanalysis/CMEMS_ENSAMBLE` (GREP daily) | 5,723 | 0 | 12.576 | |
| `ocean_reanalysis/bran2020` | 64,642 | 4 | 15.602 | |
| `ocean_reanalysis/sodav3122` | 5,586 | 1 | 6.470 | = 2,774 + 38 + 2,774 |
| `ocean_reanalysis/HYCOMvGOFS30` | 9,383 | 10 | 21.377 | |
| `ocean_reanalysis/HYCOMvGOFS31` | 21,308 | 4 | 19.233 | |
| `ocean_reanalysis/ECCOv5` | 10,798 | 12 | 0.417 | 1 truncated |
| `ocean_reanalysis/ORAS5` (incl. GREP monthly) | 135 | 3,009 | 2.511 | mostly `.tar.gz` |
| `ocean_reanalysis/cfsr932` | 8,454 | 55 | 0.354 | |
| `ocean_reanalysis/emu` | 0 | 160,122 | 1.129 | software install |
| `prism/netcdf` | 13 | 0 | 0.005 | |
| `prism/bil` | 0 | 625 | 0.003 | source zips |

About 124.5 TB in 4 trees. Owners (uid, file counts):
`runs/2026-11-14_X4/inventory/owners.parquet`; most products have one or two
uids, ECCOv5, ORAS5 and cfsr932 several. `duplicates.parquet`: 458 file names in
more than one product (933 rows), no hard links: 364 HYCOM GOFS 3.0 names also
in GOFS31 (see HYCOM), 66 ERA5 names reused across frequency/level dirs with
different content (not duplicates), the 28 ERA5 quarantine names (expected),
and two unrelated `README`s (`bran2020`, `emu`).

### X4 check_nc: 36 damaged files (2026-11-14; HYCOM and ECCOv5 repaired 2026-12-07)
All 614,746 `.nc` read: 614,710 `ok`, 17 `truncated` (HDF5 end-of-file address
past the file size), 19 `empty`. **None in ERA5, GLORYS, BRAN2020, SODA or
PRISM.** List: `nc_status != "ok"` in `runs/2026-11-14_X4/ncinfo_*`.

| Product | Damaged | Files |
|---|---:|---|
| GREP daily (`CMEMS_ENSAMBLE/daily`) | 12 truncated of 5,723 | `grepv2_daily_` 19931122, 19950103, 19950201, 19990626, 20020506, 20061107, 20061201, 20070605, 20070824, 20100103, 20110502, 20110601 (1-98% present; full size ~2.2 GB) |
| HYCOM GOFS 3.0 `analysis/` | 15 empty | `hycom_GLBu0.08_201308{01..15}_t00.nc` |
| HYCOM GOFS 3.1 (NW Atlantic) | 4 truncated | `2001/..._20011008`, `2007/..._20070511`, `2007/..._20071015`, `2008/..._20080120` (`hycom_GLBv0.08_53x_*_t00.nc`) |
| HYCOM GOFS 3.1 `global/2003` | 4 empty | `hycom_GLBv0.08_532_2003{0515,0525,0527,0529}12_t000.nc` |
| ECCOv5 | 1 truncated | `nctiles_monthly/THETA/THETA_1992.nc` |

Catalogs leave all 36 out (invalid). Proposal: re-fetch from the source
(CMEMS, HYCOM, ECCO) through the repair plan; damaged files stay until replaced.

### Header gap check
`find_gaps.py --ncinfo` per tree (dataset = dir with year dirs folded to `*`,
plus data variables; `ok` files only). Datasets: era5 138 ok, 8 overlap, 4 gap,
1 duplicate; ocean_reanalysis 27 ok, 14 gap, 5 bad_time_label, 1 duplicate;
cmems 3 fixed (statics), 1 duplicate; prism 1 fixed. The first run split three
ocean products and GLORYS monthly in two by variable order (false 2021-06 ->
2023-12 gap); generic `variable_id` and the gap grouping now sort variables
(re-run 2026-11-15). Findings are under each product below.

### ORAS5 (as of 2026-11-14; extracted and catalogued 2026-12-10, `manifests/repairs/2026-12-10-oras5.md`)
Real ORAS5 is `oras5/{ORCA025,r1x1}/<var>/opa0-4/` as yearly `.tar.gz`, with a
few extracted `.nc` (e.g. `votemper/opa0`, `sossheig/opa0`,
`r1x1/sosaline/opa0`). Some member dirs are short (`vozocrte/opa2`: 3
archives; `ORCA025/vomecrtn` has no `opa0`). Decide: extract (where?) or leave
as archives and list without a catalog.

### PRISM (decided 2026-11-18: listed, not cataloged)
`prism/netcdf/monthly`: 13 decadal files, `ppt_monthly_1895-1899.nc` to
`..._2010-2019.nc`, all `ok`. No time coordinate (dims `t, y, x` with
`year(t)`, `month(t)`, `latitude(y)`, `longitude(x)`), so the gap check says
`fixed` and the catalog takes `frequency: mon` from a rule. Global attributes
name a WHOI contact and the converter (`aekholm-utils`).
`prism/bil/monthly/ppt/<year>/` covers the same 1895-2019: `stable_4kmM2`
annual zips early, `provisional_4kmM3` monthly zips for 2019. So the NetCDF
mixes PRISM versions; the catalog uses version `1` until that is sorted out.
Catalog trial (local, X1 ncinfo, 2026-11-18): 13 files, 1 dataset, decade
time ranges from the file names, join dim `t`; `check_catalog.py` fails
`to_dataset_dict`: intake-esm orders files with `combine_by_coords`, and no
PRISM dimension has a coordinate. Decide: keep it listed (users open the 13
files with `xr.open_mfdataset(..., combine="nested", concat_dim="t")`), or
add a `preprocess` that builds `t` from `year`/`month` (as `normalize_cds`
does for ERA5). Decision (2026-11-18): keep it listed; the reason and the
open recipe are in its `caveats` on the Other holdings page.

### ERA5 runs and decisions

**Proposed deletions** (decided 2026-12-04; **dropped 2026-12-11** after a
PI review: the 1 deg and 6hr data are kept, except 6hr soil water and the
1 deg `Z` on 3 levels; see `docs/era5-plan.md`, "Variable changes"). Stop updating
the 1 deg and 6-hourly data and delete it from the store. Updates to
`pressure-levels/6hr` were dropped from `products/era5.yaml` (no `cds` block);
the other sets were already frozen. Sizes from the X4 scan:

| Dir | Contents | `.nc` | TB |
|---|---|---:|---:|
| `single-levels/3hr` | 1 deg, 7 dirs, 1979-2021 | 3,568 | 0.213 |
| `single-levels/6hr` | 0.25 deg, 25 variables, 1979-2022 | 13,200 | 1.601 |
| `pressure-levels/3hr` | 1 deg `uvq`, 37 levels, 1979-2021 | 507 | 1.786 |
| `pressure-levels/6hr` | 0.25 deg, 5 variables, 37 levels, 1979-2022-10; 1 deg `Z` | 80,559 | 11.492 |
| **Total** | | **97,834** | **15.092** |

After deletion the only pressure-level ERA5 left is the monthly means. The
groups stay in the manifest and catalog until the files are removed, then are
dropped (and the `catalogs.yaml` caveats on 1 deg dirs and 6hr soil water).
Deletion goes through plan, approve, apply like any move. Moot once done: the
6hr `volumetric_soil_water_layer_4` 1998-11 re-fetch, and the provenance part
of owner question 2.

**ERA5T on the store** (open; found 2026-11-19 with `plan_product.py
--check-expver` on the mount, read-only). New-CDS files carry an `expver`
per time step: `0001` final ERA5, `0005` ERA5T (preliminary; the CDS
overwrites it with final 2-3 months later, and the two can differ). Files
fetched soon after the month hold ERA5T that was never replaced:
- all 44 monthly-means files for 2025 (39 single-level, 5 pressure-level;
  fetched 2026-01-22): November and December are `0005`;
- `1hr/2m_temperature` 2025-12-01 to 2025-12-31 (fetched 2026-02-07) are
  `0005`; September to November are `0001`. The other six 1hr variables
  held to 2025 are probably the same (audit not run on them yet).

Decision (2026-11-18): `era5/reanalysis` holds final ERA5 only; updates
reject `0005`. The files above are replaced through the reviewed replace
path (`docs/audit-runbook.md`, "Updating ERA5", ladder L2). If users want
ERA5T, it gets its own product and catalog (`era5t`), never mixed in.

Draft question for PIs (not sent):

> The WHOI ERA5 holdings will be updated monthly with final ERA5, about
> three months behind real time. ECMWF also publishes a preliminary version
> (ERA5T) about five days behind, which it replaces with final ERA5 two to
> three months later. The two usually agree closely but have differed
> (September to December 2021 globally, July to November 2024 over the
> Alps), and ERA5T has been republished after errors (January 2025). Would
> you use ERA5T if we kept it as a separate collection (`era5t`, the last
> few months only, files replaced or removed as final ERA5 arrives)? The
> main ERA5 collection stays final-only either way, so code and results
> based on it would not change under you.

**ERA5T audit, L2 (2026-12-04)**, jobs 456127 (monthly, 9 s) and 456128 (1hr,
2 min 21 s); run dir `/proj/cmip6/updates/era5/2026-12-04_L2-audit/`.
- 1hr, the 7 variables, 2023-2025: 7,455 `present_ok`, 217
  `present_preliminary` (all of December 2025), as expected.
- Monthly 2022-2025: 3 `present_incomplete` (pressure-level 2022) and the 44
  expected 2025 `present_preliminary`, plus **11 not expected**: the 2022
  files of the 11 wave variables (`mean_wave_period`,
  `significant_height_of_*`, ...). These are old-CDS files (0.5 deg,
  720 x 361, dim `time`, fetched 2023-01-14) with an `expver` dimension
  (1, 5), so they hold ERA5T for late 2022. They are in `fetch-mon.yaml`;
  replacing them gives new-CDS format for 2022 (as for the other 2022
  monthly files). No `missing`, nothing unreadable.
- Compute nodes reach CDS (`srun curl`, HTTP 200).
- Set-aside list (1c'): `setaside.txt`, 23 files, 246.7 GB.

**Pilot, L0/L1 (2026-12-04)**, run dir `updates/era5/2026-12-04_L1-pilot/`.
CDS needed the dataset licences accepted (403 "required licences not
accepted" until then). 1hr `2m_temperature` 2026-01-01: 69 s, 36 MB; monthly
`2m_temperature` 2026 (Jan-Sep): 43 s, 12 MB. Both `expver` `0001`; names,
units, grid, `valid_time`, CF-1.7 match the store neighbors. Installed
(approved BL 2026-12-04). About 1 min per request; batch 3 (~28k requests,
4 workers) estimated ~5 days on CDS if the rate holds.

**Repair downloads, L2 (2026-12-04)**, run dir `updates/era5/2026-12-04_L2-audit/`.
Jobs 456149/456150 (40 and 61 min for 47 + 217 files, ~14 GB): 3 good files
marked `content_bad` ("NetCDF: HDF error" in the reference compare). Cause:
`--workers 4` ran the NetCDF content checks in parallel threads, and
netCDF/HDF5 is not thread-safe; the files pass when checked alone. Fixed in
`download.py` (checks run one at a time; test in `test_cds.py`). Reruns
456187/456188: all 47 monthly files ok. 1hr
`10m_v_component_of_wind` 2025-12-18 fails every time: CDS answers from a
result cached 2026-06-13 whose object-store URL returns `AccessDenied`
(0 bytes). Replacement plans: 94 moves (monthly) and 432 (1hr) planned, 1
`not_staged`; apply dry runs show no problems. Applied (approved BL
2026-12-04): 94 + 432 moves, quarantine `20261204T165744Z`. The stuck file
came on a retry with the hours listed in reverse order (`fetch-1hr-retry2.yaml`;
a new request, so CDS made a fresh result): passed the check, replace plan
`moves-replace-1hr-retry.yaml`, applied (approved BL 2026-12-04).
Gate (`updates/era5/2026-12-04_L2-gate/`): monthly 165 `present_ok`, 11
`present_preliminary` (the deferred 2022 wave files); 1hr all `present_ok`
(2025-12-18 rechecked after the retry). Catalog rebuilt in the run dir: 117
datasets (= live), 476,562 files; all checks pass except `data_vars` (ERA5
data loads as coordinates, pre-existing; `docs/todo.md`).

**2022 wave monthly means (2026-12-07)**, run dir `updates/era5/2026-12-07_L2-wave2022/`:
the 11 files left out of the L2 repair (`fetch.yaml`, from
`fetch-mon.full.yaml`). Job 456962, 14 min, all 11 passed. Their old-CDS
layout (an `expver` dimension (1, 5), packed shorts, hours since 1900) needed
a check change: the grid skips the `expver` dim, steps are compared as dates,
and packed values within one packing step. Checked by hand for
`significant_height_of_combined_wind_waves_and_swell`: Jan-Sep (final in the old
file) and Oct-Dec (ERA5T in the old file) all equal the new final data to
within 5.3e-05 m (half the packing step). Replace plan `moves-replace.yaml`:
11 quarantine + 11 install (quarantine `20261204T165744Z`), applied (approved BL
2026-12-07). Catalog rebuilt in the run dir (job 456969): 485,340 files, checks
OK except `data_vars`.

**Backfill batch 1, L3 (2026-12-04)**, run dir `updates/era5/2026-12-04_L3-b1-monthly/`:
monthly means 2026-01..09, both groups, 43 files (2.6 GB), all passed;
installed (approved BL). Catalog built in the run dir (476,605 files).

**Backfill batch 3, L3 (from 2026-12-07)**: 1hr 2022-11..2025, about 29,200
files (~650 GB) in four runs (`updates/era5/2026-12-07_L3-b3-1hr-<year>/`).
Day requests were slow: about 130 files/h for one run, even for the 7 MB
wave files, so CDS queue time, not transfer, sets the pace. Four runs at once
(16 requests) gave only about 75 files/h in total: CDS seems to limit the
requests it runs per user. Month requests (`download_product.py
--month-requests`: one request per variable and month, split into the daily
files on hydra, each checked as before): pilot `2026-12-07_month-pilot`,
2m_temperature 2026-03, one request, 22 min (while 16 day requests of ours
were queued), 31 files. Against the batch 2 daily downloads of the same days:
data bit-identical, variable and global attributes equal (but `history`),
compression equal; chunking differed (`[24,121,240]` from the month file vs
`[12,361,720]`), so the split now uses the netCDF default chunks, which equal
CDS's daily files (also `[12,181,360]` on the wave grid). Runs resubmitted
with month requests the same day, 2 workers each.

**Backfill batch 2, L3 (2026-12-04 to 12-07)**, run dir
`updates/era5/2026-12-04_L3-b2-1hr/`: 1hr 2026-01..09, 32 variables
(geopotential frozen), 8,735 files, 210 GB. Jobs 456338, 456339 (1-day
limit each) and 456340, about 170-180 files/h at 4 workers. 1,638 files
were rejected as `content_bad`: the six vertical-integral flux variables.
Old-CDS files name them by GRIB code (`p71.162`), the new CDS by short name
(`viwve`, with `GRIB_paramId` 162071). The check now matches the exact
parameter id (`cds._ref_name`); units, grid and levels are still compared.
3 files failed with CDS `AccessDenied` (0 bytes) on two tries. Fix job 456952
(`fetch-fix.yaml`, `download_product.py --recheck-bad`, 2 min): all 1,638
re-checked files passed, and the 3 came on a request with the hours reversed.
Install plan regenerated: 8,735 `planned` (the first plan, 7,094 moves, kept as
`moves-add.first.yaml`).

**ERA5T pilot, T2 (2026-12-11)** (`docs/archive/era5t-plan.md`), run dir
`updates/era5t/2026-12-11_T2-pilot/`, staging
`tmp/staging/era5t/2026-12-11_T2-pilot-2/`. `/proj/cmip6/data/era5t`
created by the maintainer's account (`blongworth:sg-cmip6-mgr`, 755).
- Planning showed two gaps, both fixed (commit `d94f425`). The empty era5t
  tree had no reference file, so units, grid and levels went unchecked: now
  `--reference-product manifests/products/era5.yaml`. A `--window` override
  set the edge: now taken from the rolling window.
- The first download made no CDS request. The merra2 opendap change
  (`caa3df1`) had dropped the `cdsapi_fetcher` setup from
  `download_product.py`, which broke every CDS `--execute` (ERA5 too) on
  `main`. Restored, with a test (commit `de39c58`).
- Downloads: 1hr `2m_temperature` 2026-12-01 (36 MB, 7 s) and monthly mean
  2026-11 (1.4 MB, 4 s), both `downloaded`. Headers against the ERA5
  neighbors (2026-09-30 day file, 2026 year file): same variable, units,
  grid (721 x 1440, 90..-90, 0..359.75), dtype, zlib/shuffle level 1, time
  units, CF-1.7. `expver` `0005` on every step. The monthly file is chunked
  `[1, 721, 1440]` (CDS's choice for one step).
- Install plans `moves-add.yaml` (1hr) and `moves-add-mon.yaml` (monthly):
  1 `planned` each. Approved and applied (BL 2026-12-11); both files on the
  store under `data/era5t`. T2 gate passed.

**ERA5T fill, T3 (2026-12-11 to 2026-12-17)**, run dir
`updates/era5t/2026-12-11_T3-fill/` (`STAMP=2026-12-11_T3-fill`,
`--month-requests`). Window 2026-10-01..2026-12-05: 2,111 1hr day files
(32 variables), 77 + 10 monthly-means month files (2026-10, 2026-11); the 2
pilot files were already on the store.
- Four jobs: 460516, 462038, 462109 hit the 12 h limit (resumed with the same
  STAMP, staged files reused); 463358 finished the downloads (exit 1 only
  from the freshness check, nothing installed yet). Slow because the
  ERA5 backfill jobs (4 running, ~16 requests) shared the CDS account;
  single-level monthly means waited hours in the CDS queue.
- 4 files `content_bad` on the first run: the accumulated variables
  (`evaporation`, `surface_latent_heat_flux`, `top_net_thermal_radiation`,
  `total_precipitation`) on 2026-10-01 hold expver 0001 at 00:00 (it
  accumulates the last final hour) and 0005 after. `cds.expver_ok` now accepts
  a mix of accepted values (rolling products only in effect; final ERA5
  accepts one value). Rechecked from staging with `--recheck-bad`: passed.
- `moves-add.yaml` 2,198 installs (checked: all sources present, no
  destination existed, all under `data/era5t`). Approved BL 2026-12-17,
  applied (`moves-add.jsonl`): done=2198, problems=0. Store: 2,200 files,
  52 GB.
- Catalog (job 464111): `whoi_era5t` 2,200 files, 76 datasets (32 1hr, 39 +
  5 monthly), 0 invalid; `check_catalog` all PASS. In the run dir
  `catalog/`; not promoted (first promotion is the maintainer's).
- Install directories came out `blongworth:domain_users` (the era5t root
  has no setgid); see `todo.md`.

**CDS rename: evaporation -> total_evaporation (2026-12-15).** From
2026-12-15 every CDS response warned: "Evaporation" is now "Total
evaporation", API value `total_evaporation`; the data are unchanged;
requests with the old value `evaporation` will fail. Seen in the
`update_era5t` T3 job logs. Fix: `source.request_names` in the product
manifest (`evaporation: total_evaporation` in `era5.yaml` and `era5t.yaml`);
only the CDS request changes, store paths, catalog `variable_id` and the
name in the files (`e`) stay. The ERA5 1hr/monthly backfill plans of
2026-12-11 have no `evaporation` items, so nothing running is affected.
Open: confirm on the first new fetch that the file still holds `e`
(`check_fetched` reports `content_bad` if not).


### HYCOM repair and build

- **Repair 2026-12-07** (`manifests/repairs/2026-12-07-hycom.{yaml,md}`,
  moves `manifests/moves/2026-12-07-hycom.yaml`, log
  `runs/2026-12-07_hycom/moves.jsonl`): 22 of the 23 damaged files replaced,
  originals and the `1999/1992/` stray quarantined (45 moves, problems=0).
  Sources: the 4 `global/2003` empties are raw files from
  `data.hycom.org/datasets/GLBv0.08/expt_53.X/data/2003/` (4,827,801,984 B);
  the 4 truncated NW Atlantic files and 14 `analysis/` empties were re-cut
  with THREDDS NCSS (`GLBv0.08/expt_53.X/data/<year>`, `GLBu0.08/expt_90.9`).
  Re-cuts of good files (2001-10-09, 2013-08-16) matched the store copies
  exactly (only the `History` translation date differs). Every download
  passed a deep read and its expected time (`content_check`, `expect_time`).
  **NCSS returns the nearest time** when the requested one is missing, with
  no error: `analysis/` 2013-08-02 is not on the expt_90.9 axis, so its
  empty file stays (no source); the 44 `analysis/` files whose time is the
  previous day's may be the same effect in the original downloads.
  Downloads: compute nodes got 0.5-2 MB/s from data.hycom.org (login node
  7 MB/s); NCSS takes minutes per subset before sending (read timeout 1800 s).
  Catalogs rebuilt with the post-repair ncinfo (`runs/2026-12-07_hycom/`);
  every check passes except `data_vars` (multi-variable, known). Promoted
  2026-12-07: `whoi_hycom_gofs30` 9,367 -> 9,381 files (invalid 16 -> 1,
  2013-08-02), `whoi_hycom_gofs31` 20,937 -> 20,945 (invalid 371 -> 363, the
  GOFS 3.0 copies in `global/1994`); dataset counts unchanged (3, 4).
- HPC build 2026-11-20: counts match X4 for both. `to_dataset_dict` fails
  for the GOFS 3.0 year-dir dataset (`Unable to parse date string
  'analysis'`: the `tau` variable's units are `hours since analysis`) and
  GOFS 3.1 `global/` (cause not reported; same file format, so probably
  the same). Fix: `open_kwargs: {drop_variables: [tau]}` for both products
  (users pass it as `xarray_open_kwargs`); with it, both catalogs pass
  `check_catalog.py` (HPC 2026-11-20).
  **Upstream, not local** (checked 2026-11-20): the files are NAVO's own
  (`institution: Naval Oceanographic Office`, `history: archv2ncdf3z`) and
  `tau` carries a NAVO variable code; NOAA ERDDAP lists HYCOM `tau` as
  "hours since analysis", and the oceanspy project hit the same xarray
  error and drops `tau`. The GOFS 3.1 NW Atlantic files were cut from
  HYCOM's THREDDS server (Netcdf-Java CFGridWriter2, 2021) and have no `tau`.


### ECCOv5 (as of 2026-11-20)

- **`Version5/Alpha/nctiles_monthly/THETA/THETA_1992.nc` is truncated**:
  366,788,608 B of the 2,274,498,300 B its HDF5 superblock gives (16%). The
  other `THETA_*.nc` are exactly 2,274,498,300 B, dated 2020-10-06; this one is
  dated 2021-06-16, so a later copy or download stopped. The other 10,797
  files are `ok`. Proposal: re-fetch from ECCO; ask the owner (question 8).
- `latlon_daily/SSH.nc`, `latlon_monthly/{SALT,THETA,UVEL,VVEL}.nc`:
  `bad_time_label`, time values 0.5 / 1.0 with no `since` units. These
  `.nc` names are **directories** of one-step files (`SSH_19920101.nc`,
  9,497 daily; `THETA_199201.nc`, 312 monthly per variable; checked on the
  mount 2026-11-18), which is where most of the 10,798 files are. The
  catalog rules date them from the file names. Open: if the files share
  one time value, intake-esm cannot order them; check on HPC with
  `check_catalog.py`. Result (HPC 2026-11-20; headers read on the mount):
  `TIME` is `months since 1992-01-01` with no calendar in every lat-lon
  file, which xarray refuses to decode (`'months since' units only allowed
  for '360_day' calendar`). Values are distinct and increasing (monthly 1
  to 312; daily SSH 0.5 to 9496.5, which are days under month units). With
  `decode_times=False` the files join on the raw values:
  `open_kwargs: {decode_times: false}` (the nctiles then stay undecoded
  too); with it, the catalog passes `check_catalog.py` (HPC 2026-11-20). Origin not confirmed (2026-11-20): no public upstream description of
  the V5 Alpha latlon files was found (ECCO Drive needs an Earthdata login).
  Likely upstream: the files carry no WHOI history, only `description: ECCO
  LLC270 monthly average`, and have the same owner and 2021 dates as the
  nctiles download; an ecco-support thread (May 2026) names `latlon_monthly`
  as an upstream V5 Alpha folder. To settle: compare one file's listing and
  checksum on ECCO Drive, or ask ecco-support.
- **A complete `THETA_1992.nc` exists**, nested at
  `nctiles_monthly/THETA/Version5/Alpha/nctiles_monthly/THETA/THETA_1992.nc`
  (2,274,498,300 B, 2021-06-17, uid 100747, `nc_status` ok; found by the
  catalog build's directory check, 2026-11-20). The catalog excludes it, so
  the THETA nctiles dataset lacks 1992 for now. Proposal (repair plan, needs
  approval): sha256 it, quarantine the truncated file, and move the complete
  copy into its place; no re-fetch needed.
- `nctiles_monthly/{SALT,THETA}/`: yearly files on the LLC270 grid (13
  tiles of 270 x 270, 50 levels). `SALT.1` and `THETA.1` beside them are
  small non-NetCDF files (about 20 KB, 2021-06-16), not dirs.
- It's an alpha release. Is there a better version to download? Checked
  2026-11-18 (web): no final Version 5 has been published; the LLC270
  physics run is still only under ECCO Drive `Version5/Alpha` (1992 to
  about 2017-2018). The released products are Version 4: V4r4 on PO.DAAC
  (1992-2017, llc90 and 0.5 deg lat-lon, daily and monthly) and V4r5
  (same grids; AWS-cloud-only as of October 2025). Both are coarser (llc90,
  about 1 deg) than V5 Alpha (LLC270, about 1/3 deg), so they would be an
  additional product, not a replacement. Decision: catalog V5 Alpha as is,
  labeled alpha.


## Level log

| Level | Scope | Files | `nc_status` | Notes |
|---|---|---|---|---|
| L1 | CESM2 historical r1i1p1f1 Amon tas | 1 `.nc` | ok | locking bug found |
| L2 | `CMIP/NCAR/CESM2` | 5,166 `.nc` | all ok | count equals old list; 19.8 files/s; peak RSS 213 MB |
| L3 | `PMIP`, `CFMIP` | 3,227 `.nc` | all ok | counts equal old list; 25.6 files/s (PMIP); 0 attribute mismatches |
| L4 scan | `CMIP6` root, 41-43 shards | 732,134 `.nc` | see below | 763,175 entries, 162 TB, 31,072 datasets; 729,910 `ok`, 2,216 `bad_filename`, 8 `path_filename_mismatch`; +651 `.nc` vs 2022 list |
| L4 check_nc | same | 732,134 `.nc` | 717,672 ok, 14,462 empty | 7 `attr_mismatch`; calendars incl. `julian` (3,728) and `360_day` (12,869); gaps (filename-only): 27,546 ok, 3,137 fixed, 370 overlap, 106 gap |
| L4 catalog | full `build_catalog.sbatch` | 715,452 files, 31,031 datasets, 161.3 TB | n/a | 16,682 invalid (14,458 excluded, 2,216 `bad_filename`, 8 `path_filename_mismatch`); crawl 306-415 s on 8 cpus; `whoi_20crv3` 10 datasets; `check_catalog` passes with synchronous dask and `use_cftime=True` |
| X1 | `prism/netcdf/monthly`; `era5/.../monthly-means/2m_temperature` (laptop, mount) | 13 + 47 `.nc` | all ok (`--deep`) | counts and bytes equal `ls -l` (5,235,175,036 B; 693,964,995 B incl. 1 `.lck`); 1.5 and 0.8 files/s over SMB; ERA5 gaps `ok` 1979-01 to 2025-12 across `time`/`valid_time`; PRISM `fixed` |
| X2 | `ocean_reanalysis/bran2020`, one Slurm task each (hydra, 4G) | 64,642 `.nc` | all ok | scan 28 s (~2,300 files/s), MaxRSS 380 MB; check_nc 37:48 (28.5 files/s); sacct MaxRSS 4.19 GB is page cache (`/usr/bin/time -v` on 5,000 files: 147 MB), 4G is enough |
| X3 | `era5/{quarantine_*,download-scripts,_root_files}` (laptop: stat scans, quarantine headers + sha256); `ocean_reanalysis/{emu,cfsr932,ECCOv5,ORAS5}`, `prism/bil` (hydra, one task each) | 28 + 19,387 `.nc` | 19,386 ok, 1 truncated | quarantine reason found; 0 scan errors; entries / TB: emu 198,731 / 1.129, ORAS5 3,144 / 2.511, ECCOv5 10,810 / 0.417, cfsr932 8,509 / 0.354, bil 625 / 0.003; truncated: `THETA_1992.nc` |
| X4 scan | `era5`, `ocean_reanalysis`, `cmems`, `prism` (hydra arrays; era5 split by product) | 614,746 `.nc`, ~124.5 TB | 614,710 ok, 17 truncated, 19 empty | see X4 inventory, damaged files and header gap check |
| DU | `/proj/cmip6/data`, 26 shards (`du_shard.sh`, job 358247, %16) | 1,346,890 `.nc` + 194,947 other | n/a | 266,870.6 GiB apparent; catalog vs disk differences equal the invalid lists; split rerun 358301 identical |
| X catalogs | 8 generic products (hydra, one Slurm task each; BRAN2020 open check as an array), 2026-11-20 | 111,853 cataloged + 440 invalid | n/a | 34 datasets; counts equal X4; builds 4-7 s each; see "Non-CMIP6 catalogs"; `glorys12v1`, `soda3122` rebuilds identical to `live` |
| G1 | Globus, one ESGF file from ANL into `staging/g0` (hydra login node), 2026-12-02 | 1 `.nc`, 0.24 GB | n/a | `downloaded`; SHA256 equals ESGF and the store copy; see "Globus transfers: G1" |
| G2 | Globus, EC-Earth3-CC historical (1 all-empty dataset) from ORNL, through approved install, 2026-12-02 | 1 `.nc`, 57.6 kB | n/a | `downloaded`; 2 moves applied, problems=0; `areacella` sum 5.1006e14 m² |
| G2b | Globus, EC-Earth3-CC 1pctCO2 `Amon/clt` (ORNL + ANL), through approved install, 2026-12-02 | 165 `.nc`, 0.89 GB | n/a | 34.8 MB/s per task; `finalize` 6.2 s; 330 moves; 1,980 steps 1850-2014 |
| G3 | Globus, rest of EC-Earth3-CC (ORNL + ANL), Slurm `finalize` and `plan_moves --verify`, approved install, 2026-12-03 | 14,212 `.nc`, ~306 GB | 99,666 ok (rescanned dirs) | 28,424 moves, problems=0; 0 placeholders left; `whoi_cmip6` 31,058 -> 31,123 datasets |

In X2-X4, ncinfo rows equal the scan's `.nc` count.

## Owner questions dropped 2026-12-22

From `docs/audit-findings.md`, "Owners" (old numbering); both settled without
an answer.

3. (uid 16165) ORAS5: should the `.tar.gz` archives be extracted for users, and
   where? Are the short `opa*` member dirs incomplete downloads?
8. (owner of `ECCOv5/.../THETA/THETA_1992.nc`) The file was rewritten on
   2021-06-16 and is truncated (367 MB of 2.27 GB; the other years date from
   2020-10-06). Was it replaced on purpose? A complete copy sits nested at
   `nctiles_monthly/THETA/Version5/Alpha/nctiles_monthly/THETA/`; OK to move
   it into place?
