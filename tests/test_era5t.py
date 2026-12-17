"""ERA5T rolling archive (docs/era5t-plan.md): rolling window, month files,
expver acceptance, edge items, expiry, refresh, schedule setup. Offline:
synthetic new-CDS NetCDFs; the final product is test_cds's ERA5 spec."""

import copy
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

import compare_refresh
import expire_rolling
import plan_product
import polars as pl
import pytest
import setup_schedule
import yaml
from pydantic import ValidationError
from test_cds import (
    DAY,
    SPEC,
    YEAR,
    FakeCds,
    day_times,
    month_times,
    write_cds_nc,
)

from whoi_cmip import cds
from whoi_cmip.download import run
from whoi_cmip.manifest import (
    FetchItem,
    FetchManifest,
    ProductManifest,
    ScheduleManifest,
    load,
)
from whoi_cmip.moves import auto_approvable, plan_install_moves
from whoi_cmip.products import check_fetched

REPO = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 11)  # window 2026-10-01 .. 2026-12-05

TSPEC = {
    "schema_version": 1,
    "product": "era5t",
    "title": "TEST ERA5T",
    "version": "v1",
    "store_dir": "era5t",
    "source": {
        "kind": "cds",
        "window": "rolling",
        "final_lag_months": 3,
        "latency_days": 6,
        "edge_days": 3,
        "expver": "0005",
        "accept_expver": ["0005", "0001"],
    },
    "groups": [
        {
            "remote_dir": "single-levels/6hr",
            "frequency": "6hr",
            "level": "sfc",
            "path_template": "{remote_dir}/{variable}/{file}",
            "file_pattern": "{date:%Y-%m-%d}_{variable}.nc",
            "variables": ["2m_temperature"],
            "cds": {
                "dataset": "reanalysis-era5-single-levels",
                "product_type": "reanalysis",
                "start": "1979-01-01",
                "request": {"time": ["00:00", "06:00", "12:00", "18:00"]},
            },
        },
        {
            "remote_dir": "single-levels/monthly-means",
            "frequency": "mon",
            "level": "sfc",
            "path_template": "{remote_dir}/{variable}/{file}",
            "file_pattern": "{date:%Y-%m}_{variable}.nc",
            "variables": ["2m_temperature"],
            "cds": {
                "dataset": "reanalysis-era5-single-levels-monthly-means",
                "product_type": "monthly_averaged_reanalysis",
                "start": "1979-01-01",
                "request": {"time": "00:00"},
            },
        },
    ],
}
TDAY = "era5t/single-levels/6hr/2m_temperature/{}_2m_temperature.nc"
TMON = "era5t/single-levels/monthly-means/2m_temperature/{}_2m_temperature.nc"


@pytest.fixture
def tspec(tmp_path) -> Path:
    p = tmp_path / "era5t.yaml"
    p.write_text(yaml.safe_dump(TSPEC))
    return p


@pytest.fixture
def fspec(tmp_path) -> Path:
    p = tmp_path / "era5.yaml"
    p.write_text(yaml.safe_dump(SPEC))
    return p


@pytest.fixture
def mt(tspec) -> ProductManifest:
    return load(tspec, ProductManifest)


@pytest.fixture
def mf(fspec) -> ProductManifest:
    return load(fspec, ProductManifest)


# --- manifests ---------------------------------------------------------------


def test_repo_era5t_manifest_matches_era5():
    t = load(REPO / "manifests/products/era5t.yaml", ProductManifest)
    f = load(REPO / "manifests/products/era5.yaml", ProductManifest)
    assert t.source.window == "rolling" and f.source.window == "final"
    assert t.store_prefix == "era5t" and f.store_prefix == "era5/reanalysis"
    assert t.source.accepted_expvers == ["0005", "0001"]
    upd = {g.remote_dir: g.cds_variables for g in f.groups if g.cds is not None}
    got = {g.remote_dir: g.cds_variables for g in t.groups}
    assert got == upd  # the updated ERA5 groups, same variables
    assert len(got["single-levels/1hr"]) == 32
    for g in t.groups:
        fg = next(x for x in f.groups if x.remote_dir == g.remote_dir)
        assert g.cds.dataset == fg.cds.dataset
        assert g.cds.request == fg.cds.request
        assert g.cds_daily or g.cds_monthly


