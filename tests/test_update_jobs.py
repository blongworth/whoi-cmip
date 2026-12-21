"""Run slurm/update_era5t.sbatch and slurm/update_product.sbatch end to end
with every Python step stubbed (tests/update_job_stub.py): which steps run,
in what order, with which flags, the exit code and report.md."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
STUB = REPO / "tests" / "update_job_stub.py"


def _bash() -> str | None:
    bash = shutil.which("bash")
    if not bash:
        return None
    out = subprocess.run(
        [bash, "--version"], check=False, capture_output=True, text=True
    ).stdout
    m = re.search(r"version (\d+)\.(\d+)", out)
    # the jobs expand empty arrays under set -u: bash >= 4.4 (hydra, CI)
    return bash if m and (int(m[1]), int(m[2])) >= (4, 4) else None


BASH = _bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash >= 4.4")


class Run:
    def __init__(self, proc: subprocess.CompletedProcess, root: Path, run_dir: Path):
        self.rc = proc.returncode
        self.out = proc.stdout + proc.stderr
        self.run_dir = run_dir
        self.live = root / "catalog" / "live"
        lines = (root / "stub.log").read_text().splitlines()
        self.calls = [json.loads(ln) for ln in lines]
        report = run_dir / "report.md"
        self.report = report.read_text() if report.exists() else ""

    @property
    def steps(self) -> list[str]:
        return [c[0] for c in self.calls]

    def args(self, step: str) -> list[str]:
        (call,) = [c for c in self.calls if c[0] == step]
        return call[1:]


def run_job(tmp_path: Path, job: str, live: bool = True, **env: str) -> Run:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, extra in (("uv", ""), ("date", " --date")):
        shim = bin_dir / name
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{STUB}"{extra} "$@"\n')
        shim.chmod(0o755)
    root = tmp_path / "proj"
    live_dir = root / "catalog" / "live"
    live_dir.mkdir(parents=True)
    product = "era5t" if "era5t" in job else env.get("PRODUCT", "era5")
    if live:
        for suffix in (".csv", "_invalid.parquet", ".json"):
            (live_dir / f"whoi_{product}{suffix}").write_text("old\n")
    full_env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "SLURM_SUBMIT_DIR": str(REPO),
        "STUB_LOG": str(root / "stub.log"),
        "STORE": str(root / "data"),
        "STAGING": str(root / "staging"),
        "QUARANTINE": str(root / "quarantine"),
        "RUNS": str(root / "updates"),
        "CATALOG": str(root / "catalog"),
        "STAMP": "test",
        **env,
    }
    (root / "stub.log").touch()
    proc = subprocess.run(
        [BASH, str(REPO / job)],
        env=full_env,
        capture_output=True,
        text=True,
        check=False,
    )
    return Run(proc, root, root / "updates" / product / "test")


ERA5T = "slurm/update_era5t.sbatch"
PRODUCT = "slurm/update_product.sbatch"


# --- update_era5t.sbatch -------------------------------------------------------


def test_era5t_weekly_run(tmp_path):
    r = run_job(tmp_path, ERA5T, MODE="refresh", EXPIRE="execute", STUB_DELETED="3")
    assert r.rc == 0, r.out
    assert r.steps == [
        "plan_product.py",
        "download_product.py",
        "plan_moves.py",
        "apply_moves.py",
        "compare_refresh.py",
        "plan_moves.py",
        "expire_rolling.py",
        "build_catalog.py",
        "check_catalog.py",
        "promote_catalog.py",
        "rolling_newest.py",
    ]
    assert "--refresh" in r.args("plan_product.py")
    assert "--month-requests" in r.args("download_product.py")
    replace = next(c for c in r.calls if c[:2] == ["plan_moves.py", "replace"])
    assert replace[replace.index("--fetch") + 1].endswith("fetch-differs.yaml")
    assert "--execute" in r.args("expire_rolling.py")
    assert "--allow-drop" in r.args("promote_catalog.py")
    assert "--include-disabled" in r.args("build_catalog.py")
    before = r.run_dir / "catalog" / "live-before"
    assert sorted(p.name for p in before.iterdir()) == [
        "whoi_era5t.csv",
        "whoi_era5t.json",
        "whoi_era5t_invalid.parquet",
    ]
    assert "- additions: installed" in r.report
    assert "- expiry (execute): 3 deleted" in r.report
    assert "- catalog promoted: 1" in r.report
    assert "STALE" not in r.report


def test_era5t_defaults_are_refresh_and_dry_expiry(tmp_path):
    r = run_job(tmp_path, ERA5T)
    assert r.rc == 0, r.out
    assert "--refresh" in r.args("plan_product.py")
    assert "--execute" not in r.args("expire_rolling.py")
    assert "- expiry (dry): 0 deleted" in r.report


def test_era5t_update_mode_skips_refresh(tmp_path):
    r = run_job(tmp_path, ERA5T, MODE="daily")
    assert r.rc == 0, r.out
    assert "--refresh" not in r.args("plan_product.py")
    assert "compare_refresh.py" not in r.steps
    replace = next(c for c in r.calls if c[:2] == ["plan_moves.py", "replace"])
    assert replace[replace.index("--fetch") + 1].endswith("/fetch.yaml")


def test_era5t_nothing_planned(tmp_path):
    r = run_job(tmp_path, ERA5T, STUB_ITEMS="0")
    assert r.rc == 0, r.out
    assert r.steps == ["plan_product.py", "expire_rolling.py", "rolling_newest.py"]
    assert "- catalog promoted: 0" in r.report


def test_era5t_not_approved_installs_nothing(tmp_path):
    r = run_job(tmp_path, ERA5T, STUB_APPROVE="0")
    assert r.rc == 0, r.out
    assert "apply_moves.py" not in r.steps
    assert "build_catalog.py" not in r.steps  # nothing installed or deleted
    assert "- additions: NOT approved" in r.report


def test_era5t_download_failure_exits_1(tmp_path):
    r = run_job(tmp_path, ERA5T, STUB_DOWNLOAD_RC="3")
    assert r.rc == 1
    assert "- download exit code: 3" in r.report


def test_era5t_refresh_difference_exits_1(tmp_path):
    r = run_job(tmp_path, ERA5T, STUB_DIFFERS="2", STUB_REPLACE="2")
    assert r.rc == 1
    assert "- replacement moves waiting for review: 2" in r.report
    assert "promote_catalog.py" in r.steps  # additions still go live


def test_era5t_failed_check_keeps_live(tmp_path):
    r = run_job(tmp_path, ERA5T, STUB_CHECK_RC="1")
    assert r.rc == 1
    assert "promote_catalog.py" not in r.steps
    assert (r.live / "whoi_era5t.json").read_text() == "old\n"
    assert "check_catalog failed" in r.out
    assert "- catalog promoted: 0" in r.report


def test_era5t_promote_refused_exits_1(tmp_path):
    r = run_job(tmp_path, ERA5T, STUB_PROMOTE_RC="1")
    assert r.rc == 1
    assert "promote_catalog refused" in r.out


def test_era5t_no_live_catalog_is_not_promoted(tmp_path):
    r = run_job(tmp_path, ERA5T, live=False)
    assert r.rc == 0, r.out
    assert "--previous" not in r.args("check_catalog.py")
    assert "promote_catalog.py" not in r.steps
    assert "first promotion is by hand" in r.out


def test_era5t_expiry_problem_exits_1(tmp_path):
    r = run_job(tmp_path, ERA5T, STUB_EXPIRE_RC="1")
    assert r.rc == 1


def test_era5t_stale_store_exits_1(tmp_path):
    r = run_job(tmp_path, ERA5T, STUB_NEWEST="2026-01-01")
    assert r.rc == 1
    assert "2026-01-01 **STALE**" in r.report


@pytest.mark.parametrize(("var", "value"), [("MODE", "weekly"), ("EXPIRE", "yes")])
def test_era5t_rejects_bad_settings(tmp_path, var, value):
    r = run_job(tmp_path, ERA5T, **{var: value})
    assert r.rc == 2
    assert r.steps == []


# --- update_product.sbatch -----------------------------------------------------


def test_product_run(tmp_path):
    r = run_job(tmp_path, PRODUCT, PRODUCT="era5")
    assert r.rc == 0, r.out
    assert r.steps == [
        "plan_product.py",
        "download_product.py",
        "plan_moves.py",
        "apply_moves.py",
        "plan_moves.py",
        "build_catalog.py",
        "check_catalog.py",
        "promote_catalog.py",
    ]
    assert "--allow-drop" not in r.args("promote_catalog.py")
    assert "- catalog promoted: 1" in r.report
    assert (r.run_dir / "catalog" / "live-before" / "whoi_era5.json").exists()


def test_product_not_approved_builds_nothing(tmp_path):
    r = run_job(tmp_path, PRODUCT, STUB_APPROVE="0")
    assert r.rc == 0, r.out
    assert r.steps == [
        "plan_product.py",
        "download_product.py",
        "plan_moves.py",
        "plan_moves.py",
    ]
    assert "- additions: NOT approved" in r.report


def test_product_download_failure_is_the_exit_code(tmp_path):
    r = run_job(tmp_path, PRODUCT, STUB_DOWNLOAD_RC="3", STUB_APPROVE="0")
    assert r.rc == 3
    assert "- download exit code: 3" in r.report


def test_product_failed_check_keeps_live(tmp_path):
    r = run_job(tmp_path, PRODUCT, STUB_CHECK_RC="1")
    assert r.rc == 1
    assert "promote_catalog.py" not in r.steps
    assert (r.live / "whoi_era5.json").read_text() == "old\n"


def test_product_nothing_planned(tmp_path):
    r = run_job(tmp_path, PRODUCT, STUB_ITEMS="0")
    assert r.rc == 0, r.out
    assert r.steps == ["plan_product.py"]
