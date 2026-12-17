"""Install the scheduled jobs (manifests/schedule.yaml) in this account's scrontab or crontab.

Backend (--backend, default auto): Slurm's scrontab where the cluster allows
it (preferred: the scheduler runs it, on no particular node), else the
account's cron on the login node it is installed on. On hydra scrontab is
disabled and cron runs only on hydra-l1 (2026-12-17), so install there. Each
entry only submits an sbatch job; the work runs on a compute node.

Runs on a login node in seconds. Dry run by default: prints the
preflight, the block it would install and a diff against `scrontab -l` /
`crontab -l`.

    uv run scripts/setup_schedule.py                       # dry run, all enabled jobs
    uv run scripts/setup_schedule.py --only era5t-weekly
    uv run scripts/setup_schedule.py --install [--only ...]  # write the block
    uv run scripts/setup_schedule.py --remove                # take the block out

The script owns only its marked block; the account's other scrontab lines are
left alone, and re-running replaces the block. Entries use absolute paths (this
checkout, sbatch, uv) and cd to the checkout first, so run it from the checkout
the jobs should use: not a .worktrees/ checkout, and with no uncommitted
changes to tracked files (jobs run committed code).

Preflight (each pass/fail; --install refuses on any fail): scrontab or
crontab, sbatch and uv on PATH; for cron, crond running on this node; `uv sync --frozen` works; logs/ writable; for jobs that need
it, ~/.cdsapirc exists with mode 600 (stat only: never read or printed) and
the CDS answers; write access to the product's store, run and staging dirs
and the live catalog dir. The CDS licences can't be checked here: accept the
four ERA5 dataset licences on a new account (docs/era5-plan.md 0a).

Moving to another account (e.g. a service account): run --install there,
then --remove on the old account, then read the next run's report.md.
"""

from __future__ import annotations

import argparse
import difflib
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from whoi_cmip.manifest import (
    ProductManifest,
    ScheduledJob,
    ScheduleManifest,
    load,
)

BEGIN = "# >>> whoi-cmip schedule (managed by scripts/setup_schedule.py) >>>"
END = "# <<< whoi-cmip schedule (managed by scripts/setup_schedule.py) <<<"
CDS_URL = "https://cds.climate.copernicus.eu/"
STORE = "/proj/cmip6/data"
RUNS = "/proj/cmip6/updates"
STAGING = "/proj/cmip6/tmp/staging"
CATALOG_LIVE = "/proj/cmip6/catalog/live"

# runner(args, input) -> (exit code, stdout, stderr); stubbed in tests
Runner = Callable[[list[str], str | None], tuple[int, str, str]]


def run_cmd(args: list[str], input: str | None = None) -> tuple[int, str, str]:
    try:
        p = subprocess.run(
            args, check=False, input=input, capture_output=True, text=True, timeout=300
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)
    return p.returncode, p.stdout, p.stderr


TAB_TOOL = {"scrontab": "scrontab", "cron": "crontab"}


def render(
    sched: ScheduleManifest,
    jobs: list[ScheduledJob],
    repo: Path,
    tools: dict[str, str],
    backend: str = "scrontab",
    host: str | None = None,
) -> str:
    """The managed block: per job a comment, the #SCRON options (scrontab
    only) and the line. cron lines log to logs/cron.log; % is escaped."""
    path = ":".join(sorted({str(Path(t).parent) for t in tools.values()}))
    lines = [BEGIN, f"# repo: {repo}"]
    if backend == "cron":
        lines.append(f"# host: {host or socket.gethostname()} (cron runs only here)")
    for j in jobs:
        cmd = tools["sbatch"] + j.command[len("sbatch") :]
        line = f"{j.cron} cd {repo} && mkdir -p logs && PATH={path}:$PATH {cmd}"
        if backend == "cron":
            line = line.replace("%", "\\%") + f" >> {repo}/logs/cron.log 2>&1"
            opts = []
        else:
            opts = [
                *(f"#SCRON {o}" for o in sched.scron_options),
                f"#SCRON --job-name=scron-{j.name}",
            ]
        lines += [f"# {j.name}" + (f": {j.note}" if j.note else ""), *opts, line]
    lines.append(END)
    return "\n".join(lines) + "\n"


