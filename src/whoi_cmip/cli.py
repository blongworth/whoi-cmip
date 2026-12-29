"""``wcmip``: the common operations as one command, from any directory.

A thin layer over ``slurm/`` and ``scripts/``: it finds the checkout it is
installed in, calls ``sbatch`` from there (the jobs ``cd`` to the directory
they were submitted from), and adds what is easy to forget by hand: failure
mail, a log in ``/proj/cmip6/logs`` and group-writable output.

Commands that submit jobs print the ``sbatch`` line and do nothing else
unless ``--submit`` is given. Cron does not use this module: its lines in
``slurm/schedule.cron`` call ``sbatch`` directly, so an import error here
can't stop the scheduled job (``tests/test_cli.py`` keeps the two in step).
"""

from __future__ import annotations

import argparse
import getpass
import os
import shlex
import subprocess
import sys
from collections import deque
from datetime import UTC, date, datetime
from pathlib import Path

from whoi_cmip import paths
from whoi_cmip.manifest import CatalogsManifest, load

REPO = Path(__file__).resolve().parents[2]
CATALOGS = "manifests/catalogs.yaml"


class CliError(Exception):
    """A problem to report without a traceback."""


def _export(**env: str | None) -> str:
    """The ``--export`` value. sbatch splits it on commas, so none may be in it."""
    items = {k: v for k, v in env.items() if v}
    if bad := [k for k, v in items.items() if "," in v]:
        raise CliError(f"a comma can't be passed to sbatch --export: {', '.join(bad)}")
    return "--export=" + ",".join(["ALL", *(f"{k}={v}" for k, v in items.items())])


def _mail() -> str:
    mail = os.environ.get("CMIP_NOTIFY_EMAIL")
    if not mail:
        raise CliError(
            "CMIP_NOTIFY_EMAIL is not set, so failure mail would reach no one: "
            "export it in ~/.bashrc"
        )
    return mail


def sbatch_argv(
    job: str, *options: str, array: str | None = None, **env: str | None
) -> list[str]:
    """The ``sbatch`` command for ``slurm/<job>.sbatch``."""
    script = f"slurm/{job}.sbatch"
    argv = ["sbatch", f"--mail-user={_mail()}"]
    # an option here would override the job's own #SBATCH --mail-type
    if "#SBATCH --mail-type" not in (REPO / script).read_text():
        argv.append("--mail-type=FAIL")
    argv.append(f"--output={paths.LOGS}/{'%x_%A_%a.out' if array else '%x_%j.out'}")
    if array:
        argv.append(f"--array={array}")
    return [*argv, *options, _export(**env), script]


