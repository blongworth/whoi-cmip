# CMIP6 invalid list plan: native CESM, SAM0-UNICON names, misfiled files

Working plan for an agent (or person) on hydra. Status: 2026-12-28.
Phases 0-3 done; `whoi_cmip6` promoted 2026-12-23. Phase 1: 8 files to
`/proj/cmip6/tmp/quarantine/20261223T153724Z`. Phase 2: 579 files, 215.72
GB, to `/proj/cmip6/data/cesm`; emptied dirs removed. Phase 3: parser
exception (`drs.UNDERSCORE_RANGE_SOURCES`); 1,638 superseded files to
`/proj/cmip6/tmp/quarantine/20261223T155030Z`. Phase 4: `whoi_cmip6` rebuilt
in `catalog/next` (Slurm 473018; 0 invalid, checks pass, promote dry run
OK). 2e done: `cesm` listed, not catalogued. The store
inventory with `cesm` was promoted 2026-12-28, followed by a site build.
Left: 3e (KACE).
Read
`CLAUDE.md` first; its rules win over anything here. Background:
`docs/audit-findings.md`, "Non-standard filenames" and "Label mismatches";
moves: `docs/audit-runbook.md` 7c and "Moves". Open items: `docs/todo.md`.

Goal: every file in `whoi_cmip6_invalid.parquet` (2,224 files, ~0.66 TB) is
either moved out of the CMIP6 tree, replaced by a correctly named copy, or
quarantined, so the CMIP6 tree holds only DRS-valid CMIP6 and the invalid
list is empty (or each remaining row has a written reason).

Phases run in order: 0 rescan, 1 misfiled files, 2 native CESM, 3
SAM0-UNICON, 4 rebuild and publish. Phases 1 and 2 need no network and use
existing tools; phase 3 needs an ESGF query and a decision. Record each
result (date, job id, counts) in `docs/audit-findings.md` and tick
`docs/todo.md`.

## Rules for the agent

- **STOP points** need the maintainer: decisions, approving a move manifest
  (`approved_by` / `approved_on`), any `apply_moves.py --execute`, any
  `promote_catalog.py --execute`, `rmdir` on the store. Prepare the command
  and a review summary, then stop and ask.
- Never move, rename or delete anything on `/proj/cmip6` yourself. Every
  change goes through `plan_moves.py` -> review -> approval -> `apply_moves.py`
  (dry run first, then `--execute --limit 2`, then the rest).
- Scans, ESGF queries, checksums and catalog builds run as Slurm jobs.
- Do not loosen the filename parser or `reorg` the invalid files
  (`audit-findings.md`).
- If a result differs from the "Expect" line, stop and report.

## Facts (from the 2026-11-12 L4 scan and the live invalid list, 2026-12-23)

