"""Archive extraction (whoi_cmip.archives, scripts/audit/extract_archives.py) on a
tiny ORAS5-shaped store: <grid>/<var>/<member>/<var>_ORAS5_1m_<year>.tar.gz
holding 12 NetCDF3 monthly files with a ``time_counter`` axis."""

from __future__ import annotations

import io
import shutil
import stat
import tarfile
from pathlib import Path

import extract_archives
import numpy as np
import polars as pl
import pytest
import yaml
from netCDF4 import Dataset

from whoi_cmip.archives import extract_archive, repair_manifest, same_netcdf, shards
from whoi_cmip.manifest import RepairManifest, load
from whoi_cmip.moves import plan_repair_moves

NCCOPY = shutil.which("nccopy")
needs_nccopy = pytest.mark.skipif(NCCOPY is None, reason="no nccopy")
TREE = "ocean_reanalysis/ORAS5/oras5/monthly/oras5"


def nc3(path: Path, var: str, ym: str, value: float = 1.0) -> Path:
    """One monthly NetCDF3 file like ORAS5's (time_counter in seconds)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with Dataset(path, "w", format="NETCDF3_64BIT_OFFSET") as ds:
        ds.title = "SYNTHETIC"
        ds.createDimension("time_counter", None)
        ds.createDimension("y", 3)
        ds.createDimension("x", 4)
        t = ds.createVariable("time_counter", "f8", ("time_counter",))
        t.standard_name = "time"
        t.units = f"seconds since {ym[:4]}-{ym[4:]}-16 00:00:00"
        t.calendar = "gregorian"
        t[:] = [0.0]
        v = ds.createVariable(var, "f4", ("time_counter", "y", "x"), fill_value=1e20)
        v.units = "degC"
        data = np.full((1, 3, 4), value, dtype="f4")
        data[0, 0, 0] = np.nan
        v[:] = data
    return path


def make_archive(
    store: Path,
    grid: str = "ORCA025",
    var: str = "votemper",
    member: str = "opa0",
    year: int = 1995,
    months: range = range(1, 13),
    extra: dict[str, bytes] | None = None,
    bad_time: str | None = None,
) -> Path:
    """Write <tree>/<grid>/<var>/<member>/<var>_ORAS5_1m_<year>.tar.gz."""
    d = store / TREE / grid / var / member
    d.mkdir(parents=True, exist_ok=True)
    src = store.parent / "src" / f"{grid}{var}{member}{year}"
    archive = d / f"{var}_ORAS5_1m_{year}.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        for m in months:
            ym = f"{year}{m:02d}"
            name = f"{var}_ORAS5_1m_{ym}_grid_T_02.nc"
            f = nc3(src / name, var, bad_time if bad_time and m == 1 else ym, value=m)
            tf.add(f, arcname=name)
        for name, data in (extra or {}).items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return archive


@pytest.fixture
def roots(tmp_path):
    store, staging, scratch = (tmp_path / n for n in ("data", "staging", "scratch"))
    for p in (store, staging, scratch):
        p.mkdir()
    return store, staging, scratch


def extract(archive, roots, **kw):
    store, staging, scratch = roots
    kw.setdefault("convert", NCCOPY is not None)
    return extract_archive(archive, store, staging, scratch, **kw)


@needs_nccopy
def test_extract_netcdf4(roots):
    store, staging, scratch = roots
    a = make_archive(store)
    rows = extract(a, roots)
    assert len(rows) == 12
    assert {r["status"] for r in rows} == {"ok"}
    assert {r["archive_status"] for r in rows} == {"ok"}
    r = rows[0]
    staged = Path(r["staged"])
    assert staged == staging / r["rel_path"]
    assert r["rel_path"].startswith(
        f"{TREE}/ORCA025/votemper/opa0/votemper_ORAS5_1m_1995"
    )
    assert r["staged_format"] == "netcdf4"
    assert stat.S_IMODE(staged.stat().st_mode) == 0o644
    with Dataset(staged) as ds:
        assert ds.data_model == "NETCDF4"
        assert ds["votemper"].filters()["zlib"]
    # lossless: same values as the archived file (NaN included)
    raw = scratch / "raw.nc"
    with tarfile.open(a) as tf:
        raw.write_bytes(tf.extractfile(r["member"]).read())
    assert same_netcdf(raw, staged) is None
    assert not list(scratch.glob("x*"))  # work dir removed
    assert not list(staging.rglob("*.part"))
    assert not (store / r["rel_path"]).exists()  # the store is never written


def test_extract_as_archived(roots):
    store, _, _ = roots
    a = make_archive(store, grid="r1x1", var="sosaline", months=range(1, 13))
    rows = extract(a, roots, convert=False)
    assert {r["archive_status"] for r in rows} == {"ok"}
    r = rows[0]
    assert r["staged_format"] == "as_archived"
    assert r["staged_sha256"] == r["raw_sha256"]


def test_same_netcdf_detects_change(tmp_path):
    a = nc3(tmp_path / "a.nc", "v", "199501", value=1.0)
    b = nc3(tmp_path / "b.nc", "v", "199501", value=1.0)
    assert same_netcdf(a, b) is None
    c = nc3(tmp_path / "c.nc", "v", "199501", value=2.0)
    assert same_netcdf(a, c) == "v: values differ"


def test_missing_month_and_bad_time(roots):
    store, _, _ = roots
    a = make_archive(store, months=range(1, 12))
    rows = extract(a, roots, convert=False)
    assert {r["status"] for r in rows} == {"ok"}
    assert {r["archive_status"] for r in rows} == {"months_incomplete"}
    b = make_archive(store, member="opa1", bad_time="199406")
    rows = extract(b, roots, convert=False)
    assert sorted({r["status"] for r in rows}) == ["ok", "time_mismatch"]
    assert {r["archive_status"] for r in rows} == {"failed"}


def test_unsafe_member_is_refused(roots):
    store, staging, _ = roots
    a = make_archive(store, extra={"../../evil.nc": b"x", ".hidden": b"y"})
    rows = extract(a, roots, convert=False)
    bad = [r for r in rows if r["status"] == "bad_member"]
    assert sorted(r["member"] for r in bad) == ["../../evil.nc", ".hidden"]
    assert {r["archive_status"] for r in rows} == {"failed"}
    assert not (staging.parent / "evil.nc").exists()
    assert not list(staging.rglob("evil.nc"))


def test_store_copy_same_or_different(roots):
    store, _, _ = roots
    a = make_archive(store)
    with tarfile.open(a) as tf:
        first = tf.getmembers()[0]
        (a.parent / first.name).write_bytes(tf.extractfile(first).read())
    rows = extract(a, roots, convert=False)
    same = [r for r in rows if r["status"] == "store_same"]
    assert len(same) == 1 and same[0]["store_path"] == str(a.parent / first.name)
    assert {r["archive_status"] for r in rows} == {"ok"}
    (a.parent / first.name).write_bytes(b"not the same")
    rows = extract(a, roots, convert=False)
    assert [r["status"] for r in rows if r["store_path"]] == ["store_differs"]
    assert {r["archive_status"] for r in rows} == {"failed"}


def test_repair_manifest_and_moves(roots):
    store, staging, _ = roots
    good = make_archive(store)
    with tarfile.open(good) as tf:  # one month already unpacked in the store
        first = tf.getmembers()[0]
        (good.parent / first.name).write_bytes(tf.extractfile(first).read())
    bad = make_archive(store, member="opa1", months=range(1, 6))
    log = pl.DataFrame(
        extract(good, roots, convert=False) + extract(bad, roots, convert=False)
    )
    m, summary = repair_manifest(log, "oras5", "test", {})
    kinds = [a.action for a in m.actions]
    assert kinds == ["redownload"] * 12 + ["quarantine"]  # installs first
    assert m.actions[-1].local_path == str(good)
    replaced = [a for a in m.actions if a.reason == "replaces_store_copy"]
    assert len(replaced) == 1 and replaced[0].local_path == str(
        good.parent / first.name
    )
    assert all(a.url.startswith(f"archive://{good}#") for a in m.actions[:12])
    assert summary["in_manifest"].to_list() == [True, False]
    assert summary["archive_status"].to_list() == ["ok", "months_incomplete"]
    # the existing move planner takes it as is
    moves, report = plan_repair_moves(
        m, str(staging), str(store.parent / "q"), str(store), str(store), verify=True
    )
    assert set(report["status"]) == {"planned"}
    assert [mv.kind for mv in moves][:2] == ["quarantine", "install"]  # store copy
    assert moves[-1].kind == "quarantine" and moves[-1].src == str(good)
    assert sum(mv.kind == "install" for mv in moves) == 12
    with pytest.raises(ValueError, match="share a rel_path"):
        repair_manifest(pl.concat([log, log]), "oras5", "test", {})


def test_cli_dry_run_resume_and_manifest(roots, tmp_path, capsys):
    store, staging, scratch = roots
    root = store / TREE
    make_archive(store, grid="r1x1", var="sosaline", year=1995)
    make_archive(store, grid="r1x1", var="sosaline", year=1996)
    assert shards(root) == ["r1x1/sosaline/opa0"]
    logs = tmp_path / "logs"
    base = [
        "extract", "--root", str(root), "--shard", "r1x1/sosaline/opa0",
        "--store-root", str(store), "--staging-root", str(staging),
        "--log-dir", str(logs), "--scratch", str(scratch), "--no-convert",
    ]  # fmt: skip
    assert extract_archives.main(base) == 0
    assert "DRY RUN" in capsys.readouterr().out
    assert not logs.exists() and not list(staging.iterdir())
    assert extract_archives.main([*base, "--execute", "--limit", "1"]) == 0
    assert extract_archives.main([*base, "--execute"]) == 0
    out = capsys.readouterr().out
    assert "1 done, 1 to extract" in out
    log = pl.read_parquet(next(logs.glob("extract_*.parquet")))
    assert log.height == 24 and set(log["archive_status"]) == {"ok"}
    man = tmp_path / "repairs.yaml"
    args = ["manifest", "--log-dir", str(logs), "--product", "oras5", "--out", str(man)]
    assert extract_archives.main(args) == 0
    m = load(man, RepairManifest)
    assert sum(a.action == "quarantine" for a in m.actions) == 2
    assert yaml.safe_load(man.read_text())["actions"][0]["checksum_type"] == "sha256"
    assert man.with_suffix(".parquet").exists()


def test_cli_refuses_staging_in_store(roots, tmp_path):
    store, _, _ = roots
    make_archive(store)
    with pytest.raises(ValueError, match="inside protected"):
        extract_archives.main([
            "extract", "--root", str(store / TREE), "--shard", "ORCA025/votemper/opa0",
            "--store-root", str(store), "--staging-root", str(store / "tmp"),
            "--log-dir", str(tmp_path / "l"),
        ])  # fmt: skip
