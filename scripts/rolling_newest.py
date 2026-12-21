"""Print the newest day of a rolling product's daily files on the store.

The ERA5T job's freshness check (slurm/update_era5t.sbatch): it calls the
store stale when this is older than STALE_DAYS. Prints ``none`` if there are
no daily files. Reads directory listings only.

    uv run scripts/rolling_newest.py --product manifests/products/era5t.yaml \\
        --store-root /proj/cmip6/data
"""

from __future__ import annotations

import argparse

from whoi_cmip import rolling
from whoi_cmip.manifest import ProductManifest, load


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--product", required=True, help="rolling product manifest")
    ap.add_argument("--store-root", required=True, help="e.g. /proj/cmip6/data")
    args = ap.parse_args(argv)
    m = load(args.product, ProductManifest)
    if m.source is None or m.source.window != "rolling":
        ap.error(f"{m.product} is not a rolling product")
    print(rolling.newest_day(m, args.store_root) or "none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
