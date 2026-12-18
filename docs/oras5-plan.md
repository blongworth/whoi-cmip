# Plan: extract, catalogue, and retire the ORAS5 archives

Status: tools ready, 2026-12-08 (steps 0-2 done). Nothing in the store has
changed. Todo item:
`docs/todo.md` ("ORAS5 yearly .tar.gz archives").

## What is there (scan runs/2026-11-14_X4, Nov 14)

`/proj/cmip6/data/ocean_reanalysis/ORAS5/oras5/monthly/oras5/`, listed (not
catalogued) in `manifests/catalogs.yaml` `listed: oras5`. GREP monthly in the
sibling `global-reanalysis-phy-001-031/` is a separate, catalogued product and
is not touched.

- Layout `<grid>/<var>/<member>/<var>_ORAS5_1m_<year>[_r1x1].tar.gz`; each
  yearly archive holds 12 monthly files. Grids `ORCA025` (native, 1,615
  archives, 2,394 GB) and `r1x1` (1,371 archives, 84.5 GB), plus
  `r1x1/LSM_r1x1/LSM_r1x1.tar.gz` (0.5 MB, land-sea mask). Members
  `opa0`-`opa4`, 1979-2018.
- ORCA025 3-D variables (`votemper`, `vosaline`, `vozocrtx`, `vomecrty`,
  `vozocrte`, `vomecrtn`) are 300-490 GB each; surface variables and all of
  `r1x1` are small.
- Incomplete: ORCA025 `vomecrtn` (4 members, one with 14 of 40 years),
  `votemper` (4 members, one with 38), `vozocrte` (4 members, one with 3);
  r1x1 `vomecrtn` (one member with 10). These go in the catalog caveats.
- Already extracted beside their archives: 108 files (ORCA025 `sossheig`
  opa0 1979-82, `votemper` opa0-3 1979, r1x1 `sosaline` opa0 1979). They
  are NetCDF3 64-bit offset, uncompressed, mode 660 (not world-readable),
  owned by `castillotrujillo`. Archives are owned by `castillotrujillo` (and
  one by `glliu`), group `sg-cmip6-mgr`, dirs group-writable.
- 15 other files: `.DS_Store` / `._.DS_Store` litter.

## Size estimate

From the 9 archive/extracted pairs already in the store: ORCA025 expands
2.38-2.47x, r1x1 about 1.9x (one tiny sample).

| | Archives | Extracted (NetCDF3, as provided) |
|---|---:|---:|
| ORCA025 | 2,394 GB | ~5.8 TB |
| r1x1 | 85 GB | ~0.17-0.2 TB |
| **Total** | **2.48 TB** | **~6.0 TB** |

Net change once the archives are deleted: **+3.5 TB**. `/proj` has 40 TB
free of 319 TB (88% used, 2026-12-08). Working batch by batch keeps the peak
extra space to one batch until the archives are deleted at the end.

Decision: **keep the provider's NetCDF3**, or **rewrite as NetCDF4
(deflate 1 + shuffle)**. NetCDF4 should land near the archive size (~2.5 TB,
so no net growth), at the cost of CPU time and files that differ from what
the provider distributes. The sample job (step 1) measures both.

### Sample results (job 457522, 2026-12-08, `runs/2026-12-08_oras5/sample.csv`)

One 1995 archive per grid/variable, unpacked to node-local disk on `cn143`
(4 min total). All archives held 12 files (LSM: 6). NetCDF4 = `nccopy -4 -d 1
-s` on the first two months of each. Extrapolated by grid/variable to the
2,985 yearly archives:

| | Size | Serial time (one task) |
|---|---:|---:|
| Archives today | 2.48 TB | |
| Unpacked, NetCDF3 as provided | **5.83 TB** (+3.35 TB net) | ~9 h unpacking |
| Unpacked + NetCDF4 deflate 1 | **2.15 TB** (−0.33 TB net) | ~9 h + ~16 h converting |

- Unpacking runs at ~80 MB/s of archive per task (~30 s per 2.4 GB 3-D
  archive). NetCDF4 compresses 3-D fields to 25-42% of NetCDF3, and surface
  fields to ~27%.
- As an array of 8 tasks: ~1-1.5 h (NetCDF3) or ~3-4 h (NetCDF4) of wall time,
  if VAST takes ~8 parallel writers at full speed. The sample wrote to local
  disk only; the step 3 pilot measures staging writes.

## Steps

Every write to `/proj/cmip6/data` goes through staging and the reviewed move
tools (`docs/audit-runbook.md` sections 6-7): `install` and `quarantine` moves
need `approved_by` / `approved_on` set by the maintainer, and are logged and can be
rolled back. Nothing is deleted until step 7.

0. **Decisions (2026-12-08):** NetCDF4, deflate 1 + shuffle (after step 1;
   lossless, checked value by value); ensemble member becomes a catalog
   facet (`member_id`, from a `member` group in a generic-builder rule, also
   in the dataset id: `ocean_reanalysis.oras5.mon.ORCA025.opa0.votemper`).
   Version label `ORAS5`.
