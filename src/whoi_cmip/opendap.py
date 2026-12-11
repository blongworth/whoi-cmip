"""NASA CMR + Earthdata Cloud OPeNDAP products (MERRA-2).

A ``cmr_opendap`` product manifest has groups with an ``opendap`` block (a CMR
collection concept id). The planner lists the collection's granules in CMR
(one month per granule for MERRA-2 monthly means; public, no login) and
plans one file per (variable, month): an OPeNDAP subset of that variable plus
its coordinates, fetched from Earthdata Cloud OPeNDAP (needs an Earthdata
Login; see "Credentials" below).

Upstream file names carry a stream number (``MERRA2_100`` ... ``MERRA2_400``,
``MERRA2_401`` for reprocessed months) that the store does not use: local
files are named by the group's ``file_pattern`` (``{variable}``,
``{date:%Y%m}``), and the granule is kept in the plan and fetch manifest.
Two granules for one month stop the plan (``DuplicateMonth``).

GES DISC retired its on-prem OPeNDAP (HTTP 410, checked 2026-12-11); CMR
gives the Earthdata Cloud OPeNDAP URL of each granule.

Credentials (``find_credentials``): each maintainer uses their own Earthdata
account, from their own home directory; nothing goes in the repo, logs or
chat. First found wins:

1. an Earthdata user token in ``$EARTHDATA_TOKEN``;
2. a token in ``~/.config/earthdata/token`` (mode 600, or it is refused);
3. a ``~/.netrc`` entry for ``urs.earthdata.nasa.gov`` (username, password).

A token is sent as a bearer header to ``*.earthdata.nasa.gov`` hosts only. Tokens
expire (about 60 days): ``check_credentials`` refuses an expired one and warns
when one has under ``EXPIRY_WARN_DAYS`` left, so a lapse shows in the job log.

Nothing here writes to the store.
"""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import polars as pl

from whoi_cmip.manifest import FetchItem, ProductGroup, ProductManifest
from whoi_cmip.products import EXPECTED_SCHEMA, UPSTREAM_SCHEMA

CMR_GRANULES = "https://cmr.earthdata.nasa.gov/search/granules.umm_json"
OPENDAP_ROOT = "https://opendap.earthdata.nasa.gov/collections/"
EARTHDATA_LOGIN_HOST = "urs.earthdata.nasa.gov"
EARTHDATA_DOMAIN = "earthdata.nasa.gov"
TOKEN_ENV = "EARTHDATA_TOKEN"
TOKEN_FILE = "~/.config/earthdata/token"
EXPIRY_WARN_DAYS = 14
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

    try:
        n = netrc.netrc(path or os.path.expanduser("~/.netrc"))
    except FileNotFoundError, netrc.NetrcParseError:
        return False
    return n.authenticators(EARTHDATA_LOGIN_HOST) is not None


# --- credentials -------------------------------------------------------------


class CredentialError(ValueError):
    """A token file that must not be used (readable by others, empty)."""


@dataclass
class Credentials:
    """``kind``: "token", "netrc" or None (nothing found). ``source`` says
    where it came from (a path or variable name, never the secret)."""

    kind: str | None
    source: str | None = None
    token: str | None = field(default=None, repr=False)

    @property
    def expires(self) -> datetime | None:
        return token_expiry(self.token) if self.token else None


def find_credentials(
    env: Mapping[str, str] | None = None,
    token_file: str | None = None,
    netrc_file: str | None = None,
) -> Credentials:
    """The Earthdata login to use (order in the module docstring)."""
    env = os.environ if env is None else env
    if tok := env.get(TOKEN_ENV, "").strip():
        return Credentials("token", f"${TOKEN_ENV}", tok)
    path = Path(os.path.expanduser(token_file or TOKEN_FILE))
    if path.exists():
        if path.stat().st_mode & 0o077:
            raise CredentialError(
                f"{path} is readable by others: chmod 600 {path} (and consider "
                "replacing the token)"
            )
        tok = path.read_text().strip()
        if not tok:
            raise CredentialError(f"{path} is empty")
        return Credentials("token", str(path), tok)
    if netrc_has_login(netrc_file):
        return Credentials("netrc", netrc_file or "~/.netrc")
    return Credentials(None)


def token_expiry(token: str) -> datetime | None:
    """``exp`` of an Earthdata user token (a JWT; read, not verified), or
    None if it can't be read."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(
            base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        )
        return datetime.fromtimestamp(int(claims["exp"]), UTC)
    except IndexError, KeyError, TypeError, ValueError:
        return None


def check_credentials(
    creds: Credentials, now: datetime | None = None
) -> tuple[str | None, str | None]:
    """(problem, warning). A problem stops a download: no login found, or
    an expired token. Warnings: a token that expires soon or whose expiry
    can't be read."""
    now = now or datetime.now(UTC)
    if creds.kind is None:
        problem = (
            f"no Earthdata login: set ${TOKEN_ENV}, or put a token in {TOKEN_FILE} "
            f"(chmod 600), or a {EARTHDATA_LOGIN_HOST} entry in ~/.netrc "
            "(docs/audit-runbook.md, 'Adding a reanalysis product')"
        )
        return problem, None
    if creds.kind != "token":
        return None, None
    exp = creds.expires
    if exp is None:
        return None, f"can't read the expiry of the token from {creds.source}"
    if exp <= now:
        problem = (
            f"the Earthdata token from {creds.source} expired {exp:%Y-%m-%d}: "
            "generate a new one in your Earthdata Login profile"
        )
        return problem, None
    if exp - now < timedelta(days=EXPIRY_WARN_DAYS):
        return None, (
            f"the Earthdata token from {creds.source} expires {exp:%Y-%m-%d}: "
            "generate a new one soon"
        )
    return None, None


def describe(creds: Credentials) -> str:
    """One line for logs (never the secret)."""
    if creds.kind == "token":
        exp = creds.expires
        return f"token from {creds.source}" + (
            f", expires {exp:%Y-%m-%d}" if exp else ""
        )
    if creds.kind == "netrc":
        return f"username and password from {creds.source}"
    return "none"


def is_earthdata_host(host: str | None) -> bool:
    host = (host or "").lower()
    return host == EARTHDATA_DOMAIN or host.endswith("." + EARTHDATA_DOMAIN)


def bearer_auth(token: str):
    """``requests`` auth sending the token to Earthdata hosts only. Given as
    ``auth``, it also keeps ~/.netrc from being applied to the request."""
    from urllib.parse import urlsplit

    import requests

    class _Bearer(requests.auth.AuthBase):
        def __call__(self, r):
            if is_earthdata_host(urlsplit(r.url).hostname):
                r.headers["Authorization"] = f"Bearer {token}"
            return r

        def __repr__(self) -> str:
            return "<Earthdata bearer token>"

    return _Bearer()