def test_repo_schedule_and_catalog_entry():
    s = load(REPO / "manifests/schedule.yaml", ScheduleManifest)
    by = {j.name: j for j in s.jobs}
    assert by["era5t-weekly"].enabled and by["era5t-weekly"].cron == "0 6 * * 1"
    assert not by["era5-monthly"].enabled
    assert "MODE=refresh,EXPIRE=execute" in by["era5t-weekly"].command
    t = load(REPO / "manifests/products/era5t.yaml", ProductManifest)
    assert t.source.auto_install == "additions"
    cat = yaml.safe_load((REPO / "manifests/catalogs.yaml").read_text())
    entries = next(v for v in cat.values() if isinstance(v, list))
    e = next(x for x in entries if x["name"] == "era5t")
    assert e["root"] == "/proj/cmip6/data/era5t" and e["output"] == "whoi_era5t"


@pytest.mark.parametrize("name", ["era5", "era5t"])
def test_repo_request_names(name):
    """The CDS renamed evaporation to total_evaporation (2026-12-15): the
    request uses the new value, the store path and nc name stay."""
    m = load(REPO / f"manifests/products/{name}.yaml", ProductManifest)
    assert m.source.request_names == {"evaporation": "total_evaporation"}
    assert m.nc_name("evaporation") == "e"
    g = next(g for g in m.groups if g.remote_dir == "single-levels/1hr")
    lo = date(2026, 10, 1) if name == "era5t" else date(2026, 1, 1)
    exp = cds.expected(m, lo, lo).filter(group="single-levels/1hr")
    by = {r["variable_id"]: r for r in exp.iter_rows(named=True)}
    assert set(by) == set(g.cds_variables)
    ev = by["evaporation"]
    assert json.loads(ev["request"])["variable"] == ["total_evaporation"]
    assert "/evaporation/" in ev["rel_path"]
    assert ev["rel_path"].endswith("_evaporation.nc")
    t2m = json.loads(by["2m_temperature"]["request"])["variable"]
    assert t2m == ["2m_temperature"]


def test_request_names_default_and_rejects():
    m = ProductManifest.model_validate(TSPEC)
    assert m.source.request_names == {}
    assert m.source.request_name("anything") == "anything"
    bad = copy.deepcopy(TSPEC)
    bad["source"]["request_names"] = {"no_such_variable": "x"}
    with pytest.raises(ValidationError, match="unknown variables"):
        ProductManifest.model_validate(bad)
    with pytest.raises(ValidationError, match="for cds sources"):
        ProductManifest.model_validate(
            copy.deepcopy(TSPEC)
            | {
                "source": {
                    "kind": "https_index",
                    "base_url": "https://x/",
                    "request_names": {"a": "b"},
                }
            }
        )


@pytest.mark.parametrize(
    "change, msg",
    [
        (
            {
                "source": {
                    "kind": "https_index",
                    "base_url": "https://x/",
                    "window": "rolling",
                }
            },
            "cds sources",
        ),
        (
            {"source": {"kind": "cds", "expver": "0005", "accept_expver": ["0001"]}},
            "include expver",
        ),
        ({"source": {"kind": "cds", "latency_days": -1}}, ">= 0"),
    ],
)
def test_source_rejects(change, msg):
    bad = copy.deepcopy(TSPEC) | change
    with pytest.raises(ValidationError, match=msg):
        ProductManifest.model_validate(bad)


def test_cds_group_rejects_other_date_specs():
    bad = copy.deepcopy(TSPEC)
    bad["groups"][1]["file_pattern"] = "{date:%Y%m}_{variable}.nc"
    with pytest.raises(ValidationError, match="%Y-%m-%d or %Y-%m"):
        ProductManifest.model_validate(bad)


# --- window ------------------------------------------------------------------


@pytest.mark.parametrize(
    "today, want",
    [
        (date(2026, 12, 11), (date(2026, 10, 1), date(2026, 12, 5))),
        (date(2027, 1, 3), (date(2026, 11, 1), date(2026, 12, 28))),
        (date(2026, 3, 1), (date(2026, 1, 1), date(2026, 2, 23))),
    ],
)
def test_rolling_window(today, want):
    assert cds.rolling_window(today, 3, 6) == want


def test_window_for_final_is_unchanged(mf):
    assert cds.window_for(mf, TODAY) == cds.default_window(TODAY, 3)
    assert cds.edge_from(mf, TODAY) is None