def strip_block(text: str) -> str:
    """``text`` without the managed block (other lines kept as they are)."""
    out, inside = [], False
    for line in text.splitlines(keepends=True):
        if line.rstrip("\n") == BEGIN:
            inside = True
            continue
        if line.rstrip("\n") == END:
            inside = False
            continue
        if not inside:
            out.append(line)
    if inside:
        raise ValueError("managed block has no end marker: fix the scrontab by hand")
    return "".join(out)


def with_block(current: str, block: str | None) -> str:
    rest = strip_block(current)
    if block is None:
        return rest
    if rest and not rest.endswith("\n"):
        rest += "\n"
    return rest + block


def detect_backend(runner: Runner) -> str:
    """scrontab if Slurm allows it for this account, else cron."""
    rc, out, err = runner(["scrontab", "-l"], None)
    msg = (err + out).lower()
    return "scrontab" if rc == 0 or "no crontab" in msg else "cron"


def current_tab(runner: Runner, tool: str = "scrontab") -> str:
    rc, out, err = runner([tool, "-l"], None)
    if rc != 0:
        if "no crontab" in (err + out).lower() or not (err + out).strip():
            return ""
        raise RuntimeError(f"{tool} -l failed: {err.strip()}")
    return out


def _writable(path: str) -> bool:
    p = Path(path)
    while not p.exists():
        if p.parent == p:
            return False
        p = p.parent
    return os.access(p, os.W_OK)


def preflight(
    jobs: list[ScheduledJob],
    repo: Path,
    runner: Runner,
    which: Callable[[str], str | None] = shutil.which,
    home: Path | None = None,
    backend: str = "scrontab",
) -> tuple[list[tuple[str, bool, str]], dict[str, str]]:
    """[(check, ok, detail)] and the tools found."""
    checks: list[tuple[str, bool, str]] = []
    tools = {}
    tab = TAB_TOOL[backend]
    for t in (tab, "sbatch", "uv"):
        found = which(t)
        checks.append((f"{t} on PATH", found is not None, found or "not found"))
        if found and t != tab:
            tools[t] = found
    if backend == "cron":
        rc, _, _ = runner(["pgrep", "-x", "crond"], None)
        host = socket.gethostname()
        checks.append(("crond running on this node", rc == 0, host))
    in_worktree = ".worktrees" in repo.parts
    checks.append(("repo is not a .worktrees/ checkout", not in_worktree, str(repo)))
    rc, out, _ = runner(
        ["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"],
        None,
    )
    clean = rc == 0 and not out.strip()
    checks.append(
        ("no uncommitted changes to tracked files", clean, "" if clean else out[:200])
    )
    if "uv" in tools:
        rc, _, err = runner(
            [tools["uv"], "sync", "--frozen", "--directory", str(repo)], None
        )
        checks.append(("uv sync --frozen", rc == 0, err.strip()[-200:] if rc else ""))
    checks.append(("logs/ writable", _writable(str(repo / "logs")), str(repo / "logs")))
    if any("cdsapirc" in j.needs for j in jobs):
        rc_file = (home or Path.home()) / ".cdsapirc"
        try:
            mode = stat.S_IMODE(rc_file.stat().st_mode)
            ok, detail = mode == 0o600, f"mode {mode:o}"
        except FileNotFoundError:
            ok, detail = False, "missing"
        checks.append(("~/.cdsapirc exists, mode 600", ok, detail))
        rc, out, _ = runner(
            ["curl", "-sI", "-o", "/dev/null", "-w", "%{http_code}", CDS_URL], None
        )
        code = out.strip()
        checks.append(
            ("CDS reachable", rc == 0 and code[:1] in "23", code or "no answer")
        )
    seen: set[str] = set()
    for j in jobs:
        if j.product is None or j.product in seen:
            continue
        seen.add(j.product)
        m = load(repo / j.product, ProductManifest)
        for what, d in (
            ("store", f"{STORE}/{m.store_prefix}"),
            ("runs", f"{RUNS}/{m.product}"),
            ("staging", f"{STAGING}/{m.product}"),
        ):
            checks.append((f"{m.product} {what} writable", _writable(d), d))
    if seen:
        checks.append(("live catalog writable", _writable(CATALOG_LIVE), CATALOG_LIVE))
    return checks, tools


