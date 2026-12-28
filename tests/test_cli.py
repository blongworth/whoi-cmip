"""wcmip: the sbatch lines it builds, dry by default, and agreement with cron."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys

import pytest

from whoi_cmip import cli, paths


@pytest.fixture(autouse=True)
def mail(monkeypatch):
    monkeypatch.setenv("CMIP_NOTIFY_EMAIL", "ops@example.org")


@pytest.fixture
def no_run(monkeypatch):
    def fail(*a, **k):
        raise AssertionError(f"dry run called {a}")

    monkeypatch.setattr(cli.subprocess, "run", fail)


def argv_of(capsys, *args) -> list[str]:
    assert cli.main(list(args)) == 0
    return shlex.split(capsys.readouterr().out.splitlines()[0])


def test_update_matches_the_cron_line(capsys, no_run):
    """Same options as the weekly line in schedule.cron."""
    got = argv_of(capsys, "update", "era5t", "--mode", "refresh", "--expire", "execute")
    cron = (cli.REPO / "slurm/schedule.cron").read_text().splitlines()
    (line,) = [ln for ln in cron if ln[:1].isdigit() and "update_era5t" in ln]
    line = line.replace("@LOGS@", str(paths.LOGS)).replace("@MAIL@", "ops@example.org")
    words = shlex.split(line.replace(r"\%", "%"))
    want = words[words.index("sbatch") : words.index(">>")]
    assert sorted(got) == sorted(want)


def test_update_product(capsys, no_run):
    got = argv_of(capsys, "update", "era5", "--stamp", "2027-01-08")
    assert "--export=ALL,PRODUCT=era5,STAMP=2027-01-08" in got
    assert got[-1] == "slurm/update_product.sbatch"
    # the job mails END too: don't override it
    assert not any(a.startswith("--mail-type") for a in got)


def test_mail_type_added_where_the_job_has_none(capsys, no_run):
    assert "--mail-type=FAIL" in argv_of(capsys, "catalog", "build", "cmip6")


@pytest.mark.parametrize(
    ("args", "msg"),
    [
        (["update", "nope"], "no manifests/products/nope.yaml"),
        (["update", "era5", "--expire", "execute"], "era5t only"),
        (["update", "era5", "--plan-args", "--group a,b"], "comma"),
        (["catalog", "build", "nope"], "not in manifests/catalogs.yaml"),
        (["run", "nope"], "no script nope"),
    ],
)
def test_refuses(capsys, no_run, args, msg):
    assert cli.main(args) == 1
    assert msg in capsys.readouterr().err


@pytest.mark.parametrize("args", [["update", "era5"], ["site"], ["vocab"]])
def test_refuses_without_mail_address(monkeypatch, capsys, no_run, args):
    monkeypatch.delenv("CMIP_NOTIFY_EMAIL")
    assert cli.main(args) == 1
    assert "CMIP_NOTIFY_EMAIL" in capsys.readouterr().err


@pytest.mark.parametrize("cmd", ["site", "holdings", "vocab"])
def test_dry_by_default(capsys, no_run, cmd):
    assert cli.main([cmd]) == 0
    assert "DRY RUN" in capsys.readouterr().out


def test_submit_runs_from_the_checkout_and_chains(monkeypatch, capsys):
    """Jobs cd to SLURM_SUBMIT_DIR, so sbatch must be called from the repo."""
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw["cwd"]))
        return subprocess.CompletedProcess(cmd, 0, stdout=f"{100 + len(calls)}\n")

    monkeypatch.setattr(cli.subprocess, "run", run)
    assert cli.main(["vocab", "--submit"]) == 0
    (scan, cwd), (build, _) = calls
    assert cwd == cli.REPO
    assert any(re.fullmatch(r"--array=0-\d+", a) for a in scan)
    assert f"--output={paths.LOGS}/%x_%A_%a.out" in scan
    assert "--dependency=afterok:101" in build


def test_run_dir_does_not_reuse(monkeypatch, tmp_path):
    monkeypatch.setattr(cli.paths, "UPDATES", tmp_path)
    first = cli.run_dir("era5", "catalog")
    first.mkdir(parents=True)
    assert cli.run_dir("era5", "catalog").name == first.name + "-2"


def test_pull_refuses_while_a_job_runs():
    here = f"12|update_era5t|{cli.REPO}\n13|other|/somewhere/else"
    assert cli.running_here(here) == ["12 update_era5t"]
    assert cli.running_here("") == []
    with pytest.raises(cli.CliError, match="squeue"):
        cli.running_here(None)


def test_logs(capsys, tmp_path):
    (tmp_path / "update_era5t_7.out").write_text("a\nb\nc\n")
    assert cli.main(["logs", "era5t", "-n", "2", "--dir", str(tmp_path)]) == 0
    assert capsys.readouterr().out.endswith("b\nc\n")


@pytest.mark.parametrize(
    "args",
    [
        [],
        *(
            [c]
            for c in [
                "status",
                "logs",
                "update",
                "catalog",
                "vocab",
                "site",
                "run",
                "pull",
            ]
        ),
    ],
)
def test_help(capsys, args):
    with pytest.raises(SystemExit) as e:
        cli.main([*args, "--help"])
    assert e.value.code == 0


@pytest.mark.parametrize("args", [["run", "plan_moves"], ["catalog", "promote"]])
def test_passes_options_through(monkeypatch, args):
    got = []
    monkeypatch.setattr(cli, "_run_script", lambda rel, a: got.append((rel, a)) or 0)
    assert cli.main([*args, "--name", "x", "--help"]) == 0
    assert got[0][1] == ["--name", "x", "--help"]


def test_entry_point():
    r = subprocess.run(
        [sys.executable, "-m", "whoi_cmip.cli", "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "usage: wcmip" in r.stdout


def test_every_job_sets_umask():
    jobs = [*cli.REPO.glob("slurm/*.sbatch"), cli.REPO / "scripts/audit/du_shard.sh"]
    assert len(jobs) > 10
    assert [p.name for p in jobs if "\numask 002" not in p.read_text()] == []


def test_identity(monkeypatch):
    from whoi_cmip import identity

    monkeypatch.setattr(identity.getpass, "getuser", lambda: "svc")
    monkeypatch.delenv("SUDO_USER", raising=False)
    assert identity.who() == "svc"
    monkeypatch.setenv("SUDO_USER", "person")
    assert identity.who() == "svc (for person)"
    monkeypatch.setenv("SUDO_USER", "root")
    assert identity.who() == "svc"


def test_fix_modes(tmp_path, capsys):
    import grp
    import os

    import fix_modes

    d = tmp_path / "tree"
    d.mkdir()
    f = d / "f.nc"
    f.write_text("x")
    (d / "link").symlink_to(f)
    d.chmod(0o755)
    f.chmod(0o744)
    log = tmp_path / "moves.jsonl"
    log.write_text(
        json.dumps({"op": "move", "phase": "done", "dst": str(f)})
        + "\n"
        + json.dumps({"op": "move", "phase": "start", "dst": "/not/finished"})
        + "\n"
    )
    group = grp.getgrgid(os.stat(d).st_gid).gr_name
    base = ["--group", group, "--tree", str(d), "--log", str(log)]
    mtime = f.stat().st_mtime_ns
    assert fix_modes.main(base) == 0
    assert f.stat().st_mode & 0o7777 == 0o744  # dry run
    assert "change=2" in capsys.readouterr().out
    assert fix_modes.main([*base, "--execute"]) == 0
    assert f.stat().st_mode & 0o7777 == 0o764  # bits added, none removed
    assert d.stat().st_mode & 0o7777 == 0o2775
    assert f.stat().st_mtime_ns == mtime
    assert fix_modes.main(base) == 0
    assert "ok=2" in capsys.readouterr().out
