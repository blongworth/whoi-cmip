"""Delete expired files of a rolling CDS product (ERA5T).

A file is expired when its period is before the rolling window AND the final
product (ERA5) holds the whole period with final expver (rolling.expired). The
only deletion on /proj/cmip6 allowed outside a reviewed move manifest
(CLAUDE.md; docs/runbook-era5t.md, "Expiry"). Dry run unless --execute.

Safeguards:
- the product must have source.window: rolling and the final product
  window: final (it can never run against ERA5);
- only regular files that resolve under <store-root>/<store_dir>/ and match
  a group pattern; symlinks and unknown names are never touched;
- each file is checked again just before it is deleted (final file present,
  readable, all final expver); if that fails it is kept and reported;
- if more than --max-files are due, nothing is deleted;
- every deletion goes to --log (JSON lines: path, size, period, final file).

    uv run scripts/expire_rolling.py --product manifests/products/era5t.yaml \\
        --final manifests/products/era5.yaml --store-root /proj/cmip6/data \\
        --out $R/expire --log $R/expire.jsonl [--execute]

Writes <out>.parquet (every file with its status) and <out>.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl

from whoi_cmip import rolling
from whoi_cmip.manifest import ProductManifest, load

# 40 days x 38 hourly variables + 3 months x 47 monthly-means variables
MAX_FILES = 40 * 38 + 3 * 47


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=True).relative_to(root.resolve(strict=True))
    except OSError, ValueError:
        return False
    return True


def report_md(df: pl.DataFrame, args, today: date, executed: dict) -> str:
    counts = df.group_by("status").agg(
        files=pl.len(), gb=(pl.col("size").sum() / 1e9).round(2)
    )
    lines = [
        f"# Expiry: {args.product}",
        "",
        f"- created: {datetime.now(UTC):%Y-%m-%d %H:%M} UTC, as of {today}",
        f"- final product: `{args.final}`",
        f"- mode: {'EXECUTE' if args.execute else 'dry run'}",
        "",
        "| status | files | GB |",
        "|---|---:|---:|",
        *(
            f"| {r['status']} | {r['files']} | {r['gb']} |"
            for r in counts.sort("status").iter_rows(named=True)
        ),
        "",
    ]
    if executed:
        lines += [f"- {k}: {v}" for k, v in executed.items()] + [""]
    for st in ("expire", "keep_no_final", "unknown_file"):
        sub = df.filter(status=st)
        if not sub.height:
            continue
        lines += [f"## {st} ({sub.height})", ""]
        for r in sub.head(50).iter_rows(named=True):
            lines.append(f"- `{r['rel_path']}`: {r['detail'] or ''}")
        if sub.height > 50:
            lines.append(f"- ... {sub.height - 50} more in the parquet")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--product", required=True, help="rolling product manifest")
    ap.add_argument("--final", required=True, help="final product manifest (ERA5)")
    ap.add_argument("--store-root", required=True, help="e.g. /proj/cmip6/data")
    ap.add_argument("--out", required=True, help="report prefix (.parquet, .md)")
    ap.add_argument("--log", help="JSON lines of deletions (required with --execute)")
    ap.add_argument("--today", type=date.fromisoformat, help="expire as of")
    ap.add_argument("--max-files", type=int, default=MAX_FILES)
    ap.add_argument("--execute", action="store_true", help="actually delete")
    args = ap.parse_args(argv)
    if args.execute and not args.log:
        ap.error("--execute needs --log")

    m = load(args.product, ProductManifest)
    mf = load(args.final, ProductManifest)
    if not m.is_cds or m.source.window != "rolling":
        ap.error(f"{m.product} is not a rolling cds product: refusing")
    if not mf.is_cds or mf.source.window != "final":
        ap.error(f"{mf.product} is not a final cds product")
    if m.store_prefix == mf.store_prefix:
        ap.error("rolling and final products share a store dir: refusing")
    today = args.today or date.today()
    root = Path(args.store_root) / m.store_prefix
    try:
        df = rolling.expired(m, mf, args.store_root, today)
    except (OSError, ValueError) as exc:  # e.g. the mount is gone: delete nothing
        print(f"expiry check failed, nothing deleted: {exc}", file=sys.stderr)
        return 1

    due = df.filter(status="expire")
    executed: dict = {}
    rc = 0
    if args.execute and due.height > args.max_files:
        executed["refused"] = f"{due.height} files due > --max-files {args.max_files}"
        rc = 1
    elif args.execute:
        n_del = n_kept = 0
        Path(args.log).parent.mkdir(parents=True, exist_ok=True)
        with open(args.log, "a") as log:
            for r in due.iter_rows(named=True):
                p = Path(r["path"])
                held, fp, why = rolling.final_holds(
                    mf, args.store_root, r["group"], r["variable_id"], r["period"]
                )
                safe = p.is_file() and not p.is_symlink() and _inside(p, root)
                if not (held and safe):
                    n_kept += 1
                    why = why if not held else "not a regular file under the tree"
                    print(f"kept {p}: {why}", file=sys.stderr)
                    continue
                size = p.stat().st_size
                p.unlink()
                n_del += 1
                rec = {
                    "time": datetime.now(UTC).isoformat(timespec="seconds"),
                    "path": str(p),
                    "size": size,
                    "period": r["period"],
                    "final_path": fp,
                }
                log.write(json.dumps(rec) + "\n")
        executed |= {"deleted": n_del, "kept on re-check": n_kept}
        rc = 1 if n_kept else 0

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(out.with_suffix(".parquet"))
    out.with_suffix(".md").write_text(report_md(df, args, today, executed))
    print(df.group_by("status").len().sort("status"), file=sys.stderr)
    print(("EXECUTE" if args.execute else "DRY RUN") + f": {due.height} files due")
    for k, v in executed.items():
        print(f"{k}: {v}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
