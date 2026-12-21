"""Stand-in for ``uv`` (and GNU ``date``) when tests run the update jobs.

tests/test_update_jobs.py puts shims named ``uv`` and ``date`` first on PATH
that exec this file. ``uv run --frozen scripts/<name>.py ...`` logs the call
to $STUB_LOG (one JSON list per line) and writes what the next step reads,
using the real manifest classes so the jobs' greps see the real format.
Behavior is set by STUB_* environment variables (defaults: a clean run).
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from whoi_cmip.manifest import FetchItem, FetchManifest, Move, MoveManifest, dump

NOW = datetime(2026, 12, 21, tzinfo=UTC)


def env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def opt(args: list[str], name: str) -> str | None:
    return args[args.index(name) + 1] if name in args else None


def fetch(path: str, n: int) -> None:
    items = [
        FetchItem(
            url=f"https://example.org/f{i}.nc", rel_path=f"v/f{i}.nc", size_bytes=1
        )
        for i in range(n)
    ]
    dump(
        FetchManifest(
            created=NOW, created_by="stub", product="p", spec="s", items=items
        ),
        path,
    )


def moves(path: str, n: int, approved_by: str | None) -> None:
    mv = [Move(src=f"/s/f{i}.nc", dst=f"/d/f{i}.nc", kind="install") for i in range(n)]
    dump(
        MoveManifest(
            created=NOW,
            created_by="stub",
            description="stub",
            approved_by=approved_by,
            approved_on=NOW.date() if approved_by else None,
            moves=mv,
        ),
        path,
    )


def script(name: str, a: list[str]) -> int:
    if name == "plan_product.py":
        fetch(opt(a, "--fetch-out"), env_int("STUB_ITEMS", 2))
        Path(opt(a, "--out") + ".md").write_text("plan\n")
        return 0
    if name == "download_product.py":
        return env_int("STUB_DOWNLOAD_RC", 0)
    if name == "plan_moves.py" and a[0] == "install":
        ok = os.environ.get("STUB_APPROVE", "1") == "1"
        moves(
            opt(a, "--out"), 2, "auto (auto_install: additions; stub)" if ok else None
        )
        return 0
    if name == "plan_moves.py" and a[0] == "replace":
        moves(opt(a, "--out"), env_int("STUB_REPLACE", 0), None)
        return 0
    if name == "apply_moves.py":
        Path(opt(a, "--log")).write_text("{}\n")
        return 0
    if name == "compare_refresh.py":
        fetch(opt(a, "--differs-out"), env_int("STUB_DIFFERS", 0))
        Path(opt(a, "--out") + ".md").write_text("refresh\n")
        return 1 if env_int("STUB_DIFFERS", 0) else 0
    if name == "expire_rolling.py":
        Path(opt(a, "--out") + ".md").write_text("expire\n")
        n = env_int("STUB_DELETED", 0)
        if "--execute" in a and n:
            Path(opt(a, "--log")).write_text("{}\n" * n)
        return env_int("STUB_EXPIRE_RC", 0)
    if name == "build_catalog.py":
        out = Path(opt(a, "--out"))
        out.mkdir(parents=True, exist_ok=True)
        prod = opt(a, "--product")
        for suffix in (".csv", "_invalid.parquet", ".json"):
            (out / f"whoi_{prod}{suffix}").write_text("new\n")
        return 0
    if name == "check_catalog.py":
        Path(opt(a, "--report")).write_text("{}\n")
        return env_int("STUB_CHECK_RC", 0)
    if name == "promote_catalog.py":
        return env_int("STUB_PROMOTE_RC", 0)
    print(f"stub: unexpected script {name}", file=sys.stderr)
    return 99


def uv(argv: list[str]) -> int:
    assert argv[:2] == ["run", "--frozen"], argv
    target, a = argv[2], argv[3:]
    with open(os.environ["STUB_LOG"], "a") as log:
        log.write(json.dumps([Path(target).name, *a]) + "\n")
    if target == "python":  # the job's inline freshness check
        sys.stdin.read()
        print(
            os.environ.get(
                "STUB_NEWEST", (date.today() - timedelta(days=7)).isoformat()
            )
        )
        return 0
    return script(Path(target).name, a)


def gnu_date(argv: list[str]) -> int:
    """The forms the jobs use: [-u] [-d "-N days"] +FORMAT."""
    d = datetime.now(UTC)
    if "-d" in argv:
        n, unit = argv[argv.index("-d") + 1].split()
        assert unit == "days", argv
        d += timedelta(days=int(n))
    fmt = next(x for x in argv if x.startswith("+"))[1:]
    print(d.strftime(fmt))
    return 0


if __name__ == "__main__":
    if sys.argv[1] == "--date":
        sys.exit(gnu_date(sys.argv[2:]))
    sys.exit(uv(sys.argv[1:]))