def test_expected_month_files(mt):
    exp = cds.expected(mt, *cds.window_for(mt, TODAY))
    mon = exp.filter(group="single-levels/monthly-means")
    assert mon["period"].to_list() == ["2026-10", "2026-11"]
    r = json.loads(mon["request"][0])
    assert r["month"] == ["10"] and "day" not in r and r["year"] == ["2026"]
    assert mon["rel_path"].to_list() == [TMON.format("2026-10"), TMON.format("2026-11")]
    assert set(mon["n_steps"]) == {1}
    days = exp.filter(group="single-levels/6hr")["period"]
    assert days.min() == "2026-10-01" and days.max() == "2026-12-05"
    # a window starting mid-month does not plan that month's file
    mid = cds.expected(mt, date(2026, 10, 2), date(2026, 12, 5))
    assert mid.filter(group="single-levels/monthly-means")["period"].to_list() == [
        "2026-11"
    ]


# --- expver ------------------------------------------------------------------


def test_status_accepts_final_and_preliminary(mt, tmp_path):
    s = tmp_path / "data"
    write_cds_nc(s / TDAY.format("2026-10-01"), day_times(date(2026, 10, 1)), "0005")
    write_cds_nc(s / TDAY.format("2026-10-02"), day_times(date(2026, 10, 2)), "0001")
    write_cds_nc(  # mixed, both accepted (final/ERA5T boundary)
        s / TDAY.format("2026-10-03"),
        day_times(date(2026, 10, 3)),
        ["0001", "0001", "0005", "0005"],
    )
    write_cds_nc(  # mixed with an unaccepted value
        s / TDAY.format("2026-10-04"),
        day_times(date(2026, 10, 4)),
        ["0001", "0001", "0002", "0005"],
    )
    exp = cds.expected(mt, date(2026, 10, 1), date(2026, 10, 4)).filter(
        group="single-levels/6hr"
    )
    st = cds.status(exp, mt, s, check_expver=True)
    assert st["status"].to_list() == [
        "present_ok",
        "present_ok",
        "present_ok",
        "present_preliminary",
    ]


def _titem(rel, d: date, accept=("0005", "0001"), edge=False) -> FetchItem:
    return FetchItem(
        rel_path=rel,
        cds_dataset="d",
        request={"day": [f"{d.day:02d}"]},
        n_steps=4,
        time_first=f"{d}T00:00:00",
        time_last=f"{d}T18:00:00",
        expver="0005",
        accept_expver=list(accept),
        edge=edge,
    )


@pytest.mark.parametrize(
    "ev, ok",
    [
        ("0005", True),
        ("0001", True),
        ("0002", False),
        (["0001", "0001", "0005", "0005"], True),
        (["0001", "0001", "0002", "0005"], False),
    ],
)
def test_check_fetched_accept(tmp_path, ev, ok):
    d = date(2026, 10, 5)
    f = write_cds_nc(tmp_path / "x.nc", day_times(d), ev)
    got = check_fetched(f, _titem("x.nc", d))
    assert (got is None) == ok, got


def test_check_fetched_final_rejects_mix(tmp_path):
    """Final ERA5 (one accepted expver) still rejects a 0001/0005 mix."""
    d = date(2026, 10, 5)
    f = write_cds_nc(tmp_path / "x.nc", day_times(d), ["0001", "0001", "0005", "0005"])
    assert check_fetched(f, _titem("x.nc", d, accept=("0001",))) is not None
    assert not cds.expver_ok(["0001", "0005"], ["0001"])
    assert not cds.expver_ok([], ["0001"])


def test_month_key_splits_edge_days():
    d = [date(2026, 12, k) for k in (1, 2, 3, 4)]
    items = [_titem(f"x{k}.nc", x, edge=k >= 2) for k, x in enumerate(d)]
    keys = [cds.month_key(i) for i in items]
    assert keys[0] == keys[1] != keys[2] == keys[3]


# --- edge --------------------------------------------------------------------


def test_edge_items(mt, tmp_path):
    start, end = cds.window_for(mt, TODAY)
    exp = cds.expected(mt, start, end)
    st = cds.status(exp, mt, tmp_path / "empty")
    items = cds.fetch_items(st, mt, cds.edge_from(mt, end))
    edge = sorted(i.rel_path for i in items if i.edge)
    assert edge == sorted(
        [
            TMON.format("2026-11"),  # ended < 10 days before the window end
            *(TDAY.format(f"2026-12-0{d}") for d in (3, 4, 5)),
        ]
    )
    assert all(i.accept_expver == ["0005", "0001"] for i in items)


