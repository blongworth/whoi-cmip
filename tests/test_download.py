import download_esgf
import polars as pl
import pytest
from conftest import fname

from whoi_cmip.download import run
from whoi_cmip.manifest import RepairManifest, load


class FakeServer:
    """Serves payloads by filename. ``cut`` makes the next N responses stop
    after that many bytes (a dropped connection); ``no_range`` ignores Range."""

    def __init__(self, payloads, cut=None, no_range=False):
        self.payloads = payloads
        self.cut = cut
        self.no_range = no_range
        self.calls = []

    def __call__(self, url, start):
        self.calls.append((url.rsplit("/", 1)[-1], start))
        data = self.payloads[url.rsplit("/", 1)[-1]]
        resumed = bool(start) and not self.no_range
        body = data[start:] if resumed else data

        def gen():
            if self.cut is not None:
                n, self.cut = self.cut, None
                yield body[:n]
                raise ConnectionError("connection reset")
            yield from (body[i : i + 1000] for i in range(0, len(body), 1000))

        return gen(), resumed


@pytest.fixture
def repairs(audit):
    return load(audit / "repairs.yaml", RepairManifest)


def test_dry_run_writes_nothing(audit, fake_esgf, tmp_path):
    stage = tmp_path / "staging"
    srv = FakeServer(fake_esgf.payloads)
    log = tmp_path / "log.parquet"
    rc = download_esgf.main(
        [
            "--repairs",
            str(audit / "repairs.yaml"),
            "--staging-root",
            str(stage),
            "--log",
            str(log),
        ],
        opener=srv,
    )
    assert rc == 0
    assert not stage.exists()
    assert srv.calls == []
    assert set(pl.read_parquet(log)["status"]) == {"would_download"}


def test_execute_downloads_and_verifies(audit, fake_esgf, tmp_path, messy_store):
    stage = tmp_path / "staging"
    rc = download_esgf.main(
        [
            "--repairs",
            str(audit / "repairs.yaml"),
            "--staging-root",
            str(stage),
            "--execute",
        ],
        opener=FakeServer(fake_esgf.payloads),
    )
    assert rc == 0
    got = sorted(p.relative_to(stage).as_posix() for p in stage.rglob("*.nc"))
    assert len(got) == 3
    mid = fname("pr", "Amon", "190001-194912")
    assert any(g.endswith(f"/pr/gn/v20190308/{mid}") for g in got)
    assert not list(stage.rglob("*.part"))
    # the live store is untouched
    assert messy_store.paths["empty"].stat().st_size == 0
    # re-run: everything present and verified, nothing fetched
    srv = FakeServer(fake_esgf.payloads)
    rc = download_esgf.main(
        [
            "--repairs",
            str(audit / "repairs.yaml"),
            "--staging-root",
            str(stage),
            "--execute",
        ],
        opener=srv,
    )
    assert rc == 0 and srv.calls == []


@pytest.mark.parametrize("no_range", [False, True])
def test_resume_after_interruption(repairs, fake_esgf, tmp_path, no_range):
    stage = tmp_path / "staging"
    srv = FakeServer(fake_esgf.payloads, cut=500, no_range=no_range)
    res = run(repairs, stage, srv, execute=True)
    assert [r.status for r in res].count("error") == 1
    assert len(list(stage.rglob("*.part"))) == 1
    res = run(repairs, stage, srv, execute=True)
    statuses = sorted(r.status for r in res)
    assert statuses.count("downloaded") == 1 and statuses.count("present_ok") == 2
    assert not list(stage.rglob("*.part"))
    resumed = [s for _, s in srv.calls if s]
    assert resumed == [500]


def test_bad_checksum_is_not_installed(repairs, fake_esgf, tmp_path):
    payloads = {k: b"X" + v[1:] for k, v in fake_esgf.payloads.items()}
    stage = tmp_path / "staging"
    res = run(repairs, stage, FakeServer(payloads), execute=True)
    assert {r.status for r in res} == {"checksum_mismatch"}
    assert not list(stage.rglob("*.nc"))
    assert len(list(stage.rglob("*.nc.bad"))) == 3


def test_refuses_staging_inside_store(repairs, messy_store, fake_esgf):
    with pytest.raises(ValueError, match="protected"):
        run(
            repairs,
            messy_store.root / "staging",
            FakeServer({}),
            protected=[messy_store.root],
        )


@pytest.mark.parametrize(
    "staging, ok",
    [
        ("tmp/staging", True),  # beside data/, same filesystem: allowed
        ("data/staging", False),  # inside the live tree
        ("data", False),
        (".", False),  # above data/: rel paths could land in it
    ],
)
def test_staging_beside_protected_data(tmp_path, repairs, staging, ok):
    store = tmp_path / "cmip6"
    (store / "data").mkdir(parents=True)
    root = store / staging

    def go():
        return run(repairs, root, FakeServer({}), protected=[store / "data"])

    if ok:
        assert {r.status for r in go()} == {"would_download"}
    else:
        with pytest.raises(ValueError, match="protected"):
            go()