def install(text: str, runner: Runner, tool: str = "scrontab") -> None:
    with tempfile.NamedTemporaryFile("w", suffix=f".{tool}", delete=False) as f:
        f.write(text)
        name = f.name
    try:
        rc, _, err = runner([tool, name], None)
    finally:
        os.unlink(name)
    if rc != 0:
        raise RuntimeError(f"{tool} failed: {err.strip()}")


def main(
    argv: list[str] | None = None,
    runner: Runner = run_cmd,
    which: Callable[[str], str | None] = shutil.which,
    home: Path | None = None,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--schedule", default="manifests/schedule.yaml")
    ap.add_argument("--repo", help="checkout the jobs run from (default: this one)")
    ap.add_argument("--only", action="append", help="only these job names")
    ap.add_argument(
        "--backend",
        choices=["auto", "scrontab", "cron"],
        default="auto",
        help="auto: scrontab if Slurm allows it, else cron",
    )
    act = ap.add_mutually_exclusive_group()
    act.add_argument("--install", action="store_true", help="write the block")
    act.add_argument("--remove", action="store_true", help="take the block out")
    args = ap.parse_args(argv)

    repo = Path(args.repo or Path(__file__).resolve().parents[1]).resolve()
    sched = load(repo / args.schedule, ScheduleManifest)
    names = {j.name for j in sched.jobs}
    if args.only and (bad := set(args.only) - names):
        ap.error(f"unknown jobs {sorted(bad)}; known: {sorted(names)}")
    jobs = [j for j in sched.jobs if (j.name in args.only if args.only else j.enabled)]
    off = [j.name for j in jobs if not j.enabled]
    if off:
        ap.error(f"disabled in {args.schedule}: {off} (enable them there first)")

    backend = detect_backend(runner) if args.backend == "auto" else args.backend
    tool = TAB_TOOL[backend]
    print(
        f"backend: {backend}"
        + (
            " (scrontab not available here)"
            if args.backend == "auto" and backend == "cron"
            else ""
        )
    )
    try:
        current = current_tab(runner, tool)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1

    if args.remove:
        new = with_block(current, None)
    else:
        checks, tools = preflight(jobs, repo, runner, which, home, backend)
        print("Preflight:")
        for what, ok, detail in checks:
            print(
                f"  [{'ok' if ok else 'FAIL'}] {what}"
                + (f": {detail}" if detail else "")
            )
        print(
            "  [note] CDS licences can't be checked here: on a new account, accept "
            "the four ERA5 dataset licences on the CDS (docs/era5-plan.md 0a)."
        )
        failed = [c for c in checks if not c[1]]
        if not jobs:
            print("no jobs selected")
            return 1
        if failed and args.install:
            print(f"REFUSED: {len(failed)} preflight checks failed", file=sys.stderr)
            return 1
        if "sbatch" not in tools or "uv" not in tools:
            print("sbatch or uv not found: can't render the block", file=sys.stderr)
            return 1
        new = with_block(current, render(sched, jobs, repo, tools, backend))

    diff = "".join(
        difflib.unified_diff(
            current.splitlines(keepends=True),
            new.splitlines(keepends=True),
            f"{tool} (now)",
            f"{tool} (new)",
        )
    )
    print(diff or "no change")
    if not (args.install or args.remove):
        print("DRY RUN: nothing written (--install or --remove to apply)")
        return 0
    if new == current:
        return 0
    install(new, runner, tool)
    print(f"{tool} written")
    print(
        "Handover to another account: run --install there, --remove here, then "
        "read the next run's report.md (/proj/cmip6/updates/<product>/<stamp>/)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