1. **Estimate** (done, job 457522): results above.
2. **Extraction tool** (done): `scripts/audit/extract_archives.py`,
   `whoi_cmip/archives.py`, `slurm/extract_archives.sbatch`, tests in
   `tests/test_archives.py`. Per archive it reads the members (regular files
   with safe names only), converts each to NetCDF4 in node-local scratch,
   checks the copy against the original value by value, checks the file
   (`check_file` ok, variable present, time in the month named), and copies
   it into `/proj/cmip6/tmp/staging/<same path as in the store>` (mode 644).
   A `_YYYY` archive passes only with all 12 months. A file already in the
   store (the 108) is compared with the raw member: identical means it gets
   replaced (quarantined, then the NetCDF4 copy installed); different blocks
   the archive. Logs (one parquet per shard, resumable) in
   `runs/<date>_oras5/extract/`.
3. **Pilot, `r1x1`:** extract one shard, then all 36 `r1x1` shards (85 GB
   of archives, ~70 GB as NetCDF4), measuring the staging write rate:
   ```bash
   D=2026-12-08; R=/proj/cmip6/data/ocean_reanalysis/ORAS5/oras5/monthly/oras5
   uv run scripts/audit/extract_archives.py extract --root $R --shard r1x1/sosaline/opa0 \
       --store-root /proj/cmip6/data --staging-root /proj/cmip6/tmp/staging \
       --log-dir runs/${D}_oras5/extract            # dry run; Slurm for --execute:
   sbatch --export=ALL,ROOT=$R,LOGDIR=runs/${D}_oras5/extract,SHARD=r1x1/sosaline/opa0 \
       slurm/extract_archives.sbatch
   ```
4. **Manifest, install, quarantine** (one repair manifest; the maintainer approves):
   ```bash
   uv run scripts/audit/extract_archives.py manifest --log-dir runs/${D}_oras5/extract \
       --product oras5 --out manifests/repairs/${D}-oras5-r1x1.yaml
   uv run scripts/plan_moves.py repairs --repairs manifests/repairs/${D}-oras5-r1x1.yaml \
       --staging-root /proj/cmip6/tmp/staging --quarantine-root /proj/cmip6/tmp/quarantine \
       --store-root /proj/cmip6/data --drs-root /proj/cmip6/data --verify \
       --out manifests/moves/${D}-oras5-r1x1.yaml
   # maintainer: review, set approved_by / approved_on, then dry run and --limit 2
   # here; the rest as a Slurm job (thousands of moves: not on the login node,
   # docs/audit-runbook.md section 7)
   M=manifests/moves/${D}-oras5-r1x1.yaml; L=runs/${D}_oras5/moves-r1x1.jsonl
   uv run scripts/apply_moves.py --manifest $M --log $L [--execute --limit 2]
   sbatch --job-name=apply_moves --mem=4G --time=04:00:00 \
       --output=logs/apply_moves_%j.log --wrap \
       "uv run --frozen scripts/apply_moves.py --manifest $M --log $L --execute"
   ```
   Installs come first (a replaced store copy is quarantined just before
   its NetCDF4 copy goes in), then the archives move to
   `/proj/cmip6/tmp/quarantine/ocean_reanalysis/ORAS5/...` (link + unlink:
   no copy, no space freed yet). Undo: `rollback_moves.py --log ...`.
   The `.DS_Store` litter in the tree can go in the same review.
5. **Catalogue:** scan and `check_nc` the ORAS5 tree only (section
   "Non-CMIP6 trees"), then add to `manifests/catalogs.yaml` (and drop the
   `listed: oras5` entry):
   ```yaml
   - name: oras5
     root: /proj/cmip6/data/ocean_reanalysis/ORAS5/oras5/monthly/oras5
     builder: generic
     collection: ocean_reanalysis
     output: whoi_oras5
     enabled: false
     version: ORAS5
     rules:
       - {match: '^ORCA025/', level: ORCA025}
       - {match: '^r1x1/', level: r1x1}
       - {match: '^[^/]+/[^/]+/(?P<member>opa\d)/', frequency: mon}
     exclude_patterns: ['*/._*']
     caveats: >-
       Members missing or incomplete: ORCA025 vomecrtn (no opa0; one member
       14 of 40 years), votemper (no opa4; one member 38 years), vozocrte (no opa3; one member 3
       years); r1x1 vomecrtn (one member 10 years). Rewritten from the
       provider's NetCDF3 as NetCDF4 (deflate 1, lossless).
   ```
   (`LSM_r1x1` holds the land-sea mask: check its files and give it a rule
   once extracted.) `build_catalog.py --include-disabled --product oras5`,
   `check_catalog.py`; enable; promote; rebuild the site.
6. **ORCA025:** repeat steps 3-5 by variable (surface fields first, then the
   3-D variables), as an array over that variable's shards (`%8`).
7. **Delete:** after the catalog has been live for an agreed period (say two
   weeks) with no problems, the maintainer deletes the quarantined archives (only
   `/proj/cmip6/tmp/quarantine/ocean_reanalysis/ORAS5/`) and records it in
   `manifests/repairs/<date>-oras5.md`. Space is freed here.

## Compute (asks before submitting)

- Step 1: one small job.
- Steps 3 and 6: a Slurm array, one task per grid/variable/member (78 tasks),
  throttled (`%4`-`%8`) to spare VAST. Size from step 1.
- Step 6: scan and `check_nc` arrays over the ORAS5 tree only.

## Open questions

- Who uses ORAS5 now (owner `castillotrujillo`)? Tell them before the
  archives move (draft a note for the maintainer).
- How long to keep the quarantined archives before deleting them.