def test_edge_failures_are_not_yet_available(tmp_path, mt):
    old, new = date(2026, 12, 1), date(2026, 12, 5)
    items = [
        _titem(TDAY.format(old), old),
        _titem(TDAY.format(new), new, edge=True),
        _titem(TDAY.format(date(2026, 12, 4)), date(2026, 12, 4), edge=True),
    ]
    fm = FetchManifest(
        created=datetime(2026, 12, 11, tzinfo=UTC),
        created_by="t",
        product="era5t",
        spec="x",
        items=items,
    )

    def make(item, target):  # 12-04: the CDS has only 2 of 4 hours so far
        d = date.fromisoformat(item.time_first[:10])
        times = day_times(d)[:2] if d == date(2026, 12, 4) else day_times(d)
        write_cds_nc(target, times, "0005")

    fake = FakeCds(make, fail={TDAY.format(new)})
    stage = tmp_path / "staging"
    res = run(fm, stage, None, execute=True, check=check_fetched, fetcher=fake)
    by = {r.drs_rel_path: r.status for r in res}
    assert by == {
        TDAY.format(old): "downloaded",
        TDAY.format(new): "not_yet_available",
        TDAY.format(date(2026, 12, 4)): "not_yet_available",
    }
    assert not (stage / (TDAY.format(date(2026, 12, 4)) + ".bad")).exists()
    # install: the edge items are deferred, and the additions still auto-approve
    moves, report = plan_install_moves(fm, str(stage), str(tmp_path / "data"))
    assert sorted(report["status"]) == ["deferred", "deferred", "planned"]
    log = pl.DataFrame({"status": list(by.values())})
    assert auto_approvable("additions", moves, report, log) is None
    # a non-edge failure still blocks
    fake2 = FakeCds(make, fail={TDAY.format(old)})
    res = run(
        fm, tmp_path / "s2", None, execute=True, check=check_fetched, fetcher=fake2
    )
    assert {r.status for r in res if r.drs_rel_path == TDAY.format(old)} == {"error"}


# --- expiry ------------------------------------------------------------------


@pytest.fixture
def estore(tmp_path) -> Path:
    """era5t files before and in the window, and the final ERA5 files."""
    s = tmp_path / "data"
    for d in ("2026-09-28", "2026-09-29", "2026-09-30", "2026-10-02"):
        dd = date.fromisoformat(d)
        write_cds_nc(s / TDAY.format(d), day_times(dd), "0005")
    write_cds_nc(s / TMON.format("2026-09"), [datetime(2026, 9, 1)], "0005")
    write_cds_nc(s / TMON.format("2026-10"), [datetime(2026, 10, 1)], "0005")
    # final ERA5: 09-29 final, 09-30 still ERA5T, 09-28 missing; year file
    # holds Jan-Sep final
    write_cds_nc(s / DAY.format("2026-09-29"), day_times(date(2026, 9, 29)))
    write_cds_nc(s / DAY.format("2026-09-30"), day_times(date(2026, 9, 30)), "0005")
    write_cds_nc(s / YEAR.format(2026), month_times(2026, 9))
    # names that are not era5t files
    junk = s / "era5t/single-levels/6hr/2m_temperature/notes.nc"
    junk.write_text("x")
    link = s / TDAY.format("2026-09-01")
    os.symlink(s / DAY.format("2026-09-29"), link)
    return s


def test_expired(mt, mf, estore):
    df = cds.expired(mt, mf, estore, TODAY)
    by = dict(zip(df["rel_path"], df["status"]))
    assert by == {
        TDAY.format("2026-09-28"): "keep_no_final",
        TDAY.format("2026-09-29"): "expire",
        TDAY.format("2026-09-30"): "keep_no_final",
        TDAY.format("2026-10-02"): "keep_in_window",
        TDAY.format("2026-09-01"): "unknown_file",  # symlink
        "era5t/single-levels/6hr/2m_temperature/notes.nc": "unknown_file",
        TMON.format("2026-09"): "expire",
        TMON.format("2026-10"): "keep_in_window",
    }
    detail = dict(zip(df["rel_path"], df["detail"]))
    assert "missing" in detail[TDAY.format("2026-09-28")]
    assert "expver" in detail[TDAY.format("2026-09-30")]
    with pytest.raises(ValueError, match="not a rolling"):
        cds.expired(mf, mf, estore, TODAY)


