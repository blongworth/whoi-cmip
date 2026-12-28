"""Give shared store files their group and modes. DRY RUN unless --execute.

The store is shared by several accounts: files need group sg-cmip6-mgr and
mode 664, directories 2775. Moves are hard links, and Linux normally refuses
to link another account's file unless you may write to it, so a file without
group write can't be moved or quarantined by anyone but its owner.

Only the owner can change a mode, so this changes only what the account
running it owns, and counts the rest. It adds permission bits, never removes
any, and changes no contents or modification times. Symlinks are skipped.

What to look at:
- --tree: walk a small tree (updates/, site/, data/era5t). Do not walk
  data/cmip6 or the whole store.
- --log: move logs (apply_moves.py): the files each one installed and the
  directories it created, without a walk.

Example:
    uv run scripts/audit/fix_modes.py --group sg-cmip6-mgr \\
        --tree /proj/cmip6/updates --tree /proj/cmip6/data/era5t \\
        --log '/proj/cmip6/updates/*/*/moves*.jsonl' --report $R/modes.tsv
"""

from __future__ import annotations

import argparse
import glob
import grp
import itertools
import json
import os
import stat
import sys
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

DIR_BITS = 0o2775
FILE_BITS = 0o664


def walk(root: str) -> Iterator[str]:
    yield root
    for d, dirs, files in os.walk(root):
        for n in (*dirs, *files):
            yield os.path.join(d, n)


def from_log(path: str) -> Iterator[str]:
    """What a log's finished moves left behind, and the directories they made."""
    for line in Path(path).read_text().splitlines():
        e = json.loads(line) if line.strip() else {}
        if e.get("phase") == "done" and e.get("op") == "move":
            yield e["dst"]
        elif e.get("phase") == "done" and e.get("op") == "mkdir":
            yield e["path"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--group", required=True, help="Unix group, e.g. sg-cmip6-mgr")
    ap.add_argument("--tree", action="append", default=[], help="walk this tree")
    ap.add_argument("--log", action="append", default=[], help="move log (glob)")
    ap.add_argument("--report", help="write every finding to this TSV")
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args(argv)
    if not (args.tree or args.log):
        ap.error("nothing to do: give --tree or --log")
    try:
        gid = grp.getgrnam(args.group).gr_gid
    except KeyError:
        ap.error(f"no group {args.group}")
    if missing := [t for t in args.tree if not os.path.isdir(t)]:
        ap.error(f"no such directory: {', '.join(missing)}")
    logs = []
    for pat in args.log:
        found = sorted(glob.glob(pat))
        if not found:
            ap.error(f"no move log matches {pat}")
        logs += found

    uid = os.getuid()
    n: Counter[str] = Counter()
    rows: list[tuple] = []
    seen: set[str] = set()
    failed = 0
    for p in itertools.chain(*map(walk, args.tree), *map(from_log, logs)):
        if p in seen:
            continue
        seen.add(p)
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            n["gone"] += 1  # moved again or expired since
            continue
        isdir = stat.S_ISDIR(st.st_mode)
        if not (isdir or stat.S_ISREG(st.st_mode)):
            n["skipped"] += 1
            continue
        old = stat.S_IMODE(st.st_mode)
        new = old | (DIR_BITS if isdir else FILE_BITS)
        if new == old and st.st_gid == gid:
            n["ok"] += 1
            continue
        action = "change" if st.st_uid == uid else "other owner"
        n[action] += 1
        rows.append((action, st.st_uid, st.st_gid, f"{old:o}", f"{new:o}", p))
        if action == "change" and args.execute:
            try:
                if st.st_gid != gid:
                    os.chown(p, -1, gid)
                os.chmod(p, new)  # after chown, which can clear setgid
            except OSError as exc:
                failed += 1
                print(f"FAILED {p}: {exc}", file=sys.stderr)
    if args.report:
        with open(args.report, "w") as f:
            f.write("action\tuid\tgid\tmode\tnew_mode\tpath\n")
            f.writelines("\t".join(map(str, r)) + "\n" for r in rows)
    for action, _, g, old_s, new_s, p in rows[:20]:
        print(f"  {action}: {old_s} (gid {g}) -> {new_s} (gid {gid})  {p}")
    if len(rows) > 20:
        print(f"  ... {len(rows) - 20} more")
    counts = ", ".join(f"{k}={v}" for k, v in sorted(n.items()))
    mode = "EXECUTE" if args.execute else "DRY RUN"
    print(f"{mode}: {counts}, failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
