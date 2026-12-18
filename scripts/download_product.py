"""Download a product fetch manifest into the staging tree.

DRY RUN by default: prints what it would fetch. --execute downloads. Runs on
an HPC login node, or as a Slurm job over 5 GB (slurm/download_product.sbatch).
Files land in <staging-root>/<rel_path> (<store_prefix>/...), never in
the live store. Each file is checked:
size against the upstream listing (or checksum, if the manifest has one),
then readable NetCDF with the expected variable (and units, if given) and
time inside the file's year. Failures are kept as .bad. sha256 is logged.
Installing is a reviewed move (plan_moves.py install, then apply_moves.py).

CDS fetch manifests (ERA5) are fetched with cdsapi: credentials come from
the account's ~/.cdsapirc only. Each file is checked for its time steps,
expver (final ERA5 only) and the reference file's variable, units, grid and
levels (cds.check_fetched). Use a new staging root per run
(<staging>/<product>/<date>) so leftovers never block a re-fetch.
--workers runs that many CDS requests at once. --recheck-bad checks a
staged .bad file again (after a fix to the check) instead of fetching it
again: it becomes the staged file if it passes now, stays .bad if not.
--month-requests asks CDS for a month of daily files per request (one
variable) and splits it into the daily files, each checked as usual: about
30x fewer requests, which mostly wait in the CDS queue.

OPeNDAP subset manifests (MERRA-2, ``subset: true`` items) are fetched over
HTTPS from Earthdata Cloud OPeNDAP with the runner's own Earthdata login:
$EARTHDATA_TOKEN, else a token in ~/.config/earthdata/token (mode 600), else
~/.netrc (machine urs.earthdata.nasa.gov). --execute refuses without one, or
with an expired token, and warns when a token expires within 14 days
(whoi_cmip.opendap). No size is known in advance: each file is checked for
the variable, units and its month; a partial file is fetched again, not
resumed.

Example:
    uv run scripts/download_product.py --fetch manifests/fetch/2026-11-20-20crv3.yaml \\
        --staging-root <STAGING_ROOT> --log runs/x/download.parquet    # dry run
    uv run scripts/download_product.py ... --execute
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import asdict

import polars as pl

# Store files are only read; HDF5 file locking fails on VAST/NFS. Set before
# HDF5 loads (netCDF4 is imported lazily).
os.environ.setdefault("HDF5_USE_FILE_LOCKING", "FALSE")

from whoi_cmip.download import (
    DEFAULT_PROTECTED,
    Fetcher,
    Opener,
    requests_opener,
    run,
)
from whoi_cmip.manifest import FetchManifest, load
from whoi_cmip.products import check_fetched

LOG_SCHEMA = {
    "drs_rel_path": pl.String,
    "dst": pl.String,
    "status": pl.String,
    "size_bytes": pl.Int64,
    "digest": pl.String,
    "error": pl.String,
    "url": pl.String,
}
# Downloads bigger than this go through Slurm (slurm/download_product.sbatch).
SLURM_GB = 5.0
BAD = [
    "checksum_mismatch",
    "size_mismatch",
    "content_bad",
    "unverifiable",
    "present_bad",
    "error",
]


def main(
    argv: list[str] | None = None,
    opener: Opener | None = None,
    fetcher: Fetcher | None = None,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fetch", required=True, help="fetch manifest (plan_product.py)")
    ap.add_argument("--staging-root", required=True, help="no default: confirm path")
    ap.add_argument("--log", help="write per-file results to this parquet")
    ap.add_argument("--execute", action="store_true", help="actually download")
    ap.add_argument(
        "--protect",
        action="append",
        default=[DEFAULT_PROTECTED],
        help=f"refuse a staging root inside or above this (default {DEFAULT_PROTECTED})",
    )
    ap.add_argument(
        "--workers", type=int, default=1, help="files at once (CDS: e.g. 4)"
    )
    ap.add_argument(
        "--recheck-bad",
        action="store_true",
        help="check staged .bad files again instead of re-fetching them",
    )
    ap.add_argument(
        "--month-requests",
        action="store_true",
        help="CDS daily files: one request per variable and month, split locally",
    )
    args = ap.parse_args(argv)

    m = load(args.fetch, FetchManifest)
    if any((i.url or "").startswith("globus://") for i in m.items):
        ap.error("globus:// items: use scripts/audit/download_globus.py --fetch")
    is_cds = any(i.request is not None for i in m.items)
    if is_cds and fetcher is None and args.execute:
        from whoi_cmip.cds import cdsapi_fetcher

        fetcher = cdsapi_fetcher()
    if any(i.subset for i in m.items):
        from whoi_cmip import opendap

        try:
            creds = opendap.find_credentials()
        except opendap.CredentialError as exc:
            ap.error(str(exc))
        problem, warning = opendap.check_credentials(creds)
        print(f"Earthdata login: {opendap.describe(creds)}", file=sys.stderr)
        if warning:
            print(f"WARNING: {warning}", file=sys.stderr)
        if problem:
            if args.execute:
                ap.error(problem)
            print(f"NOTE: --execute will refuse: {problem}", file=sys.stderr)
        if opener is None and creds.kind == "token":
            opener = requests_opener(auth=opendap.bearer_auth(creds.token))
    group_fetcher = group_key = None
    if args.month_requests and is_cds:
        from whoi_cmip.cds import month_fetcher, month_key

        group_key = month_key
        group_fetcher = month_fetcher(fetcher) if fetcher is not None else None
    total_gb = sum(i.size_bytes or 0 for i in m.items) / 1e9
    if total_gb > SLURM_GB and "SLURM_JOB_ID" not in os.environ:
        print(
            f"NOTE: {total_gb:.1f} GB > {SLURM_GB:g} GB: run the --execute step as a "
            "Slurm job (slurm/download_product.sbatch), not on a login node.",
            file=sys.stderr,
        )

    def progress(i, n, r):
        if args.execute:
            msg = f"[{i + 1}/{n}] {r.status} {r.drs_rel_path}"
            print(msg + (f" ({r.error})" if r.error else ""), file=sys.stderr)

    try:
        results = run(
            m,
            args.staging_root,
            opener or (None if is_cds else requests_opener()),
            execute=args.execute,
            protected=args.protect,
            progress=progress,
            check=check_fetched,
            fetcher=fetcher,
            workers=args.workers,
            recheck_bad=args.recheck_bad,
            group_fetcher=group_fetcher,
            group_key=group_key,
        )
    except ValueError as exc:
        ap.error(str(exc))
    df = pl.DataFrame([asdict(r) for r in results], schema=LOG_SCHEMA).rename(
        {"drs_rel_path": "rel_path"}
    )
    if args.log:
        df.write_parquet(args.log)
    summ = df.group_by("status").agg(n=pl.len(), gb=pl.col("size_bytes").sum() / 1e9)
    print(("EXECUTE" if args.execute else "DRY RUN") + f" -> {args.staging_root}")
    print(summ.sort("status"))
    bad = df.filter(pl.col("status").is_in(BAD))
    return 1 if (args.execute and bad.height) else 0


if __name__ == "__main__":
    sys.exit(main())
