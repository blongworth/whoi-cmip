"""CMR + Earthdata Cloud OPeNDAP products (MERRA-2): manifest, CMR listing,
plan, download, catalog. All offline: a fake CMR getter and a fake opener
stand in for NASA."""

import base64
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

import download_product
import numpy as np
import plan_product
import polars as pl
import pytest
import xarray as xr
import yaml
from pydantic import ValidationError

from whoi_cmip import opendap
from whoi_cmip.catalog import reanalysis
from whoi_cmip.manifest import FetchItem, FetchManifest, ProductManifest, load
from whoi_cmip.products import check_fetched

REPO = Path(__file__).resolve().parents[1]
SLV = "C1276812859-GES_DISC"
ASM = "C1276812904-GES_DISC"

SPEC = {
    "schema_version": 1,
    "product": "merra2",
    "title": "TEST MERRA-2",
    "version": "v5-12-4",
    "source": {"kind": "cmr_opendap"},
    "groups": [
        {
            "remote_dir": "M2TMNXSLV.5.12.4",
            "frequency": "mon",
            "level": "2m",
            "years": [1991, None],
            "file_pattern": "MERRA2.tavgM_2d_slv_Nx.{variable}.{date:%Y%m}.nc",
            "path_template": "{remote_dir}/{variable}/{file}",
            "variables": ["T2M", "QV2M"],
            "expect": {"units": {"T2M": "K"}},
            "opendap": {"concept_id": SLV},
        },
        {
            "remote_dir": "M2IMNPASM.5.12.4",
            "frequency": "mon",
            "level": "prs",
            "years": [1991, None],
            "file_pattern": "MERRA2.instM_3d_asm_Np.{variable}.{date:%Y%m}.nc",
            "path_template": "{remote_dir}/{variable}/{file}",
            "variables": ["U"],
            "opendap": {"concept_id": ASM, "coords": ["time", "lev", "lat", "lon"]},
        },
    ],
}
# 1991-12 (stream 100), 1992-01 (200), 1992-02 (401, reprocessed)
MONTHS = {"1991-12": "100", "1992-01": "200", "1992-02": "401"}
SHORT = {SLV: ("M2TMNXSLV", "tavgM_2d_slv_Nx"), ASM: ("M2IMNPASM", "instM_3d_asm_Np")}


def granule(cid: str, month: str, stream: str, opendap_url: bool = True) -> dict:
    short, spec = SHORT[cid]
    ur = f"{short}.5.12.4:MERRA2_{stream}.{spec}.{month.replace('-', '')}.nc4"
    urls = [
        {"Type": "GET DATA", "URL": f"https://data.example.test/{ur}"},
    ]
    if opendap_url:
        urls.append(
            {
                "Type": "USE SERVICE API",
                "Subtype": "OPENDAP DATA",
                "URL": opendap.granule_url(cid, ur),
            }
        )
    return {
        "meta": {"revision-date": "2026-04-21T16:41:29.023Z"},
        "umm": {
            "GranuleUR": ur,
            "TemporalExtent": {
                "RangeDateTime": {
                    "BeginningDateTime": f"{month}-01T00:00:00.000Z",
                    "EndingDateTime": f"{month}-28T23:59:59.000Z",
                }
            },
            "RelatedUrls": urls,
        },
    }


class FakeCMR:
    """CMR granule search over ``granules`` (concept id -> list), paged by
    ``page`` with CMR-Search-After."""

    def __init__(self, granules: dict[str, list[dict]], page: int | None = None):
        self.granules = granules
        self.page = page
        self.calls = []

    def __call__(self, url, params, headers):
        assert url == opendap.CMR_GRANULES
        self.calls.append((params["collection_concept_id"], dict(headers)))
        items = self.granules.get(params["collection_concept_id"], [])
        page = self.page or params["page_size"]
        start = int(headers.get("CMR-Search-After", 0))
        out = items[start : start + page]
        return {"items": out}, {"CMR-Search-After": str(start + page)}


def cmr(**kw) -> FakeCMR:
    return FakeCMR(
        {cid: [granule(cid, m, s) for m, s in MONTHS.items()] for cid in SHORT}, **kw
    )