| Group | Files | Size | Where | Reason |
|---|---:|---:|---|---|
| SAM0-UNICON underscore names (ESGF's published names; see 3d) | 1,638 | 0.44 TB | `CMIP/SNU/SAM0-UNICON/piControl`, 39 dirs (Omon 24, Lmon 9, SImon 4, LImon 2) | `bad_filename` |
| Native CESM output | 578 | 0.22 TB | `CMIP/NCAR/{CESM_HR,LENS,CESM2-LE}` | `bad_filename` |
| KACE-1-0-G `day` placeholders | 4 | 0 B | `KACE-1-0-G/{1pctCO2,abrupt-4xCO2}/r1i1p1f1/Amon/{tasmax,tasmin}` | `path_filename_mismatch` |
| SAM0-UNICON `fx` temp names | 3 | 140 KB | `SAM0-UNICON/piControl/r1i1p1f1/fx/{orog,sftgif}` | `path_filename_mismatch` |
| FIO-ESM-2-0 test file | 1 | 19 MB | `FIO-ESM-2-0/piControl/r1i1p1f1/Omon/thetao` | `path_filename_mismatch` |

What the scan shows (2026-12-23):

- **SAM0-UNICON**: each of the 39 dirs holds two overlapping copies of years
  281-700. A May 2019 set with hyphen names and offset chunks
  (`…_028101-029112.nc`, `…_029201-030112.nc`) covers years 1-700; a
  September 2019 set in decade chunks has hyphen names for years 1-280
  (`…_027101-028012.nc`) and underscore names from year 281
  (`…_028101_029012.nc`). No underscore file has a same-named hyphen twin.
  So the underscore files look like the second half of a later download
  with mangled names, and the dirs mix two versions. These dirs were never
  queried on ESGF (`esgf_version_map` status `not_queried`): the overlap
  pass worked from valid names only.
- **KACE-1-0-G**: the four `Amon` dirs hold only a 0-byte file named
  `…_day_…_18500101-20001230.nc`. The real daily data are in the matching
  `day/tasmax` and `day/tasmin` dirs (~3.1 GB each, `ok`). So the empties
  are placeholders; the `Amon` tasmax/tasmin datasets for these two
  experiments are missing. (Separate, not in the invalid list: 4 files in
  `historical`/`ssp585` `Amon` dirs have `table_id = day`; see 3e.)
- **SAM0-UNICON `fx`**: the temp-named files (May 2019, 46-48 KB) sit
  beside correctly named, `ok` files from September 2019 (54-166 KB).
- **FIO-ESM-2-0**: `thetao_Omon_PCMDI-test-1-0_piControl-withism_r3i1p1f1_…`
  sits beside the dataset's 29 valid files.

## Phase 0: rescan the affected prefixes (read-only)

The L4 scan is from 2026-11-12; repairs since then touched SAM0-UNICON and
KACE-1-0-G. Rescan the four prefixes into `runs/<date>_invalid/scan`
(`slurm/scan_holdings.sbatch` with `ROOT=/proj/cmip6/data/cmip6` and
`SHARD=` each prefix: `CMIP/NCAR`, `CMIP/SNU/SAM0-UNICON`,
`CMIP/NIMS-KMA/KACE-1-0-G`, `CMIP/FIO-QLNM/FIO-ESM-2-0`).

Expect: the counts in the Facts table, unchanged. Anything else: STOP.

## Phase 1: quarantine the 8 misfiled files

1a. Confirm from the rescan: the four KACE `day/tasmax|tasmin` files are
    `ok`; the three SAM0 `fx` dirs each hold a correctly named `ok` file;
    the FIO `thetao` dir holds 29 `ok` files spanning the dataset.
1b. Write the 8 paths to `runs/<date>_invalid/drop-misfiled.txt` and plan:

```bash
uv run scripts/plan_moves.py quarantine --paths $R/drop-misfiled.txt \
    --store-root /proj/cmip6/data --quarantine-root /proj/cmip6/tmp/quarantine \
    --note "cmip6: misfiled placeholders, temp names, test file" \
    --out manifests/moves/<date>-cmip6-misfiled.yaml
```

Expect: 8 `planned`, ~20 MB. **STOP**: maintainer approves and applies.
1c. **STOP**: `rmdir` the four emptied KACE `Amon/{tasmax,tasmin}/gr/1` dirs
    and their empty parents (deepest first; `rmdir` refuses if not empty).
1d. Optional, later: if ESGF publishes `Amon` tasmax/tasmin for KACE-1-0-G
    1pctCO2 and abrupt-4xCO2, add them to a repair fetch (`plan_repairs`).

## Phase 2: move native CESM out of the CMIP6 tree (decided 2026-11-30)

2a. **STOP** (decision): the destination name (proposed
    `/proj/cmip6/data/cesm`, keeping `LENS/`, `CESM_HR/`, `CESM2-LE/`), and
    whether to offer it on the site as a `listed:` holding.
2b. Optional check before moving: `CMIP/NCAR/LENS/diatChl/.md5_results`
    lists md5 sums; verify the LENS files against it (read-only Slurm job)
    and record the result, so the move starts from known-good files.
2c. Follow `docs/audit-runbook.md` 7c with the Phase 0 scan: check every
    `bad_filename` dir under `CMIP/NCAR` is under one of the three
    prefixes, then `plan_moves.py relocate`. Expect: 578 `.nc` plus the
    non-`.nc` files under those prefixes (`.DS_Store`, `.md5_results`), all
    `planned`; no `prefix_has_cmip6`. **STOP**: approve and apply.
2d. **STOP**: `rmdir` the emptied source dirs.
2e. If listed: add a `listed:` entry in `manifests/catalogs.yaml` (path
    `cesm`, title, description; note LENS is CESM1/CMIP5-era, CESM2-LE is
    native CICE output). Add `cesm` to the default `TREES` in
    `scripts/submit_holdings_build.sh` so the store inventory counts it.

## Phase 3: SAM0-UNICON piControl underscore files

3a. ESGF query (Slurm; ~40 s per dataset, 39 datasets, under an hour):

```bash
IDX=https://esgf-node.ornl.gov/esgf-1-5-bridge
uv run scripts/audit/check_esgf.py --scan $R/scan --out $R/esgf \
    --index-url $IDX --source-id SAM0-UNICON
```

    Check the 39 dirs appear in `esgf_version_map.parquet` and
    `esgf_files.parquet` lists their published files (name, version,
    size, sha256). If `check_esgf` skips `bad_filename` files on the local
    side, that is fine: only the ESGF file list is needed here.
3b. Classify each dir (offline, polars): which local set matches the latest
    published version's file names, with `_YYYYMM_YYYYMM.nc` read as
    `_YYYYMM-YYYYMM.nc`: the May 2019 offset chunks, the September 2019
    decade chunks, both (two published versions), or neither.
3c. Checksums (Slurm, `slurm/verify_checksums.sbatch`, ~0.9 TB read): sha256
    of the 1,638 underscore files and of the May 2019 files for years
    281-700 in the same dirs, compared with ESGF's sha256 for the matching
    names. Build the candidates parquet by hand from the Phase 0 scan if
    `verify_checksums.py select` does not pick up `bad_filename` rows.
3d. **STOP** (decision), by outcome:

| Outcome | Meaning | Proposed action |
|---|---|---|
| Decade set is the latest; underscore files match ESGF sha256 | right data, wrong names | Re-fetch the 1,638 files from ESGF under their published names (`plan_repairs` -> `download_esgf` -> `plan_moves repairs`, ~0.44 TB), quarantine the underscore copies. Then quarantine the May 2019 years 281-700 files as superseded (the overlap) |
| Decade set is the latest; underscore files differ | bad copies | Same re-fetch; quarantine the underscore files after it lands |
| May 2019 set is the latest | underscore files are an older or unpublished set | Quarantine the underscore files; check the decade-chunk hyphen files (years 1-280) against the latest version too |
| Neither set on ESGF, or retracted | no reference | Report only: keep, note on the site's known issues, leave invalid |

    Re-fetching costs a download but uses the tested repair path. A rename
    in place (new `plan_moves.py rename` kind, gated on matching sha256)
    would avoid the download but adds new code that moves store files;
    only worth it if ESGF transfers are a problem.
**Result (2026-12-23; Slurm 472985, `runs/2026-12-23_invalid/esgf`,
`sam0_classified.parquet`).** The table above does not apply: the
underscore names are ESGF's own. Each of the 39 datasets has two published
versions, neither retracted:

| Local files | ESGF | Files | TB |
|---|---|---:|---:|
| underscore names, years 281-700 (`bad_filename`) | v20190910 (latest) only; name and size match | 1,638 | 0.443 |
| hyphen names, years 1-280 | same name in both versions | 1,092 | 0.295 |
| hyphen names, offset chunks, years 281-700 | v20190323 only (superseded) | 1,638 | 0.442 |

So every dir holds the whole latest version plus the old version's files
for years 281-700, and no ESGF file is missing locally. The catalog today
holds the superseded files and leaves out the latest ones: for years
281-700 users get v20190323.

Revised 3d, **STOP** (decision): no re-fetch. Two changes that must land in
the same catalog rebuild (otherwise years 281-700 drop out of the catalog):

1. Let the catalog take the 1,638 latest files under their published
   names. Options: (A) a narrow exception in the filename parser
   (`drs.py`): accept `_YYYYMM_YYYYMM` for `source_id` SAM0-UNICON only,
   with this ESGF evidence in a comment and a test; names stay equal to
   ESGF's, so later `check_esgf` runs still match. (B) rename them locally
   to hyphen names (needs a new `plan_moves.py` kind); names then differ
   from ESGF. Recommended: A. The rule "do not loosen the parser" in
   `audit-findings.md` predates knowing these are upstream names.
2. Quarantine the 1,638 superseded v20190323 files
   (`runs/2026-12-23_invalid/drop-sam0-superseded.txt`, 0.44 TB) with
   `plan_moves.py quarantine`.

Optional before 2: sha256 of the 1,638 latest files against ESGF's
(`verify_checksums`, ~0.44 TB read, a job array); sizes already match.

3e. Related, not in the invalid list: the 4 KACE-1-0-G `historical`/
    `ssp585` `Amon` files with `table_id = day` are in the catalog under
    `Amon`. Use the same ESGF query (add `--source-id KACE-1-0-G`) to see
    what is published; if ESGF has real `Amon` files, add them to the
    repair fetch and quarantine the mislabeled ones; otherwise note it as an
    upstream issue on the dataset pages.

## Phase 4: rebuild and publish

4a. Rescan `CMIP/` prefixes touched (Phase 0 command), then rebuild
    `whoi_cmip6` into `catalog/next` (`slurm/build_catalog.sbatch`) and
    check it. Expect: invalid list down by 8 (phase 1) + 578 (phase 2) +
    the SAM0 files handled in phase 3; datasets unchanged except any
    phase 3 adds; all checks pass.
4b. **STOP**: `promote_catalog.py --name whoi_cmip6 --report … --execute`.
4c. Store inventory (`docs/audit-runbook.md` 8c) if phase 2 moved CESM,
    then the site build (`scripts/submit_site_build.sh`).
4d. Update `docs/audit-findings.md` ("Non-standard filenames", "Label
    mismatches", "Zero-byte files": the 4 KACE empties are closed) and
    `docs/todo.md`.

## Order and size

| Phase | Network | Data moved | Blocked on |
|---|---|---|---|
| 0 | no | none | nothing |
| 1 | no | 8 files, ~20 MB to quarantine | approval |
| 2 | no | 578 files, 0.22 TB (same file system, renames) | destination name |
| 3 | ESGF | up to 0.44 TB download, up to ~0.9 TB to quarantine | ESGF result, decision |
| 4 | no | none | phases above |

Phases 1 and 2 can run together and be promoted in one catalog rebuild;
phase 3 can follow with its own rebuild.
