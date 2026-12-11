"""NASA CMR + Earthdata Cloud OPeNDAP products (MERRA-2).

A ``cmr_opendap`` product manifest has groups with an ``opendap`` block (a CMR
collection concept id). The planner lists the collection's granules in CMR
(one month per granule for MERRA-2 monthly means; public, no login) and
plans one file per (variable, month): an OPeNDAP subset of that variable plus
its coordinates, fetched from Earthdata Cloud OPeNDAP (needs an Earthdata
Login in ``~/.netrc``; ``requests`` sends it only to the login host on the
redirect).

Upstream file names carry a stream number (``MERRA2_100`` ... ``MERRA2_400``,
``MERRA2_401`` for reprocessed months) that the store does not use: local
files are named by the group's ``file_pattern`` (``{variable}``,
``{date:%Y%m}``), and the granule is kept in the plan and fetch manifest.
Two granules for one month stop the plan (``DuplicateMonth``).

GES DISC retired its on-prem OPeNDAP (HTTP 410, checked 2026-12-11); CMR
gives the Earthdata Cloud OPeNDAP URL of each granule.

Nothing here writes to the store.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from urllib.parse import quote

import polars as pl

from whoi_cmip.manifest import FetchItem, ProductGroup, ProductManifest
from whoi_cmip.products import EXPECTED_SCHEMA, UPSTREAM_SCHEMA

CMR_GRANULES = "https://cmr.earthdata.nasa.gov/search/granules.umm_json"
OPENDAP_ROOT = "https://opendap.earthdata.nasa.gov/collections/"
EARTHDATA_LOGIN_HOST = "urs.earthdata.nasa.gov"
PAGE_SIZE = 2000

# expected rows: EXPECTED_SCHEMA + upstream columns + these
EXTRA_SCHEMA = {"group": pl.String, "month": pl.String, "granule": pl.String}
PLAN_SCHEMA = {**EXPECTED_SCHEMA, **UPSTREAM_SCHEMA, **EXTRA_SCHEMA}

# get(url, params, headers) -> (json body, response headers)
Getter = Callable[[str, dict, dict], tuple[dict, dict]]


class DuplicateMonth(ValueError):
    """CMR lists two granules for one month of a collection."""


def requests_getter(timeout: float = 60.0) -> Getter:
    import requests

    s = requests.Session()
    s.headers["User-Agent"] = "whoi-cmip (product listing)"

    def get(url: str, params: dict, headers: dict) -> tuple[dict, dict]:
        r = s.get(url, params=params, headers=headers, timeout=timeout)
        r.raise_for_status()
        return r.json(), dict(r.headers)

    return get


def subset_url(granule_url: str, variable: str, coords: list[str]) -> str:
    """DAP4 NetCDF-4 response holding ``variable`` and ``coords`` only."""
    ce = ";".join(f"/{v}" for v in [variable, *coords])
    return f"{granule_url}.dap.nc4?dap4.ce={ce}"


def granule_url(concept_id: str, granule_ur: str) -> str:
    """Earthdata Cloud OPeNDAP URL of a granule (used when CMR lists none)."""
    return f"{OPENDAP_ROOT}{concept_id}/granules/{quote(granule_ur, safe='')}"


def _month(ts: str) -> str:
    return ts[:7]


def list_granules(concept_id: str, first: date, last: date, get: Getter) -> list[dict]:
    """Granules of a collection with a start in [first, last]: ``granule``
    (GranuleUR), ``month`` (YYYY-MM of the start), ``url`` (OPeNDAP),
    ``revised`` (CMR revision date, ISO UTC). Pages with CMR-Search-After."""
    params = {
        "collection_concept_id": concept_id,
        "temporal": f"{first:%Y-%m-%d}T00:00:00Z,{last:%Y-%m-%d}T23:59:59Z",
        "page_size": PAGE_SIZE,
        "sort_key": "start_date",
    }
    out, headers = [], {}
    while True:
        body, resp = get(CMR_GRANULES, params, headers)
        items = body.get("items", [])
        for it in items:
            umm, meta = it["umm"], it["meta"]
            start = umm["TemporalExtent"]["RangeDateTime"]["BeginningDateTime"]
            if not first <= date.fromisoformat(start[:10]) <= last:
                continue  # CMR matches overlaps; keep granules starting inside
            urls = [
                r["URL"]
                for r in umm.get("RelatedUrls", [])
                if r.get("Subtype") == "OPENDAP DATA"
            ]
            out.append(
                {
                    "granule": umm["GranuleUR"],
                    "month": _month(start),
                    "url": urls[0]
                    if urls
                    else granule_url(concept_id, umm["GranuleUR"]),
                    "revised": _iso_utc(meta.get("revision-date")),
                }
            )
        after = {k.lower(): v for k, v in resp.items()}.get("cmr-search-after")
        if len(items) < PAGE_SIZE or not after:
            return out
        headers = {"CMR-Search-After": after}


def _iso_utc(ts: str | None) -> str | None:
    if not ts:
        return None
    return datetime.fromisoformat(ts).astimezone(UTC).isoformat()


def _local(m: ProductManifest, g: ProductGroup, var: str, month: str) -> str:
    d = date.fromisoformat(f"{month}-01")
    fname = g.file_pattern.format(variable=var, date=d)
    local = g.template.format(
        remote_dir=g.remote_dir,
        file=fname,
        frequency=g.frequency,
        level=g.level,
        variable=var,
        year=d.year,
    )
    return f"{m.store_prefix}/{local}"


def expected(
    m: ProductManifest,
    get: Getter,
    years: tuple[int, int] | None = None,
    groups: list[str] | None = None,
    variables: list[str] | None = None,
    today: date | None = None,
    progress: Callable[[str], None] | None = None,
) -> pl.DataFrame:
    """One row per (group, variable, upstream month), ``PLAN_SCHEMA``.
    ``years`` narrows each group's years; ``groups`` (remote_dirs) and
    ``variables`` filter. An open year range ends in ``today``'s year (default
    the current date). Every listed granule is upstream (``in_upstream``); no
    size is known for a subset."""
    rows = []
    for g in m.groups:
        if g.opendap is None or (groups and g.remote_dir not in groups):
            continue
        vars_ = [v for v in g.variables if not variables or v in variables]
        if not vars_:
            continue
        y0, end = g.years or m.years  # the validator requires years
        y1 = end if end is not None else (today or date.today()).year
        if years:
            y0, y1 = max(y0, years[0]), min(y1, years[1])
        if y0 > y1:
            continue
        if progress:
            progress(f"CMR {g.remote_dir} ({g.opendap.concept_id}) {y0}-{y1}")
        grans = list_granules(
            g.opendap.concept_id, date(y0, 1, 1), date(y1, 12, 31), get
        )
        seen: dict[str, str] = {}
        for gr in grans:
            if gr["month"] in seen:
                raise DuplicateMonth(
                    f"{g.remote_dir}: two granules for {gr['month']}: "
                    f"{seen[gr['month']]}, {gr['granule']}"
                )
            seen[gr["month"]] = gr["granule"]
        units = g.expect.units if g.expect else {}
        for gr in grans:
            for var in vars_:
                rows.append(
                    {
                        "url": subset_url(gr["url"], var, g.opendap.coords),
                        "remote_path": gr["granule"],
                        "rel_path": _local(m, g, var, gr["month"]),
                        "product": m.product,
                        "frequency": g.frequency,
                        "level": g.level,
                        "variable_id": var,
                        "year": int(gr["month"][:4]),
                        "expect_units": units.get(var),
                        "in_upstream": True,
                        "size_approx": None,
                        "size_bytes": None,
                        "remote_mtime": gr["revised"],
                        "group": g.remote_dir,
                        "month": gr["month"],
                        "granule": gr["granule"],
                    }
                )
    return pl.DataFrame(rows, schema=PLAN_SCHEMA)


def fetch_items(status: pl.DataFrame) -> list[FetchItem]:
    """Fetch list: files missing locally (``status`` from
    ``products.store_status`` joined with the ``EXTRA_SCHEMA`` columns)."""
    todo = status.filter(pl.col("status") == "missing", pl.col("in_upstream"))
    return [
        FetchItem(
            url=r["url"],
            rel_path=r["rel_path"],
            remote_mtime=r["remote_mtime"],
            variable_id=r["variable_id"],
            year=r["year"],
            expect_units=r["expect_units"],
            subset=True,
            month=r["month"],
            granule=r["granule"],
        )
        for r in todo.sort("rel_path").iter_rows(named=True)
    ]


def netrc_has_login(path: str | None = None) -> bool:
    """True if ``~/.netrc`` (or ``path``) has an entry for the Earthdata
    Login host. Reads nothing else from it and never returns the secret."""
    import netrc
    import os

    try:
        n = netrc.netrc(path or os.path.expanduser("~/.netrc"))
    except FileNotFoundError, netrc.NetrcParseError:
        return False
    return n.authenticators(EARTHDATA_LOGIN_HOST) is not None
