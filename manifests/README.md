# Manifests

Inputs, read by the scripts on every run:

| File | What it holds |
|---|---|
| `catalogs.yaml` | the catalogs to build; `enabled: true` ones go to the site |
| `products/<product>.yaml` | what to fetch for a product (source, groups, variables, years, units) |
| `core.yaml` | the core CMIP6 list (empty until decided) |
| `globus.yaml` | Globus endpoints and collections |

Per-run manifests, one file per run, named `<date>-<what>.yaml`:

| Dir | Written by | Read by |
|---|---|---|
| `fetch/` | `plan_product.py --fetch-out` | `download_product.py`, `plan_moves.py install` |
| `repairs/` | `scripts/audit/plan_repairs.py`, `plan_additions.py`, `extract_archives.py` (with a `.md` summary) | the ESGF/Globus downloads, `plan_moves.py repairs` |
| `moves/` | `plan_moves.py` (UNAPPROVED) | `apply_moves.py --execute`, after `approved_by` / `approved_on` are filled in |

Commit a per-run manifest once it has been reviewed and applied: together
with the move logs under `runs/` (on HPC), these are the record of every
change made to `/proj/cmip6`. Nothing reads the old ones; leave them as
history. The scheduled update jobs write theirs under
`/proj/cmip6/updates/<product>/<stamp>/` instead.

`catalogs.ocean-test.yaml` is an early test copy of `catalogs.yaml` (it names
a module that no longer exists); nothing reads it.