def test_final_holds_month_needs_that_month(mf, estore):
    held, _, why = cds.final_holds(
        mf, estore, "single-levels/monthly-means", "2m_temperature", "2026-10"
    )
    assert not held and "0 steps" in why


def _expire(tspec, fspec, estore, tmp_path, *extra):
    return expire_rolling.main(
        [
            "--product", str(tspec),
            "--final", str(fspec),
            "--store-root", str(estore),
            "--out", str(tmp_path / "run/expire"),
            "--log", str(tmp_path / "run/expire.jsonl"),
            "--today", TODAY.isoformat(),
            *extra,
        ]
    )  # fmt: skip


def test_expire_cli_dry_run_deletes_nothing(tspec, fspec, estore, tmp_path):
    before = sorted(p for p in estore.rglob("*"))
    assert _expire(tspec, fspec, estore, tmp_path) == 0
    assert sorted(p for p in estore.rglob("*")) == before
    assert "dry run" in (tmp_path / "run/expire.md").read_text()


def test_expire_cli_execute(tspec, fspec, estore, tmp_path):
    assert _expire(tspec, fspec, estore, tmp_path, "--execute") == 0
    assert not (estore / TDAY.format("2026-09-29")).exists()
    assert not (estore / TMON.format("2026-09")).exists()
    for keep in ("2026-09-28", "2026-09-30", "2026-10-02"):
        assert (estore / TDAY.format(keep)).exists()
    assert (estore / TDAY.format("2026-09-01")).is_symlink()
    assert (estore / DAY.format("2026-09-29")).exists()  # ERA5 untouched
    log = [
        json.loads(x) for x in (tmp_path / "run/expire.jsonl").read_text().splitlines()
    ]
    assert {Path(r["path"]).name for r in log} == {
        "2026-09-29_2m_temperature.nc",
        "2026-09_2m_temperature.nc",
    }
    assert all(r["final_path"] and r["size"] > 0 for r in log)


def test_expire_cli_rechecks_before_deleting(
    tspec, fspec, estore, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        cds, "final_holds", lambda *a: (False, None, "final file missing")
    )
    monkeypatch.setattr(
        cds,
        "expired",
        lambda m, mf, s, t: pl.DataFrame(
            [
                {
                    "path": str(estore / TDAY.format("2026-09-29")),
                    "rel_path": TDAY.format("2026-09-29"),
                    "group": "single-levels/6hr",
                    "variable_id": "2m_temperature",
                    "period": "2026-09-29",
                    "size": 1,
                    "final_path": None,
                    "status": "expire",
                    "detail": None,
                }
            ],
            schema=cds.EXPIRY_SCHEMA,
        ),
    )
    assert _expire(tspec, fspec, estore, tmp_path, "--execute") == 1
    assert (estore / TDAY.format("2026-09-29")).exists()


def test_expire_cli_cap_and_refusals(tspec, fspec, estore, tmp_path):
    assert _expire(tspec, fspec, estore, tmp_path, "--execute", "--max-files", "1") == 1
    assert (estore / TDAY.format("2026-09-29")).exists()  # nothing deleted
    with pytest.raises(SystemExit):  # the final product as --product
        expire_rolling.main(
            ["--product", str(fspec), "--final", str(fspec), "--store-root",
             str(estore), "--out", str(tmp_path / "x")]
        )  # fmt: skip
    with pytest.raises(SystemExit):  # --execute without --log
        expire_rolling.main(
            ["--product", str(tspec), "--final", str(fspec), "--store-root",
             str(estore), "--out", str(tmp_path / "x"), "--execute"]
        )  # fmt: skip


# --- refresh -----------------------------------------------------------------


def test_refresh_rows_rotate(mt, tmp_path):
    s = tmp_path / "data"
    for d in ("2026-10-01", "2026-10-02", "2026-10-03"):
        write_cds_nc(s / TDAY.format(d), day_times(date.fromisoformat(d)), "0005")
    write_cds_nc(s / TMON.format("2026-10"), [datetime(2026, 10, 1)], "0005")
    exp = cds.expected(mt, date(2026, 10, 1), date(2026, 10, 31))
    st = cds.status(exp, mt, s)
    picks = set()
    for k in range(3):
        r = cds.refresh_rows(st, date(2026, 12, 11 + 7 * k))
        ref = r.filter(status="refresh")["rel_path"].to_list()
        assert TMON.format("2026-10") in ref and len(ref) == 2
        picks |= set(ref)
    assert len(picks) == 4  # three weeks, three different days