def write_m2(path: Path, var: str, month: str, units: str = "K") -> Path:
    """Tiny MERRA-2-like monthly subset: one time step in ``month``."""
    ds = xr.Dataset(
        {var: (("time", "lat"), np.ones((1, 2), "float32"), {"units": units})},
        coords={
            "time": ("time", [30.0], {"units": f"minutes since {month}-01 00:00:00"}),
            "lat": ("lat", [-45.0, 45.0]),
        },
        attrs={"title": "SYNTHETIC test data"},
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(path, engine="netcdf4")
    return path


class SubsetServer:
    """Opener serving a synthetic subset for each OPeNDAP URL; records
    (url, start). ``bad_month`` serves the wrong month for that URL."""

    def __init__(self, tmp: Path, units=None, bad_month=None):
        self.tmp, self.units, self.bad_month = tmp, units or {}, bad_month
        self.calls = []

    def __call__(self, url, start):
        self.calls.append((url, start))
        ur, ce = url.split(".dap.nc4?dap4.ce=")
        name = unquote(ur.rsplit("/", 1)[-1]).split(":")[1]
        yyyymm = name.split(".")[-2]
        month = f"{yyyymm[:4]}-{yyyymm[4:]}"
        if self.bad_month and self.bad_month in url:
            month = "1980-01"
        var = ce.split(";")[0].lstrip("/")
        p = write_m2(
            self.tmp / f"{var}.{yyyymm}.{len(self.calls)}.nc4",
            var,
            month,
            self.units.get(var, "K"),
        )
        data = p.read_bytes()
        return iter([data]), False


@pytest.fixture
def spec() -> ProductManifest:
    return ProductManifest.model_validate(SPEC)


# --- manifest ----------------------------------------------------------------


def test_repo_manifest_valid():
    m = load(REPO / "manifests/products/merra2.yaml", ProductManifest)
    assert m.is_opendap and m.store_prefix == "reanalysis/merra2"
    vars_ = {v for g in m.groups for v in g.variables}
    assert vars_ == {
        "T2M",
        "QV2M",
        "SLP",
        "EFLUX",
        "HFLUX",
        "PRECTOT",
        "PRECTOTCORR",
        "U",
        "V",
        "OMEGA",
    }
    assert m.expand() == []  # dated groups are listed in CMR, not expanded
    assert all(g.opendap and g.years == (1980, None) for g in m.groups)


def _bad(patch):
    d = yaml.safe_load(yaml.safe_dump(SPEC))
    patch(d)
    with pytest.raises(ValidationError) as e:
        ProductManifest.model_validate(d)
    return str(e.value)


@pytest.mark.parametrize(
    "patch, msg",
    [
        (lambda d: d["source"].update(base_url="https://x.test/"), "takes no base_url"),
        (lambda d: d["groups"][0].pop("opendap"), "needs an opendap block"),
        (
            lambda d: d.update(
                source={"kind": "https_index", "base_url": "https://x/"}
            ),
            "needs an opendap block",
        ),
        (
            lambda d: d["groups"][0]["opendap"].update(concept_id="M2TMNXSLV"),
            "concept id",
        ),
        (
            lambda d: d["groups"][0].update(
                file_pattern="MERRA2.{variable}.{date:%Y-%m}.nc4"
            ),
            "{date:%Y%m}",
        ),
        (lambda d: d["groups"][0].pop("years"), "need years"),
        (
            lambda d: d["groups"][1]["opendap"].update(coords=["time", "U"]),
            "coords also variables",
        ),
    ],
)
def test_manifest_errors(patch, msg):
    assert msg in _bad(patch)


def test_open_years_still_need_a_block():
    d = yaml.safe_load(yaml.safe_dump(SPEC))
    d["source"] = None
    for g in d["groups"]:
        g.pop("opendap")
    with pytest.raises(ValidationError, match="cds or opendap block"):
        ProductManifest.model_validate(d)


def test_subset_fetch_item():
    url = "https://opendap.example.test/g.dap.nc4"
    FetchItem(
        url=url, rel_path="a/b.nc4", subset=True, variable_id="T2M", month="1980-01"
    )
    with pytest.raises(ValidationError, match="subset item needs"):
        FetchItem(url=url, rel_path="a/b.nc4", subset=True)
    with pytest.raises(ValidationError, match="size_bytes or checksum"):
        FetchItem(url=url, rel_path="a/b.nc4")


# --- CMR listing -------------------------------------------------------------


def test_list_granules_pages_and_filters():
    grans = [granule(SLV, m, s) for m, s in MONTHS.items()]
    grans.insert(0, granule(SLV, "1990-12", "100"))  # starts before the range
    grans.append(granule(SLV, "1992-03", "200", opendap_url=False))
    get = FakeCMR({SLV: grans}, page=2)
    opendap.PAGE_SIZE, old = 2, opendap.PAGE_SIZE
    try:
        out = opendap.list_granules(SLV, date(1991, 1, 1), date(1992, 12, 31), get)
    finally:
        opendap.PAGE_SIZE = old
    assert [g["month"] for g in out] == ["1991-12", "1992-01", "1992-02", "1992-03"]
    assert len(get.calls) == 3
    assert get.calls[1][1] == {"CMR-Search-After": "2"}
    assert out[0]["revised"] == "2026-04-21T16:41:29.023000+00:00"
    # no OPeNDAP URL in CMR: built from the concept id and GranuleUR
    assert out[-1]["url"] == (
        f"{opendap.OPENDAP_ROOT}{SLV}/granules/"
        "M2TMNXSLV.5.12.4%3AMERRA2_200.tavgM_2d_slv_Nx.199203.nc4"
    )


def test_expected(spec):
    exp = opendap.expected(spec, cmr(), today=date(1992, 6, 1))
    assert exp.height == len(MONTHS) * 3
    r = exp.filter(variable_id="T2M", month="1992-02").row(0, named=True)
    assert r["rel_path"] == (
        "reanalysis/merra2/M2TMNXSLV.5.12.4/T2M/MERRA2.tavgM_2d_slv_Nx.T2M.199202.nc"
    )
    assert r["granule"] == "M2TMNXSLV.5.12.4:MERRA2_401.tavgM_2d_slv_Nx.199202.nc4"
    assert r["url"].endswith(
        "MERRA2_401.tavgM_2d_slv_Nx.199202.nc4.dap.nc4?dap4.ce=/T2M;/time;/lat;/lon"
    )
    assert (r["year"], r["expect_units"], r["in_upstream"]) == (1992, "K", True)
    u = exp.filter(variable_id="U").row(0, named=True)
    assert u["url"].endswith("?dap4.ce=/U;/time;/lev;/lat;/lon")
    # filters
    f = opendap.expected(
        spec, cmr(), years=(1992, 1992), variables=["T2M"], today=date(1992, 6, 1)
    )
    assert sorted(f["month"]) == ["1992-01", "1992-02"]
    assert set(f["variable_id"]) == {"T2M"}
    g = opendap.expected(spec, cmr(), groups=["M2IMNPASM.5.12.4"])
    assert set(g["variable_id"]) == {"U"}


def test_duplicate_month_stops(spec):
    get = cmr()
    get.granules[SLV].append(granule(SLV, "1992-02", "400"))
    with pytest.raises(opendap.DuplicateMonth, match="1992-02"):
        opendap.expected(spec, get, today=date(1992, 6, 1))


def test_netrc_has_login(tmp_path):
    n = tmp_path / "netrc"
    n.write_text("machine example.test login a password b\n")
    n.chmod(0o600)
    assert not opendap.netrc_has_login(str(n))
    n.write_text(f"machine {opendap.EARTHDATA_LOGIN_HOST} login a password b\n")
    assert opendap.netrc_has_login(str(n))
    assert not opendap.netrc_has_login(str(tmp_path / "missing"))


# --- credentials -------------------------------------------------------------


def jwt(exp: datetime | None) -> str:
    """Fake Earthdata user token (a JWT with ``exp``; not signed)."""

    def b64(d: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")

    claims = {"uid": "someone"} | ({"exp": int(exp.timestamp())} if exp else {})
    return f"{b64({'alg': 'RS256'})}.{b64(claims)}.c2ln"


def _secret(path: Path, text: str, mode: int = 0o600) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    return str(path)


def test_find_credentials_order(tmp_path):
    tok = jwt(datetime(2030, 1, 1, tzinfo=UTC))
    tfile = _secret(tmp_path / "token", f"  {tok}\n")
    nrc = _secret(
        tmp_path / "netrc",
        f"machine {opendap.EARTHDATA_LOGIN_HOST} login a password b\n",
    )
    find = opendap.find_credentials
    c = find({opendap.TOKEN_ENV: "envtok"}, token_file=tfile, netrc_file=nrc)
    assert (c.kind, c.source, c.token) == ("token", "$EARTHDATA_TOKEN", "envtok")
    c = find({}, token_file=tfile, netrc_file=nrc)
    assert (c.kind, c.source, c.token) == ("token", tfile, tok)
    assert c.expires == datetime(2030, 1, 1, tzinfo=UTC)
    assert tok not in repr(c)
    missing = str(tmp_path / "none")
    c = find({}, token_file=missing, netrc_file=nrc)
    assert (c.kind, c.token) == ("netrc", None)
    assert find({}, token_file=missing, netrc_file=missing).kind is None


@pytest.mark.parametrize(
    "text, mode, msg", [("tok", 0o644, "chmod 600"), ("  \n", 0o600, "is empty")]
)
def test_token_file_refused(tmp_path, text, mode, msg):
    tfile = _secret(tmp_path / "token", text, mode)
    with pytest.raises(opendap.CredentialError, match=msg):
        opendap.find_credentials({}, token_file=tfile)


def test_check_credentials():
    now = datetime(2027, 1, 1, tzinfo=UTC)
    check = opendap.check_credentials
    Cred = opendap.Credentials
    assert "no Earthdata login" in check(Cred(None), now)[0]
    assert check(Cred("netrc", "~/.netrc"), now) == (None, None)
    ok = Cred("token", "f", jwt(now + timedelta(days=30)))
    assert check(ok, now) == (None, None)
    soon = Cred("token", "f", jwt(now + timedelta(days=3)))
    assert check(soon, now)[0] is None and "expires 2027-01-04" in check(soon, now)[1]
    old = Cred("token", "f", jwt(now - timedelta(days=1)))
    assert "expired 2026-12-31" in check(old, now)[0]
    for t in (jwt(None), "not-a-jwt"):
        assert "can't read the expiry" in check(Cred("token", "f", t), now)[1]
    assert opendap.describe(ok) == "token from f, expires 2027-01-31"
    assert ok.token not in opendap.describe(ok)


def test_bearer_auth_only_to_earthdata():
    import requests

    auth = opendap.bearer_auth("sekret")
    assert "sekret" not in repr(auth)
    for url, sent in [
        ("https://opendap.earthdata.nasa.gov/collections/x", True),
        ("https://urs.earthdata.nasa.gov/oauth", True),
        ("https://earthdata.nasa.gov.example.test/", False),
        ("https://s3.us-west-2.amazonaws.com/bucket/x", False),
    ]:
        r = requests.Request("GET", url, auth=auth).prepare()
        assert (r.headers.get("Authorization") == "Bearer sekret") is sent, url


# --- content check -----------------------------------------------------------


def test_check_fetched_month(tmp_path):
    p = write_m2(tmp_path / "f.nc4", "T2M", "1992-02")
    item = FetchItem(
        url="https://x.test/g",
        rel_path="r/f.nc4",
        subset=True,
        variable_id="T2M",
        year=1992,
        month="1992-02",
        expect_units="K",
    )
    assert check_fetched(p, item) is None
    assert "not within 1992-03" in check_fetched(
        p, item.model_copy(update={"month": "1992-03", "year": None})
    )
    assert "units" in check_fetched(p, item.model_copy(update={"expect_units": "degC"}))


# --- end to end --------------------------------------------------------------


def test_plan_download_catalog(spec, tmp_path, capsys, monkeypatch):
    spec_path = tmp_path / "manifests/products/merra2.yaml"
    spec_path.parent.mkdir(parents=True)
    spec_path.write_text(yaml.safe_dump(SPEC))
    store, stage = tmp_path / "store", tmp_path / "staging"
    store.mkdir()
    fetch = tmp_path / "fetch.yaml"
    common = ["--product", str(spec_path), "--store-root", str(store)]
    common += ["--today", "1992-06-01"]
    with pytest.raises(SystemExit):
        plan_product.main([*common, "--out", str(tmp_path / "x"), "--offline"])

    # ladder: one group, one variable
    args = [*common, "--out", str(tmp_path / "plan1"), "--fetch-out", str(fetch)]
    rc = plan_product.main(
        [*args, "--group", "M2TMNXSLV.5.12.4", "--variable", "T2M"], get=cmr()
    )
    assert rc == 0
    fm = load(fetch, FetchManifest)
    assert len(fm.items) == len(MONTHS)
    assert all(i.subset and i.size_bytes is None for i in fm.items)
    assert "verdict: new" in capsys.readouterr().out

    # full plan
    assert (
        plan_product.main(
            [*common, "--out", str(tmp_path / "plan"), "--fetch-out", str(fetch)],
            get=cmr(),
        )
        == 0
    )
    fm = load(fetch, FetchManifest)
    assert len(fm.items) == len(MONTHS) * 3
    st = pl.read_parquet(tmp_path / "plan.parquet")
    assert {"month", "granule", "group"} <= set(st.columns)
    md = (tmp_path / "plan.md").read_text()
    assert "Earthdata Cloud OPeNDAP" in md

    dl = ["--fetch", str(fetch), "--staging-root", str(stage), "--protect", str(store)]
    # no Earthdata login (empty home, no variable): the dry run notes it,
    # --execute refuses; an expired token is refused too
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv(opendap.TOKEN_ENV, raising=False)
    assert download_product.main(dl) == 0
    assert "--execute will refuse: no Earthdata login" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        download_product.main([*dl, "--execute"])
    assert "no Earthdata login" in capsys.readouterr().err
    monkeypatch.setenv(opendap.TOKEN_ENV, jwt(datetime(2020, 1, 1, tzinfo=UTC)))
    with pytest.raises(SystemExit):
        download_product.main([*dl, "--execute"])
    assert "expired 2020-01-01" in capsys.readouterr().err
    good = jwt(datetime.now(UTC) + timedelta(days=50))
    monkeypatch.setenv(opendap.TOKEN_ENV, good)

    # a partial file from an earlier run is fetched again, not resumed
    first = fm.items[0]
    part = stage / (first.rel_path + ".part")
    part.parent.mkdir(parents=True)
    part.write_bytes(b"partial")
    srv = SubsetServer(tmp_path / "up", bad_month="MERRA2_401.instM_3d_asm_Np")
    log = tmp_path / "dl.parquet"
    rc = download_product.main([*dl, "--execute", "--log", str(log)], opener=srv)
    assert rc == 1  # the wrong-month file
    assert all(start == 0 for _, start in srv.calls)
    df = pl.read_parquet(log)
    bad = df.filter(pl.col("status") != "downloaded")
    assert bad["status"].to_list() == ["content_bad"]
    assert "not within 1992" in bad["error"][0]
    assert (stage / (bad["rel_path"][0] + ".bad")).exists()
    assert not part.exists()
    assert good not in capsys.readouterr().err  # the token is never printed

    # catalog over the staged tree (as if installed)
    pdir = stage / "reanalysis/merra2"
    write_m2(
        pdir / "M2TMNXSLV.5.12.4/T2M/MERRA2.tavgM_2d_slv_Nx.T2M.199001.nc",
        "T2M",
        "1990-01",
    )
    cat, invalid = reanalysis.build(str(pdir), spec, jobs=1)
    assert cat.height == len(MONTHS) * 3 - 1
    r = cat.filter(variable_id="T2M", time_range="199202").row(0, named=True)
    assert r["master_id"] == "reanalysis.merra2.mon.2m.T2M"
    assert r["version"] == "v5-12-4"
    assert set(cat["level"]) == {"2m", "prs"}
    # before the group's first year: invalid (.bad files are not crawled)
    assert [Path(p).name for p in invalid["path"]] == [
        "MERRA2.tavgM_2d_slv_Nx.T2M.199001.nc"
    ]