def _submit(argv: list[str], submit: bool) -> str:
    """Print the command; with ``submit``, run it and return the job id."""
    print(shlex.join(argv), flush=True)
    if not submit:
        return "JOBID"
    os.umask(0o002)
    out = subprocess.run(
        [argv[0], "--parsable", *argv[1:]],
        cwd=REPO,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout
    job = out.strip().split(";")[0]
    print(f"submitted job {job}")
    return job


def _dry_note(submit: bool) -> None:
    if not submit:
        print("DRY RUN: nothing submitted (--submit to run)")


def _run_script(rel: str, args: list[str]) -> int:
    os.umask(0o002)
    env = {"HDF5_USE_FILE_LOCKING": "FALSE", **os.environ}  # locking fails on VAST
    return subprocess.run(
        [sys.executable, rel, *args], cwd=REPO, env=env, check=False
    ).returncode


def _out(*cmd: str) -> str | None:
    """stdout of a command, or None if it is missing or fails."""
    try:
        r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return None
    return r.stdout.strip() if r.returncode == 0 else None


# --- commands ----------------------------------------------------------------


def update_argv(args: argparse.Namespace) -> list[str]:
    if not (REPO / f"manifests/products/{args.product}.yaml").is_file():
        raise CliError(f"no manifests/products/{args.product}.yaml")
    one = "--dependency=singleton"
    if args.product == "era5t":
        if args.plan_args:
            raise CliError("--plan-args does not apply to era5t")
        return sbatch_argv(
            "update_era5t",
            one,
            MODE=args.mode,
            EXPIRE=args.expire,
            STAMP=args.stamp,
            DOWNLOAD_ARGS=args.download_args,
        )
    if args.mode or args.expire:
        raise CliError("--mode and --expire apply to era5t only")
    return sbatch_argv(
        "update_product",
        one,
        PRODUCT=args.product,
        STAMP=args.stamp,
        PLAN_ARGS=args.plan_args,
        DOWNLOAD_ARGS=args.download_args,
    )


def cmd_update(args: argparse.Namespace) -> int:
    _submit(update_argv(args), args.submit)
    _dry_note(args.submit)
    return 0


def run_dir(scope: str, label: str) -> Path:
    """A new ``updates/<scope>/<date>_<label>``, with -2, -3... if taken."""
    base = Path(paths.UPDATES) / scope / f"{date.today()}_{label}"
    out, n = base, 1
    while out.exists():
        n += 1
        out = base.with_name(f"{base.name}-{n}")
    return out


def cmd_catalog_build(args: argparse.Namespace) -> int:
    names = [p.name for p in load(REPO / CATALOGS, CatalogsManifest).products]
    if args.product and args.product not in names:
        raise CliError(f"{args.product} is not in {CATALOGS}: {', '.join(names)}")
    if args.include_disabled and not args.product:
        raise CliError("--include-disabled needs a product")
    out = run_dir(args.product or "audit", "catalog")
    argv = sbatch_argv(
        "build_catalog",
        PRODUCT=args.product,
        OUT=str(out),
        INCLUDE_DISABLED="1" if args.include_disabled else None,
    )
    _submit(argv, args.submit)
    print(f"output: {out}")
    _dry_note(args.submit)
    return 0


def cmd_vocab(args: argparse.Namespace) -> int:
    n = len(load(REPO / CATALOGS, CatalogsManifest).enabled_outputs)
    scan = sbatch_argv("scan_var_attrs", array=f"0-{n - 1}", OUT=str(paths.VOCAB_CACHE))
    job = _submit(scan, args.submit)
    out = run_dir("audit", "vocab")
    build = sbatch_argv("build_vocab", f"--dependency=afterok:{job}", OUT=str(out))
    _submit(build, args.submit)
    print(f"output: {out}")
    _dry_note(args.submit)
    return 0


def cmd_wrapper(args: argparse.Namespace) -> int:
    """The shell scripts that submit a job or a chain of their own."""
    _mail()
    print(args.script, flush=True)
    if args.submit:
        return subprocess.run([args.script], cwd=REPO, check=False).returncode
    _dry_note(False)
    return 0


def cmd_schedule(args: argparse.Namespace) -> int:
    return subprocess.run(
        ["scripts/schedule.sh", *([args.action] if args.action else [])],
        cwd=REPO,
        check=False,
    ).returncode


def cmd_run(name: str, args: list[str]) -> int:
    stem = name.removesuffix(".py")
    found = {
        p.stem: p.relative_to(REPO)
        for p in [*REPO.glob("scripts/*.py"), *REPO.glob("scripts/audit/*.py")]
    }
    if stem not in found:
        raise CliError(f"no script {name}; one of: {', '.join(sorted(found))}")
    return _run_script(str(found[stem]), args)


def running_here(squeue: str | None) -> list[str]:
    """Jobs submitted from this checkout, from ``squeue -o '%i|%j|%Z'``."""
    if squeue is None:
        raise CliError("squeue failed: can't tell whether a job uses this checkout")
    jobs = [ln.split("|", 2) for ln in squeue.splitlines() if ln.count("|") >= 2]
    return [f"{i} {name}" for i, name, wd in jobs if Path(wd).resolve() == REPO]


def cmd_pull(args: argparse.Namespace) -> int:
    fmt = ["-h", "-t", "R", "-o", "%i|%j|%Z"]
    if jobs := running_here(_out("squeue", "-u", getpass.getuser(), *fmt)):
        # a running job reads scripts/ as it goes
        raise CliError(f"jobs are running from this checkout: {'; '.join(jobs)}")
    if _out("git", "branch", "--show-current") != "main":
        raise CliError(f"{REPO} is not on main")
    for cmd in (
        ["git", "pull", "--ff-only"],
        ["uv", "sync", "--frozen", "--all-groups"],
    ):
        print(shlex.join(cmd), flush=True)
        subprocess.run(cmd, cwd=REPO, check=True)
    print("cron block (wcmip schedule --install if it changed):", flush=True)
    return cmd_schedule(argparse.Namespace(action=None))


def _when(p: Path) -> str:
    return datetime.fromtimestamp(p.stat().st_mtime, UTC).strftime("%Y-%m-%d %H:%MZ")


def _newest(found) -> list[Path]:
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


def cmd_status(args: argparse.Namespace) -> int:
    dirty = _out("git", "status", "--porcelain", "--untracked-files=no")
    head = _out("git", "log", "-1", "--format=%h %cs %s")
    branch = _out("git", "branch", "--show-current") or "(no branch)"
    print(f"checkout  {REPO}")
    print(f"          {branch} {head}{' (uncommitted changes)' if dirty else ''}")
    mask = os.umask(0)
    os.umask(mask)
    print(f"account   {getpass.getuser()}, umask {mask:04o}")
    cron = (_out("crontab", "-l") or "").splitlines()
    lines = [ln.split() for ln in cron if "slurm/" in ln and not ln.startswith("#")]
    print(f"cron      {len(lines)} job line(s) in this account's crontab")
    for words in lines:
        script = next((w for w in words if w.startswith("slurm/")), "?")
        print(f"          {' '.join(words[:5])}  {script}")
    queue = _out("squeue", "-u", getpass.getuser(), "-h", "-o", "%i %j %T %M")
    print("jobs      " + ("squeue not available" if queue is None else queue or "none"))
    print("newest reports")
    for p in _newest(Path(paths.UPDATES).glob("*/*/report.md"))[:4]:
        print(f"          {_when(p)}  {p}")
    print("live catalogs")
    for p in sorted(Path(paths.LIVE).glob("whoi_*.csv")):
        print(f"          {_when(p)}  {p.stem}")
    latest = Path(paths.SITE) / "LATEST"
    print(f"site      {latest.read_text().strip() if latest.is_file() else 'none'}")
    return 0


def cmd_logs(args: argparse.Namespace) -> int:
    root = Path(args.dir)
    if not root.is_dir():
        raise CliError(f"no log directory {root}")
    match = args.match or ""
    found = _newest(p for p in root.iterdir() if p.is_file() and match in p.name)
    if not found:
        raise CliError(f"no log matches {match!r} in {root}")
    if not match:
        for p in found[: args.lines]:
            print(f"{_when(p)}  {p.stat().st_size:>10}  {p.name}")
        return 0
    print(f"==> {found[0]} ({len(found)} match)")
    with open(found[0], errors="replace") as f:
        sys.stdout.writelines(deque(f, maxlen=args.lines))
    return 0


# --- parser ------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="wcmip", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name: str, func, text: str, where=sub, submits: bool = False):
        p = where.add_parser(name, help=text, description=text)
        p.set_defaults(func=func)
        if submits:
            p.add_argument(
                "--submit", action="store_true", help="submit (default: print only)"
            )
        return p

    add("status", cmd_status, "checkout, cron, jobs, latest reports and releases")

    p = add("logs", cmd_logs, "list the newest job logs, or show one")
    p.add_argument("match", nargs="?", help="job id or part of the file name")
    p.add_argument("-n", "--lines", type=int, default=30)
    p.add_argument("--dir", default=str(paths.LOGS))

    p = add("update", cmd_update, "update a CDS product (era5, era5t)", submits=True)
    p.add_argument("product")
    p.add_argument("--stamp", help="resume that run (default: the job's own)")
    p.add_argument("--mode", choices=["refresh", "update"], help="era5t only")
    p.add_argument("--expire", choices=["dry", "execute"], help="era5t only")
    p.add_argument("--plan-args", help="options for plan_product.py, as one string")
    p.add_argument("--download-args", help="options for download_product.py")

    c = sub.add_parser("catalog", help="build or promote a catalog")
    cs = c.add_subparsers(dest="catalog_cmd", required=True)
    p = add("build", cmd_catalog_build, "build and check", where=cs, submits=True)
    p.add_argument("product", nargs="?", help="default: every enabled product")
    p.add_argument("--include-disabled", action="store_true")
    # promote and run are here for --help only: main() passes them through
    cs.add_parser(
        "promote", help="promote_catalog.py: next -> live (dry unless --execute)"
    )

    add("vocab", cmd_vocab, "scan variables and build the vocabulary", submits=True)
    p = add("holdings", cmd_wrapper, "rebuild the store inventory", submits=True)
    p.set_defaults(script="scripts/submit_holdings_build.sh")
    p = add("site", cmd_wrapper, "build and publish the site", submits=True)
    p.set_defaults(script="scripts/submit_site_build.sh")

    p = add("schedule", cmd_schedule, "check the cron block (dry run), or change it")
    g = p.add_mutually_exclusive_group()
    for flag in ("--install", "--remove"):
        g.add_argument(flag, dest="action", action="store_const", const=flag)

    add("pull", cmd_pull, "update this checkout to main, then check the cron block")

    p = sub.add_parser("run", help="run any script in scripts/ from the checkout")
    p.add_argument("script", help="script name, then its own options")
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        # these two hand everything after them to a script, --help included
        if argv[:2] == ["catalog", "promote"]:
            return _run_script("scripts/promote_catalog.py", argv[2:])
        if argv[:1] == ["run"] and len(argv) > 1 and not argv[1].startswith("-"):
            return cmd_run(argv[1], argv[2:])
        args = parser().parse_args(argv)
        return args.func(args)
    except (CliError, FileNotFoundError) as exc:
        print(f"wcmip: {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"wcmip: {shlex.join(exc.cmd)} failed", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