def test_compare_refresh(tmp_path, mt):
    s, stage = tmp_path / "data", tmp_path / "staging"
    a, b = date(2026, 10, 1), date(2026, 10, 2)
    for root in (s, stage):
        write_cds_nc(root / TDAY.format(a), day_times(a), "0005")
    write_cds_nc(s / TDAY.format(b), day_times(b), "0005")
    write_cds_nc(stage / TDAY.format(b), day_times(b), "0005", value=281.0)
    assert cds.same_data(stage / TDAY.format(a), s / TDAY.format(a)) is None
    assert "values differ" in cds.same_data(stage / TDAY.format(b), s / TDAY.format(b))
    items = [
        _titem(TDAY.format(d), d).model_copy(
            update={"replaces": True, "reason": "refresh"}
        )
        for d in (a, b)
    ]
    fm = FetchManifest(
        created=datetime(2026, 12, 13, tzinfo=UTC),
        created_by="t",
        product="era5t",
        spec="x",
        items=items,
    )
    f = tmp_path / "fetch.yaml"
    from whoi_cmip.manifest import dump

    dump(fm, f)
    rc = compare_refresh.main(
        ["--fetch", str(f), "--staging-root", str(stage), "--store-root", str(s),
         "--out", str(tmp_path / "refresh"), "--differs-out", str(tmp_path / "d.yaml")]
    )  # fmt: skip
    assert rc == 1
    d = load(tmp_path / "d.yaml", FetchManifest)
    assert [i.rel_path for i in d.items] == [TDAY.format(b)]
    df = pl.read_parquet(tmp_path / "refresh.parquet")
    assert dict(zip(df["rel_path"], df["status"])) == {
        TDAY.format(a): "same",
        TDAY.format(b): "differs",
    }


def test_plan_product_rolling_cli(tspec, fspec, tmp_path, capsys):
    s = tmp_path / "data"
    write_cds_nc(s / TDAY.format("2026-10-01"), day_times(date(2026, 10, 1)), "0005")
    out = tmp_path / "run"
    rc = plan_product.main(
        ["--product", str(tspec), "--store-root", str(s), "--out", str(out / "plan"),
         "--fetch-out", str(out / "fetch.yaml"), "--today", TODAY.isoformat(),
         "--check-expver", "--refresh"]
    )  # fmt: skip
    assert rc == 0
    fm = load(out / "fetch.yaml", FetchManifest)
    reasons = {i.reason for i in fm.items}
    assert reasons == {"missing", "refresh"}
    assert sum(i.edge for i in fm.items) == 4  # 3 days + November month
    assert "rolling window" in (out / "plan.md").read_text()
    with pytest.raises(SystemExit):  # --refresh is for rolling products
        plan_product.main(
            ["--product", str(fspec), "--store-root", str(s), "--out",
             str(out / "p2"), "--refresh", "--today", TODAY.isoformat()]
        )  # fmt: skip


# --- schedule ------------------------------------------------------------------

SCHED = {
    "schema_version": 1,
    "jobs": [
        {
            "name": "era5t-daily",
            "cron": "0 9 * * *",
            "command": "sbatch --export=ALL,MODE=daily slurm/update_era5t.sbatch",
            "needs": ["cdsapirc"],
        },
        {
            "name": "era5-monthly",
            "cron": "0 6 8 * *",
            "command": "sbatch slurm/update_product.sbatch",
            "enabled": False,
        },
    ],
}
FOREIGN = "# mine\n0 1 * * * echo hello\n"


class FakeShell:
    def __init__(self, current="", clean=True, curl="200"):
        self.tab, self.clean, self.curl, self.calls = current, clean, curl, []

    def __call__(self, args, input=None):
        self.calls.append(args)
        if args[:2] == ["scrontab", "-l"]:
            return (0, self.tab, "") if self.tab else (1, "", "no crontab for u")
        if args[0] == "scrontab":
            self.tab = Path(args[1]).read_text()
            return 0, "", ""
        if args[0] == "git":
            return 0, "" if self.clean else " M x.py\n", ""
        if args[0] == "curl":
            return 0, self.curl, ""
        return 0, "", ""  # uv sync


