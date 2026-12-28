"""Undo moves recorded in a move log, newest first. DRY RUN unless --execute.

Moves each dst back to its src (never overwriting) and removes directories
the run created if they're empty. --run-id limits it to one apply run.

Example:
    uv run scripts/rollback_moves.py --log $R/moves.jsonl            # dry run
    uv run scripts/rollback_moves.py --log $R/moves.jsonl --execute
    # the log recorded in a manifest (plan_moves.py --run-dir)
    uv run scripts/rollback_moves.py --manifest manifests/moves/x.yaml
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from whoi_cmip.manifest import MoveManifest, load
from whoi_cmip.movelog import MoveError, MoveLog, plan_rollback, rollback


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--log", help="move log written by apply_moves.py")
    src.add_argument("--manifest", help="move manifest that records its log")
    ap.add_argument("--run-id", help="only undo this run (see the log)")
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args(argv)

    path = args.log or load(args.manifest, MoveManifest).log
    if path is None:
        ap.error(f"{args.manifest} records no move log: pass --log")
    log = MoveLog(Path(path))
    if not log.path.exists():
        ap.error(f"no log at {log.path}")
    rp = plan_rollback(log, args.run_id)
    print(
        f"{'EXECUTE' if args.execute else 'DRY RUN'}: undo {len(rp.unmoves)} moves, "
        f"remove up to {len(rp.rmdirs)} dirs, problems={len(rp.problems)}"
    )
    for msg in rp.problems[:50]:
        print("  PROBLEM", msg)
    if not args.execute:
        for src, dst in rp.unmoves[:20]:
            print(f"  would undo: {dst} -> {src}")
        return 0
    try:
        rollback(log, execute=True, run_id=args.run_id)
    except MoveError as exc:
        print(f"REFUSED/STOPPED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