class DeadHost(FakeServer):
    """Refuses connections to ``dead``; counts the attempts."""

    def __init__(self, payloads, dead):
        super().__init__(payloads)
        self.dead = dead
        self.refused = 0

    def __call__(self, url, start):
        if self.dead in url:
            self.refused += 1
            raise ConnectionError("no route to host")
        return super().__call__(url, start)


def _with_mirrors(repairs):
    acts = []
    for a in repairs.actions:
        if a.action == "redownload":
            orig = a.url.replace(
                "https://data.example.invalid/", "https://down.invalid/"
            )
            a = a.model_copy(update={"url": orig, "mirrors": [a.url]})
        acts.append(a)
    return repairs.model_copy(update={"actions": acts})


def test_mirror_fallback(repairs, fake_esgf, tmp_path):
    m = _with_mirrors(repairs)
    srv = DeadHost(fake_esgf.payloads, "down.invalid")
    res = run(m, tmp_path / "staging", srv, execute=True)
    assert {r.status for r in res} == {"downloaded"}
    assert all(r.url.startswith("https://data.example.invalid/") for r in res)
    assert srv.refused == 1  # the dead host is tried once, then skipped


def test_all_copies_fail(repairs, fake_esgf, tmp_path):
    m = _with_mirrors(repairs)
    srv = DeadHost(fake_esgf.payloads, "invalid")
    res = run(m, tmp_path / "staging", srv, execute=True)
    assert {r.status for r in res} == {"error"}
    assert "down.invalid" in res[0].error and "data.example.invalid" in res[0].error


def _nc_bytes(tmp_path) -> bytes:
    import netCDF4

    p = tmp_path / "src.nc"
    with netCDF4.Dataset(p, "w") as ds:
        ds.createDimension("time", 2)
        t = ds.createVariable("time", "f8", ("time",))
        t.units = "hours since 2000-01-01"
        t[:] = [0, 1]
        v = ds.createVariable("water_temp", "f4", ("time",), zlib=True)
        v[:] = [1.0, 2.0]
    return p.read_bytes()


def test_content_check_only(tmp_path):
    """THREDDS subsets: no checksum or size; the deep NetCDF read decides."""
    from datetime import UTC, datetime

    from whoi_cmip.download import nc_content_check
    from whoi_cmip.manifest import RepairAction

    good = _nc_bytes(tmp_path)

    def manifest(content_check=True):
        acts = [
            RepairAction(
                action="redownload",
                reason="nc_truncated",
                drs_rel_path=f"h/{n}.nc",
                url=f"https://ncss.example/{n}.nc",
                content_check=content_check,
            )
            for n in ("good", "cut")
        ]
        return RepairManifest(
            created=datetime.now(UTC), created_by="t", inputs={}, actions=acts
        )

    srv = FakeServer({"good.nc": good, "cut.nc": good[: len(good) // 2]})
    res = run(
        manifest(True),
        tmp_path / "s1",
        srv,
        execute=True,
        check=nc_content_check,
    )
    assert {r.drs_rel_path: r.status for r in res} == {
        "h/good.nc": "downloaded",
        "h/cut.nc": "content_bad",
    }
    assert (tmp_path / "s1" / "h" / "cut.nc.bad").exists()


def test_content_check_expect_time(tmp_path):
    """NCSS returns the nearest time for a missing one: a wrong day fails."""
    from whoi_cmip.download import nc_content_check
    from whoi_cmip.manifest import RepairAction

    p = tmp_path / "x.nc"
    p.write_bytes(_nc_bytes(tmp_path))  # first time 2000-01-01T00:00:00

    def act(t):
        return RepairAction(
            action="redownload",
            reason="r",
            drs_rel_path="x.nc",
            url="u",
            content_check=True,
            expect_time=t,
        )

    assert nc_content_check(p, act("2000-01-01T00:00:00")) is None
    assert "expected" in nc_content_check(p, act("2000-01-02T00:00:00"))


def test_complete_part_is_verified_without_request(tmp_path):
    """A job killed after the last byte but before the check: no Range past
    the end (HTTP 416), the .part is just verified and renamed."""
    from datetime import UTC, datetime

    from whoi_cmip.manifest import RepairAction

    data = b"x" * 5000
    act = RepairAction(
        action="redownload",
        reason="r",
        drs_rel_path="h/a.nc",
        url="https://e/a.nc",
        size_bytes=len(data),
    )
    m = RepairManifest(
        created=datetime.now(UTC), created_by="t", inputs={}, actions=[act]
    )
    part = tmp_path / "s" / "h" / "a.nc.part"
    part.parent.mkdir(parents=True)
    part.write_bytes(data)
    srv = FakeServer({"a.nc": data})
    (r,) = run(m, tmp_path / "s", srv, execute=True)
    assert r.status == "downloaded"
    assert srv.calls == []
    assert (tmp_path / "s" / "h" / "a.nc").read_bytes() == data


def test_read_timeout_does_not_mark_host_dead():
    import requests

    from whoi_cmip.download import _unreachable

    assert not _unreachable(requests.ReadTimeout("slow subset"))
    assert not _unreachable(requests.HTTPError("404"))
    assert _unreachable(requests.ConnectTimeout("no answer"))
    assert _unreachable(requests.ConnectionError("refused"))
    assert _unreachable(ConnectionError("no route to host"))