@pytest.fixture
def repo(tmp_path) -> Path:
    r = tmp_path / "checkout"
    (r / "manifests").mkdir(parents=True)
    (r / "manifests/schedule.yaml").write_text(yaml.safe_dump(SCHED))
    return r


@pytest.fixture
def home(tmp_path) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    rc = h / ".cdsapirc"
    rc.write_text("url: x\nkey: not-a-real-key\n")
    rc.chmod(0o600)
    return h


def _which(t):
    return f"/opt/{t}/bin/{t}"


def _setup(repo, home, shell, *args):
    return setup_schedule.main(
        ["--repo", str(repo), *args], runner=shell, which=_which, home=home
    )


def test_schedule_dry_run_writes_nothing(repo, home, capsys):
    shell = FakeShell(FOREIGN)
    assert _setup(repo, home, shell) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "era5t-daily" in out and "era5-monthly" not in out
    assert shell.tab == FOREIGN
    assert "not-a-real-key" not in out


def test_schedule_install_replace_remove(repo, home):
    shell = FakeShell(FOREIGN)
    assert _setup(repo, home, shell, "--install") == 0
    tab = shell.tab
    assert tab.startswith(FOREIGN)
    assert setup_schedule.BEGIN in tab and setup_schedule.END in tab
    line = next(x for x in tab.splitlines() if x.startswith("0 9 * * *"))
    assert f"cd {repo} && " in line
    assert (
        "/opt/sbatch/bin/sbatch --export=ALL,MODE=daily slurm/update_era5t.sbatch"
        in line
    )
    assert "#SCRON --job-name=scron-era5t-daily" in tab
    assert _setup(repo, home, shell, "--install") == 0  # idempotent
    assert shell.tab == tab and tab.count(setup_schedule.BEGIN) == 1
    assert _setup(repo, home, shell, "--remove") == 0
    assert shell.tab == FOREIGN


def test_schedule_preflight_blocks_install(repo, home, capsys):
    (home / ".cdsapirc").chmod(0o644)
    shell = FakeShell(FOREIGN)
    assert _setup(repo, home, shell, "--install") == 1
    assert shell.tab == FOREIGN
    assert "[FAIL] ~/.cdsapirc exists, mode 600: mode 644" in capsys.readouterr().out
    (home / ".cdsapirc").chmod(0o600)
    dirty = FakeShell(FOREIGN, clean=False)
    assert _setup(repo, home, dirty, "--install") == 1
    assert dirty.tab == FOREIGN


def test_schedule_refuses_worktree_and_disabled(tmp_path, repo, home):
    wt = tmp_path / ".worktrees/x"
    wt.parent.mkdir()
    repo.rename(wt)
    shell = FakeShell()
    assert _setup(wt, home, shell, "--install") == 1
    assert shell.tab == ""
    with pytest.raises(SystemExit):
        _setup(wt, home, shell, "--only", "era5-monthly")
    with pytest.raises(SystemExit):
        _setup(wt, home, shell, "--only", "nope")


class FakeCronShell(FakeShell):
    """scrontab disabled (as on hydra); the account's crontab instead."""

    def __init__(self, current="", crond=True, **kw):
        super().__init__(current, **kw)
        self.crond = crond

    def __call__(self, args, input=None):
        self.calls.append(args)
        if args[0] == "scrontab":
            return 1, "", "scrontab: fatal: scrontab is disabled on this cluster"
        if args[0] == "pgrep":
            return (0, "123\n", "") if self.crond else (1, "", "")
        if args[:2] == ["crontab", "-l"]:
            return (0, self.tab, "") if self.tab else (1, "", "no crontab for u")
        if args[0] == "crontab":
            self.tab = Path(args[1]).read_text()
            return 0, "", ""
        return super().__call__(args, input)


def test_schedule_cron_backend_when_scrontab_disabled(repo, home, capsys):
    shell = FakeCronShell(FOREIGN)
    assert _setup(repo, home, shell, "--install") == 0
    assert "backend: cron" in capsys.readouterr().out
    tab = shell.tab
    assert tab.startswith(FOREIGN) and tab.count(setup_schedule.BEGIN) == 1
    assert "#SCRON" not in tab and "# host: " in tab
    line = next(x for x in tab.splitlines() if x.startswith("0 9 * * *"))
    assert f"cd {repo} && " in line
    assert line.endswith(f">> {repo}/logs/cron.log 2>&1")
    assert ["pgrep", "-x", "crond"] in shell.calls
    assert _setup(repo, home, shell, "--remove") == 0
    assert shell.tab == FOREIGN


