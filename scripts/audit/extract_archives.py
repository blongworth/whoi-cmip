"""Extract tar.gz archives of NetCDF files into staging (DRY RUN unless --execute).

Reads archives in the store and writes only under --staging-root (refused if
inside or above the store) and node-local --scratch. Never changes the store:
installing the files and quarantining the archives go through a reviewed
repair manifest (``manifest`` below, then ``plan_moves.py repairs``).
Plan and steps: docs/archive/oras5-plan.md; library: whoi_cmip/archives.py.

Examples:
    R=/proj/cmip6/data/ocean_reanalysis/ORAS5/oras5/monthly/oras5
    # shard dirs (one array task each: <grid>/<var>/<member>)
    uv run scripts/audit/extract_archives.py shards --root $R

    # one shard: dry run, then for real (resumes: archives already ok with
    # their staged files present are skipped)
    uv run scripts/audit/extract_archives.py extract --root $R --shard r1x1/sosaline/opa0 \
        --store-root /proj/cmip6/data --staging-root /proj/cmip6/tmp/staging \
        --log-dir runs/2026-12-08_oras5/extract
    uv run scripts/audit/extract_archives.py extract ... --execute

    # all logs -> one UNAPPROVED repair manifest + per-archive summary
    uv run scripts/audit/extract_archives.py manifest --log-dir runs/2026-12-08_oras5/extract \
        --product oras5 --out manifests/repairs/2026-12-08-oras5.yaml
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
from pathlib import Path

import polars as pl

from whoi_cmip.archives import (
    DEFAULT_VAR_RE,
    LOG_SCHEMA,
    extract_archive,
    find_archives,
    repair_manifest,
    shards,
)
from whoi_cmip.download import DEFAULT_PROTECTED, _check_staging_root
from whoi_cmip.manifest import dump


def _log_path(log_dir: Path, shard: str) -> Path:
    return log_dir / f"extract_{shard.replace('/', '__') or '_root'}.parquet"


def _read_log(path: Path) -> pl.DataFrame:
    if path.exists():
        return pl.read_parquet(path).cast(LOG_SCHEMA)
    return pl.DataFrame(schema=LOG_SCHEMA)


def _done(log: pl.DataFrame) -> set[str]:
    """Archives logged ok whose staged files are all still there."""
    ok = log.filter(pl.col("archive_status") == "ok")
    done = set()
    for (archive,), g in ok.group_by("archive"):
        if all(s and os.path.exists(s) for s in g["staged"].to_list()):
            done.add(archive)
    return done


def cmd_extract(args) -> int:
    root, store = Path(args.root).resolve(), Path(args.store_root).resolve()
    if store != root and store not in root.parents:
        sys.exit(f"--root {root} is not inside --store-root {store}")
    _check_staging_root(Path(args.staging_root), [store, Path(DEFAULT_PROTECTED)])
    shard = args.shard
    if shard is None:
        tid = os.environ.get("SLURM_ARRAY_TASK_ID")
        if args.shard_index is None and tid is None:
            sys.exit("give --shard, --shard-index, or run as an array task")
        shard = shards(root)[
            args.shard_index if args.shard_index is not None else int(tid)
        ]
    archives = [a for a in find_archives(root / shard) if a.parent == root / shard]
    log_path = _log_path(Path(args.log_dir), shard)
    log = _read_log(log_path)
    done = _done(log)
    todo = [a for a in archives if str(a) not in done]
    if args.limit:
        todo = todo[: args.limit]
    gb = sum(a.stat().st_size for a in todo) / 1e9
    mode = "EXECUTE" if args.execute else "DRY RUN"
    print(
        f"{mode}: shard {shard}: {len(archives)} archives, {len(done)} done, "
        f"{len(todo)} to extract ({gb:.2f} GB) -> {args.staging_root} "
        f"({'NetCDF4' if args.convert else 'as archived'}); log {log_path}"
    )
    if not args.execute:
        for a in todo[:5]:
            print(f"  would extract {a}")
        return 0
    scratch = Path(args.scratch or os.environ.get("TMPDIR") or "/tmp")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    n_bad = 0
    for i, a in enumerate(todo, 1):
        t0 = time.time()
        rows = extract_archive(
            a,
            store,
            args.staging_root,
            scratch,
            convert=args.convert,
            compare=args.compare,
            var_regex=args.var_regex or None,
            nccopy=args.nccopy,
        )
        new = pl.DataFrame(rows, schema=LOG_SCHEMA)
        # one run per archive: drop its earlier rows, then save (resumable)
        log = pl.concat([log.filter(pl.col("archive") != str(a)), new])
        tmp = log_path.with_name(log_path.name + ".tmp")
        log.write_parquet(tmp)
        os.replace(tmp, log_path)
        status = rows[0]["archive_status"]
        n_bad += status != "ok"
        print(
            f"[{i}/{len(todo)}] {status} {a.name} ({time.time() - t0:.0f} s)",
            flush=True,
        )
    print(f"done: {len(todo) - n_bad} ok, {n_bad} not ok")
    return 1 if n_bad else 0


def cmd_manifest(args) -> int:
    logs = sorted(Path(args.log_dir).glob("extract_*.parquet"))
    if not logs:
        sys.exit(f"no extract_*.parquet in {args.log_dir}")
    log = pl.concat([_read_log(p) for p in logs])
    m, summary = repair_manifest(
        log,
        args.product,
        created_by=f"extract_archives.py manifest ({getpass.getuser()}); "
        "archive:// urls are not downloadable: plan_moves.py repairs only",
        inputs={"log_dir": str(args.log_dir)},
    )
    header = (
        "Generated by scripts/audit/extract_archives.py. Plan with plan_moves.py repairs\n"
        "(--drs-root = the store root); installs come before archive quarantines."
    )
    dump(m, args.out, header=header)
    out = Path(args.out)
    summary.write_parquet(out.with_suffix(".parquet"))
    counts = summary.group_by("archive_status").len().sort("archive_status")
    n_inst = sum(a.action == "redownload" for a in m.actions)
    n_q = len(m.actions) - n_inst
    print(f"{out}: {n_inst} installs, {n_q} archive quarantines")
    for st, n in counts.iter_rows():
        print(f"  {st}: {n} archives")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("shards", help="list shard dirs (relative to --root)")
    s.add_argument("--root", required=True)
    e = sub.add_parser("extract")
    e.add_argument("--root", required=True, help="archive tree (inside --store-root)")
    e.add_argument("--shard", help="dir relative to --root")
    e.add_argument(
        "--shard-index", type=int, help="index into `shards` (default: array id)"
    )
    e.add_argument("--store-root", required=True)
    e.add_argument("--staging-root", required=True)
    e.add_argument("--log-dir", required=True)
    e.add_argument("--scratch", help="node-local work dir (default $TMPDIR or /tmp)")
    e.add_argument(
        "--no-convert",
        dest="convert",
        action="store_false",
        help="keep the archived format (default: NetCDF4 deflate 1)",
    )
    e.add_argument(
        "--no-compare",
        dest="compare",
        action="store_false",
        help="skip the value check of the NetCDF4 copy",
    )
    e.add_argument(
        "--var-regex",
        default=DEFAULT_VAR_RE,
        help="regex with group `var` for the expected variable ('' to skip)",
    )
    e.add_argument("--nccopy", default="nccopy")
    e.add_argument("--limit", type=int, help="at most N archives")
    e.add_argument("--execute", action="store_true")
    m = sub.add_parser("manifest")
    m.add_argument("--log-dir", required=True)
    m.add_argument("--product", required=True)
    m.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "shards":
        for sh in shards(args.root):
            print(sh)
        return 0
    if args.cmd == "extract":
        return cmd_extract(args)
    return cmd_manifest(args)


if __name__ == "__main__":
    sys.exit(main())