def test_schedule_cron_needs_crond(repo, home, capsys):
    shell = FakeCronShell(FOREIGN, crond=False)
    assert _setup(repo, home, shell, "--install") == 1
    assert "[FAIL] crond running on this node" in capsys.readouterr().out
    assert shell.tab == FOREIGN


def test_render_cron_escapes_percent(repo):
    sched = ScheduleManifest.model_validate(
        SCHED
        | {
            "jobs": [
                SCHED["jobs"][0]
                | {"command": "sbatch --begin=$(date +%F) slurm/update_era5t.sbatch"}
            ]
        }
    )
    tools = {"sbatch": "/s/sbatch", "uv": "/u/uv"}
    tab = setup_schedule.render(sched, sched.jobs, repo, tools, "cron", "h1")
    assert "+\\%F" in tab and "# host: h1" in tab
    assert "+%F" in setup_schedule.render(sched, sched.jobs, repo, tools)


def test_strip_block_needs_end_marker():
    with pytest.raises(ValueError, match="end marker"):
        setup_schedule.strip_block(f"{setup_schedule.BEGIN}\n0 1 * * * x\n")


def test_reference_from_final_product_and_edge_ignores_window(tspec, fspec, tmp_path):
    s = tmp_path / "data"
    write_cds_nc(s / DAY.format("2026-09-29"), day_times(date(2026, 9, 29)))
    write_cds_nc(s / YEAR.format(2026), month_times(2026, 9))
    out = tmp_path / "run"
    rc = plan_product.main(
        ["--product", str(tspec), "--store-root", str(s), "--out", str(out / "plan"),
         "--fetch-out", str(out / "fetch.yaml"), "--today", TODAY.isoformat(),
         "--window", "2026-11-01", "2026-12-01", "--reference-product", str(fspec)]
    )  # fmt: skip
    assert rc == 0
    fm = load(out / "fetch.yaml", FetchManifest)
    refs = {i.rel_path: i.reference_path for i in fm.items}
    assert refs[TDAY.format("2026-12-01")] == str(s / DAY.format("2026-09-29"))
    assert refs[TMON.format("2026-11")] == str(s / YEAR.format(2026))
    # a --window ending 12-01 is not at the edge (the edge is 12-03..12-05)
    assert not any(i.edge for i in fm.items if "6hr" in i.rel_path)


def test_download_product_builds_the_cds_fetcher(tmp_path, monkeypatch):
    """--execute without an injected fetcher must use cdsapi_fetcher (the
    merra2 merge had dropped it: every CDS download failed with no request)."""
    import download_product

    d = date(2026, 12, 1)
    fm = FetchManifest(
        created=datetime(2026, 12, 11, tzinfo=UTC),
        created_by="t",
        product="era5t",
        spec="x",
        items=[_titem(TDAY.format(d), d, edge=True)],
    )
    from whoi_cmip.manifest import dump

    f = dump(fm, tmp_path / "fetch.yaml")
    made = []

    def fake_fetcher():
        made.append(1)
        return lambda item, target: write_cds_nc(target, day_times(d), "0005")

    monkeypatch.setattr(cds, "cdsapi_fetcher", fake_fetcher)
    log = tmp_path / "log.parquet"
    rc = download_product.main(
        ["--fetch", str(f), "--staging-root", str(tmp_path / "s"), "--log",
         str(log), "--execute"]
    )  # fmt: skip
    assert rc == 0 and made == [1]
    assert pl.read_parquet(log)["status"].to_list() == ["downloaded"]


def test_setup_error_is_not_relabelled(tmp_path):
    d = date(2026, 12, 5)
    fm = FetchManifest(
        created=datetime(2026, 12, 11, tzinfo=UTC),
        created_by="t",
        product="era5t",
        spec="x",
        items=[_titem(TDAY.format(d), d, edge=True)],
    )
    res = run(fm, tmp_path / "s", None, execute=True, check=check_fetched)
    assert [r.status for r in res] == ["error"]
