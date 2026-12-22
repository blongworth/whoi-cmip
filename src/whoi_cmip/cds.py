"""Copernicus Climate Data Store (CDS) products: plan, fetch, check.

A product manifest with ``source.kind: cds`` (ERA5) fetches the groups that
have a ``cds`` block, one variable per request, one request per store file:

- daily files (``{date:%Y-%m-%d}``): the hours listed in the group's
  ``time``;
- year files of monthly means (``{year}``): the months of that year that
  are final. The current year's file grows each month, so it is re-fetched
  and replaced (``present_incomplete``);
- month files of monthly means (``{date:%Y-%m}``, ERA5T): one month each.

Rolling products (``source.window: rolling``, ERA5T; docs/runbook-era5t.md)
plan from the day after the newest final month to ``latency_days`` ago,
accept the expvers in ``accept_expver``, and are expired (``expired``,
scripts/expire_rolling.py) once the final product holds the period.

Final products (ERA5) plan only final data: a period is planned once it is
``final_lag_months`` old (``final_through``), and every downloaded time step
must carry the source's ``expver`` (``0001``, final ERA5; ERA5T is
``0005``). Present files can be audited for ERA5T (``check_expver``):
those are ``present_preliminary`` and planned for replacement.

Planning reads the store only inside the window (``stat``, plus a header
read for year files and, with ``check_expver``, every present file). It
never lists the whole product tree and makes no network calls; the CDS has
no listing to compare with.

Nothing here writes to the store.
"""

from __future__ import annotations

import calendar
import json
import os
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import cast

import polars as pl

from whoi_cmip.download import NC_LOCK, FetchError, GroupFetcher
from whoi_cmip.manifest import FetchItem, ProductGroup, ProductManifest

STATUSES = (
    "missing",
    "present_ok",
    "present_incomplete",
    "present_preliminary",
    "present_unreadable",
)
# Statuses that plan a fetch, and whether the fetch replaces a store file.
# "refresh" (rolling products, plan_product.py --refresh): a present file
# re-fetched to compare (compare_refresh.py); only a differing one is replaced.
PLANNED = {
    "missing": False,
    "present_incomplete": True,
    "present_preliminary": True,
    "refresh": True,
}
# Monthly means are published around the 6th of the next month: a month file
# whose month ended less than this before the window end is at the edge.
MONTHLY_EDGE_DAYS = 10

EXPECTED_SCHEMA = {
    "rel_path": pl.String,
    "product": pl.String,
    "group": pl.String,
    "frequency": pl.String,
    "level": pl.String,
    "variable_id": pl.String,
    "period": pl.String,
    "cds_dataset": pl.String,
    "request": pl.String,  # JSON
    "n_steps": pl.Int64,
    "time_first": pl.String,
    "time_last": pl.String,
}
STATUS_SCHEMA = {
    **EXPECTED_SCHEMA,
    "local_path": pl.String,
    "local_size": pl.Int64,
    "local_n_time": pl.Int64,
    "local_expver": pl.String,
    "reference_path": pl.String,
    "status": pl.String,
    "detail": pl.String,
}


# --- dates -------------------------------------------------------------------


def month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def add_months(d: date, n: int) -> date:
    """First day of the month ``n`` months from ``d``'s month."""
    k = d.year * 12 + d.month - 1 + n
    return date(k // 12, k % 12 + 1, 1)


def final_through(today: date, lag_months: int) -> date:
    """Last day of the newest month that is final: the month ``lag_months``
    before ``today``'s month (2026-11-19, lag 3 -> 2026-08-31)."""
    m = add_months(today, -lag_months)
    return month_end(m.year, m.month)


def default_window(today: date, lag_months: int, months: int = 12) -> tuple[date, date]:
    end = final_through(today, lag_months)
    return add_months(end, -(months - 1)), end


def rolling_window(
    today: date, lag_months: int, latency_days: int
) -> tuple[date, date]:
    """ERA5T: the day after the newest final month to ``latency_days`` ago
    (2026-12-11, lag 3, latency 6 -> 2026-10-01..2026-12-05)."""
    start = final_through(today, lag_months) + timedelta(days=1)
    return start, today - timedelta(days=latency_days)


def window_for(m: ProductManifest, today: date) -> tuple[date, date]:
    """The default plan window of a cds product."""
    src = m.source
    if src.window == "rolling":
        return rolling_window(today, src.final_lag_months, src.latency_days)
    return default_window(today, src.final_lag_months)


def edge_from(m: ProductManifest, end: date) -> date | None:
    """First day of the latency edge of a rolling window ending ``end``
    (None for final products: nothing is at an edge)."""
    if m.source.window != "rolling":
        return None
    return end - timedelta(days=max(m.source.edge_days - 1, 0))


# --- expected files ------------------------------------------------------------


def _request(
    m: ProductManifest,
    g: ProductGroup,
    var: str,
    year: int,
    months: list[int],
    day: int | None,
) -> dict:
    """The CDS request for one file; ``variable`` is the API value
    (``source.request_names``), which can differ from the store's name."""
    r: dict = {
        "product_type": [g.cds.product_type],
        "variable": [m.source.request_name(var)],
        "year": [f"{year:04d}"],
        "month": [f"{m:02d}" for m in months],
    }
    if day is not None:
        r["day"] = [f"{day:02d}"]
    r |= g.cds.request
    r.setdefault("data_format", "netcdf")
    r.setdefault("download_format", "unarchived")
    return r


def _local(m: ProductManifest, g: ProductGroup, var: str, fields: dict) -> str:
    fname = g.file_pattern.format(variable=var, **fields)
    local = g.template.format(
        remote_dir=g.remote_dir,
        file=fname,
        frequency=g.frequency,
        level=g.level,
        variable=var,
        year=fields.get("year"),
    )
    return f"{m.store_prefix}/{local}"


def expected(m: ProductManifest, start: date, end: date) -> pl.DataFrame:
    """One row per file of the cds groups inside [start, end]: daily files for
    each day, year files for each year with the months through ``end``."""
    if not m.is_cds:
        raise ValueError(f"{m.product}: not a cds product")
    rows = []
    for g in m.groups:
        if g.cds is None:
            continue
        lo = max(start, g.cds.start)
        base = {
            "product": m.product,
            "group": g.remote_dir,
            "frequency": g.frequency,
            "level": g.level,
            "cds_dataset": g.cds.dataset,
        }
        if g.cds_monthly:
            d = date(lo.year, lo.month, 1)
            if d < lo:  # a month starting before the window is not planned
                d = add_months(d, 1)
            while month_end(d.year, d.month) <= end:
                for var in g.cds_variables:
                    t = f"{d.year:04d}-{d.month:02d}-01T00:00:00"
                    rows.append(
                        base
                        | {
                            "rel_path": _local(m, g, var, {"date": d}),
                            "variable_id": var,
                            "period": f"{d.year:04d}-{d.month:02d}",
                            "request": json.dumps(
                                _request(m, g, var, d.year, [d.month], None)
                            ),
                            "n_steps": 1,
                            "time_first": t,
                            "time_last": t,
                        }
                    )
                d = add_months(d, 1)
            continue
        if g.cds_daily:
            times = sorted(g.cds.request["time"])
            d = lo
            while d <= end:
                for var in g.cds_variables:
                    rows.append(
                        base
                        | {
                            "rel_path": _local(m, g, var, {"date": d}),
                            "variable_id": var,
                            "period": d.isoformat(),
                            "request": json.dumps(
                                _request(m, g, var, d.year, [d.month], d.day)
                            ),
                            "n_steps": len(times),
                            "time_first": f"{d.isoformat()}T{times[0]}:00",
                            "time_last": f"{d.isoformat()}T{times[-1]}:00",
                        }
                    )
                d += timedelta(days=1)
            continue
        yr = m.year_range(g)
        for y in range(lo.year, end.year + 1):
            if yr and y < yr[0]:
                continue
            first = g.cds.start.month if y == g.cds.start.year else 1
            last = 12 if y < end.year else end.month
            if y == end.year and end != month_end(y, end.month):
                last -= 1
            if last < first:
                continue
            months = list(range(first, last + 1))
            for var in g.cds_variables:
                rows.append(
                    base
                    | {
                        "rel_path": _local(m, g, var, {"year": y}),
                        "variable_id": var,
                        "period": str(y),
                        "request": json.dumps(_request(m, g, var, y, months, None)),
                        "n_steps": len(months),
                        "time_first": f"{y:04d}-{first:02d}-01T00:00:00",
                        "time_last": f"{y:04d}-{last:02d}-01T00:00:00",
                    }
                )
    return pl.DataFrame(rows, schema=EXPECTED_SCHEMA)


# --- store -------------------------------------------------------------------


def expver_ok(ev: list[str], accepted: list[str]) -> bool:
    """Every step's expver is an accepted one. With one accepted value (final
    ERA5) that means all steps are the same; a rolling product accepting
    ``0005`` and ``0001`` takes a mix, which is normal at the final/ERA5T
    boundary (accumulations at 00:00 of the first ERA5T day are final)."""
    return bool(ev) and set(ev) <= set(accepted)


def read_expver(path: str | os.PathLike) -> tuple[int | None, list[str] | None]:
    """(time steps, expver per step) of a file; expver None if the file has
    none (old-CDS files). Raises on unreadable files."""
    import netCDF4

    from whoi_cmip.ncinfo import time_var

    with netCDF4.Dataset(path, mode="r") as ds:
        t = time_var(ds)
        n = int(ds.variables[t].shape[0]) if t and ds.variables[t].ndim else None
        if "expver" not in ds.variables:
            return n, None
        v = ds.variables["expver"][...]
        vals = v.tolist() if hasattr(v, "tolist") else v
        return n, [str(x) for x in (vals if isinstance(vals, list) else [vals])]


def _newest_in_dir(store: Path, m: ProductManifest, g: ProductGroup, var: str):
    """Newest store file of (group, variable) by its date/year in the name,
    from one directory listing (names only, no stat)."""
    from whoi_cmip.catalog.reanalysis import group_regex

    probe = _local(m, g, var, {"date": date(2000, 1, 1)} if g.dated else {"year": 0})
    d = store / Path(probe).parent
    rx = group_regex(g)
    root = store / m.store_prefix
    best = None
    try:
        names = os.listdir(d)
    except FileNotFoundError:
        return None
    for name in names:
        rel = (d / name).relative_to(root).as_posix()
        hit = rx.fullmatch(rel)
        if hit and hit["variable"] == var:
            key = hit.groupdict().get("date") or hit.groupdict().get("year")
            if best is None or key > best[0]:
                best = (key, d / name)
    return str(best[1]) if best else None


def status(
    exp: pl.DataFrame,
    m: ProductManifest,
    store_root: str | os.PathLike,
    check_expver: bool = False,
) -> pl.DataFrame:
    """Store status of each expected file. ``missing``; ``present_ok``;
    ``present_incomplete`` (a year file with fewer months than now final);
    ``present_preliminary`` (``check_expver``: the steps do not share one
    accepted expver, e.g. ERA5T in ERA5); ``present_unreadable`` (report
    only: the repair path handles damaged files)."""
    store = Path(store_root)
    want = m.source.accepted_expvers
    groups = {g.remote_dir: g for g in m.groups if g.cds is not None}
    rows = []
    for r in exp.to_dicts():
        p = store / r["rel_path"]
        r |= {k: None for k in STATUS_SCHEMA if k not in r}
        try:
            st = p.stat()
        except FileNotFoundError:
            r["status"] = "missing"
            rows.append(r)
            continue
        r["local_path"], r["local_size"] = str(p), st.st_size
        yearly = groups[r["group"]].yearly
        r["status"] = "present_ok"
        if yearly or check_expver:
            try:
                n, ev = read_expver(p)
            except OSError, RuntimeError, ValueError, KeyError, IndexError:
                r["status"], r["detail"] = "present_unreadable", "header not readable"
                rows.append(r)
                continue
            r["local_n_time"] = n
            if ev is not None:
                r["local_expver"] = ",".join(sorted(set(ev)))
            if check_expver and ev is not None and not expver_ok(ev, want):
                r["status"] = "present_preliminary"
                r["detail"] = f"expver {r['local_expver']}, want {'/'.join(want)}"
            elif yearly and n is not None and n < r["n_steps"]:
                r["status"] = "present_incomplete"
                r["detail"] = f"{n} months, {r['n_steps']} final"
        rows.append(r)
    out = pl.DataFrame(rows, schema=STATUS_SCHEMA)
    return _references(out, m, store)


def _references(st: pl.DataFrame, m: ProductManifest, store: Path) -> pl.DataFrame:
    """reference_path: for a replacement, the file it replaces; otherwise the
    newest present file of the same (group, variable) in the window, else the
    newest one in the variable's directory."""
    groups = {g.remote_dir: g for g in m.groups if g.cds is not None}
    newest: dict[tuple[str, str], str | None] = {}
    present = st.filter(pl.col("status") == "present_ok").sort("period")
    for r in present.iter_rows(named=True):
        newest[(r["group"], r["variable_id"])] = r["local_path"]
    refs = []
    for r in st.iter_rows(named=True):
        key = (r["group"], r["variable_id"])
        if r["status"] in ("present_incomplete", "present_preliminary", "refresh"):
            refs.append(r["local_path"])
            continue
        if key not in newest:
            newest[key] = _newest_in_dir(store, m, groups[key[0]], key[1])
        refs.append(newest[key])
    return st.with_columns(reference_path=pl.Series(refs, dtype=pl.String))


def _at_edge(r: dict, edge: date | None) -> bool:
    if edge is None:
        return False
    p = r["period"]
    if len(p) == 10:  # a day
        return date.fromisoformat(p) >= edge
    if len(p) == 7:  # a month
        y, mo = int(p[:4]), int(p[5:])
        return month_end(y, mo) >= edge - timedelta(days=MONTHLY_EDGE_DAYS)
    return False


def fill_references(
    st: pl.DataFrame, ref: ProductManifest, store_root: str | os.PathLike
) -> pl.DataFrame:
    """Rows with no reference_path get the newest file of the same group
    (remote_dir) and variable in product ``ref`` (an empty ERA5T tree checks
    its first downloads against ERA5)."""
    store = Path(store_root)
    groups = {g.remote_dir: g for g in ref.groups if g.cds is not None}
    cache: dict[tuple[str, str], str | None] = {}
    refs = []
    for r in st.iter_rows(named=True):
        key = (r["group"], r["variable_id"])
        if r["reference_path"] is None and key[0] in groups:
            if key not in cache:
                g = groups[key[0]]
                cache[key] = (
                    _newest_in_dir(store, ref, g, key[1])
                    if key[1] in g.variables
                    else None
                )
            refs.append(cache[key])
        else:
            refs.append(r["reference_path"])
    return st.with_columns(reference_path=pl.Series(refs, dtype=pl.String))


def fetch_items(
    st: pl.DataFrame, m: ProductManifest, edge: date | None = None
) -> list[FetchItem]:
    """Fetch items of the planned rows. ``edge`` (``edge_from``): files from
    that day on are ``edge`` items (rolling products)."""
    todo = st.filter(pl.col("status").is_in(list(PLANNED)))
    accept = m.source.accept_expver or None
    return [
        FetchItem(
            rel_path=r["rel_path"],
            variable_id=r["variable_id"],
            cds_dataset=r["cds_dataset"],
            request=json.loads(r["request"]),
            n_steps=r["n_steps"],
            time_first=r["time_first"],
            time_last=r["time_last"],
            expver=m.source.expver,
            accept_expver=accept,
            edge=r["status"] == "missing" and _at_edge(r, edge),
            reference_path=r["reference_path"],
            replaces=PLANNED[r["status"]],
            reason=r["status"],
        )
        for r in todo.sort("rel_path").iter_rows(named=True)
    ]


# --- fetch -------------------------------------------------------------------

# fetcher(item, target) writes the requested file to target, or raises.
Fetcher = Callable[[FetchItem, Path], None]


def cdsapi_fetcher() -> Fetcher:
    """Fetch with ``cdsapi``. Credentials come from the account's own
    ``~/.cdsapirc`` (or CDSAPI_URL / CDSAPI_KEY); never from the repo."""
    import threading

    import cdsapi

    local = threading.local()

    def fetch(item: FetchItem, target: Path) -> None:
        try:
            if not hasattr(local, "client"):
                local.client = cdsapi.Client(quiet=True, progress=False)
            local.client.retrieve(item.cds_dataset, dict(item.request), str(target))
        except Exception as exc:  # cdsapi raises bare Exception
            raise FetchError(f"{type(exc).__name__}: {exc}") from exc

    return fetch


# --- month requests ------------------------------------------------------------
# One CDS request per variable and month instead of one per day: requests
# spend most of their time in the CDS queue, so ~30x fewer requests is much
# faster (ECMWF's own advice: loop over months). The month file is split
# into the usual daily files, which are then checked one by one.


def month_key(item: FetchItem) -> tuple | None:
    """Items with the same key go in one request: daily items (``day`` in
    the request) of the same dataset, variable, year and month. None (not
    grouped) for other items, e.g. monthly-means year files. Edge days of a
    rolling product (maybe not on the CDS yet) get their own request, so a
    refused edge request cannot fail the settled days of the month."""
    req = item.request or {}
    if "day" not in req or item.cds_dataset is None:
        return None
    rest = {k: v for k, v in req.items() if k != "day"}
    return (item.cds_dataset, json.dumps(rest, sort_keys=True), item.edge)


def month_item(items: list[FetchItem]) -> FetchItem:
    """The request for a group: the first item's, with every day wanted."""
    days: set[str] = set()
    for i in items:
        d = (i.request or {})["day"]
        days.update([d] if isinstance(d, str) else d)
    req = dict(items[0].request or {})
    req["day"] = sorted(days)
    first = min(i.time_first for i in items if i.time_first)
    last = max(i.time_last for i in items if i.time_last)
    n = sum(i.n_steps or 0 for i in items)
    return items[0].model_copy(
        update={
            "request": req,
            "rel_path": items[0].rel_path + ".month",
            "n_steps": n,
            "time_first": first,
            "time_last": last,
            "reference_path": None,
            "replaces": False,
        }
    )


def split_steps(src: str | os.PathLike, items: list[FetchItem], parts: list[Path]):
    """Write, for each item, the time steps of ``src`` from its
    ``time_first`` to ``time_last`` to its part file. Dimensions, types,
    attributes, fill values and compression are kept, chunks are the
    netCDF default (as in CDS's daily files), and values are copied raw (no
    unpacking). An item with no steps gets no file."""
    import netCDF4

    from whoi_cmip.ncinfo import time_var

    with netCDF4.Dataset(src, "r") as ds:
        ds.set_auto_maskandscale(False)
        tn = time_var(ds)
        if tn is None:
            raise FetchError(f"no time variable in the month file {src}")
        steps = [_iso(t) for t in _steps_iso(ds, tn)]
        for it, part in zip(items, parts):
            lo, hi = _iso(it.time_first), _iso(it.time_last)
            if lo is None or hi is None:
                continue
            idx = [k for k, t in enumerate(steps) if t is not None and lo <= t <= hi]
            if not idx:
                continue
            if idx != list(range(idx[0], idx[-1] + 1)):
                raise FetchError(f"steps for {it.rel_path} not contiguous in {src}")
            _write_subset(ds, part, tn, idx[0], idx[-1] + 1)


def _steps_iso(ds, name: str) -> list[str]:
    import netCDF4

    t = ds.variables[name]
    cal = getattr(t, "calendar", "standard")
    import numpy as np

    vals = np.atleast_1d(netCDF4.num2date(t[:], t.units, cal))
    return [d.isoformat() for d in vals]


def _write_subset(src, path: Path, tdim: str, i0: int, i1: int) -> None:
    import netCDF4

    with netCDF4.Dataset(path, "w", format=src.data_model) as out:
        out.setncatts({k: src.getncattr(k) for k in src.ncattrs()})
        for name, dim in src.dimensions.items():
            out.createDimension(name, (i1 - i0) if name == tdim else len(dim))
        for name, v in src.variables.items():
            f = v.filters() or {}
            kw: dict = {}
            if f.get("zlib"):
                kw.update(zlib=True, complevel=f.get("complevel", 4))
            if f.get("shuffle"):
                kw["shuffle"] = True
            # chunked: the library's default chunks for the day's shape,
            # which is what CDS's own daily files have (2026-12-07 pilot)
            if v.chunking() == "contiguous" and v.dimensions:
                kw["contiguous"] = True
            attrs = {k: v.getncattr(k) for k in v.ncattrs()}
            fill = attrs.pop("_FillValue", None)
            dtype = str if v.dtype is str else v.dtype
            nv = out.createVariable(name, dtype, v.dimensions, fill_value=fill, **kw)
            nv.set_auto_maskandscale(False)
            nv.setncatts(attrs)
            if tdim in v.dimensions:
                sl = tuple(
                    slice(i0, i1) if d == tdim else slice(None) for d in v.dimensions
                )
                nv[...] = v[sl]
            elif v.dimensions:
                nv[...] = v[...]
            else:
                nv.assignValue(v.getValue())


def month_fetcher(fetch: Fetcher) -> GroupFetcher:
    """A group fetcher from a single-request ``fetch``: request the month
    (``month_item``) into a temporary file next to the first part, split it
    into the parts, remove it."""

    def fetch_group(items: list[FetchItem], parts: list[Path]) -> None:
        if len(items) == 1:
            fetch(items[0], parts[0])
            return
        big = month_item(items)
        tmp = parts[0].with_name(parts[0].name + ".month")
        try:
            fetch(big, tmp)
            with NC_LOCK:  # netCDF/HDF5 is not thread-safe
                split_steps(tmp, items, parts)
        except FetchError:
            raise
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            raise FetchError(f"month split: {type(exc).__name__}: {exc}") from exc
        finally:
            tmp.unlink(missing_ok=True)

    return cast(GroupFetcher, fetch_group)  # items are FetchItems


# --- check -------------------------------------------------------------------


def _iso(s: str | None) -> str | None:
    return s[:19] if s else None


def _shape(ds, var: str, time_name: str | None) -> tuple:
    """Grid shape: the dims other than time (and the old-CDS ``expver`` dim)."""
    v = ds.variables[var]
    skip = {time_name, "expver"}
    return tuple(n for d, n in zip(v.dimensions, v.shape) if d not in skip)


def _levels(ds) -> list[float] | None:
    for name in ("pressure_level", "level"):
        if name in ds.variables:
            return sorted(float(x) for x in ds.variables[name][:])
    return None


def check_fetched(path: str | os.PathLike, item: FetchItem) -> str | None:
    """Content check for a downloaded CDS file. Returns the problem or None.

    Readable NetCDF with one data variable; exactly ``n_steps`` time steps
    from ``time_first`` to ``time_last``; every step's ``expver`` is the
    source's; same variable name, units, grid and levels as
    ``reference_path`` (old-CDS files may name it by GRIB code, see
    ``_ref_name``); for a replacement, the months the old file held as
    final are unchanged."""
    import netCDF4
    import numpy as np

    from whoi_cmip.ncinfo import NC_ERRORS, check_file, time_var

    row = check_file(path)
    if row["nc_status"] != "ok":
        return f"nc_status={row['nc_status']}: {row['nc_error']}"
    dv = row["data_vars"] or []
    if len(dv) != 1:
        return f"expected one data variable, got {dv}"
    var = dv[0]
    if row["n_time"] != item.n_steps:
        return f"{row['n_time']} time steps, expected {item.n_steps}"
    got = (_iso(row["time_first"]), _iso(row["time_last"]))
    want = (item.time_first, item.time_last)
    if "day" not in (item.request or {}):
        # monthly means: accumulations are stamped 06:00, others 00:00
        got, want = tuple(g and g[:10] for g in got), tuple(w[:10] for w in want)
    if got != want:
        return f"time {got[0]}..{got[1]}, expected {want[0]}..{want[1]}"
    try:
        _, ev = read_expver(path)
    except NC_ERRORS as exc:
        return f"expver: {type(exc).__name__}: {exc}"
    if item.expver is not None:
        accepted = item.accept_expver or [item.expver]
        if ev is None:
            return "no expver variable"
        if not expver_ok(ev, accepted):
            return f"expver {sorted(set(ev))}, expected one of {accepted}"
    ref = item.reference_path
    if not ref or not os.path.exists(ref):
        return None
    try:
        with (
            netCDF4.Dataset(path, mode="r") as new,
            netCDF4.Dataset(ref, mode="r") as old,
        ):
            ov = _ref_name(new, old, var)
            if ov is None:
                return f"variable {var} not in reference {ref}"
            tn, to = time_var(new), time_var(old)
            for what, a, b in (
                (
                    "units",
                    getattr(new.variables[var], "units", None),
                    getattr(old.variables[ov], "units", None),
                ),
                ("grid", _shape(new, var, tn), _shape(old, ov, to)),
                ("levels", _levels(new), _levels(old)),
            ):
                if a != b:
                    return f"{what} {a!r} differs from reference {b!r} ({ref})"
            # a rolling product's replacement is a republished ERA5T file:
            # its values are expected to differ
            final_rewrite = item.accept_expver is None
            if (
                item.replaces
                and final_rewrite
                and "expver" in old.variables
                and to
                and tn
            ):
                return _same_final_steps(new, old, var, ov, tn, to, item.expver, np)
    except NC_ERRORS as exc:
        return f"reference compare: {type(exc).__name__}: {exc}"
    return None


def _ref_name(new, old, var: str) -> str | None:
    """The reference file's name for ``var``. Old-CDS files name some fields
    by GRIB code (``p71.162``); the new CDS uses the short name (``viwve``)
    and records ``GRIB_paramId`` 162071. Only that exact code matches."""
    if var in old.variables:
        return var
    pid = getattr(new.variables[var], "GRIB_paramId", None)
    if pid is None:
        return None
    code = f"p{int(pid) % 1000}.{int(pid) // 1000}"
    return code if code in old.variables else None


def _steps(ds, name: str) -> list[str]:
    """Time steps as ISO strings (files differ in time units)."""
    import netCDF4

    t = ds.variables[name]
    cal = getattr(t, "calendar", "standard")
    return [str(d)[:19] for d in netCDF4.num2date(t[:], t.units, cal)]


def _final_in_old(old, ov: str, want: str, np):
    """(time index, values) for each step the old file holds as final.

    Two old layouts: new-CDS files have an ``expver`` value per time step;
    old-CDS files mixing ERA5 and ERA5T have an ``expver`` dimension (1, 5)
    and each step is filled under one of them, masked under the other."""
    v = old.variables[ov]
    ev = old.variables["expver"][:].tolist()
    if "expver" in v.dimensions:
        k = v.dimensions.index("expver") - 1  # axis once time is indexed
        if int(want) not in [int(x) for x in ev]:
            return
        e = [int(x) for x in ev].index(int(want))
        for i in range(v.shape[0]):
            a = np.ma.take(v[i], e, axis=k)
            if not np.ma.getmaskarray(a).all():
                yield i, a
    else:
        for i, x in enumerate(ev):
            if str(x) == want:
                yield i, v[i]


def _same_final_steps(new, old, var, ov, tn, to, want, np) -> str | None:
    """Steps the old file held with the final expver must be equal in the
    new file (a year-file rewrite only adds months). Old values packed as
    short integers are compared within one packing step."""
    ot, nt = _steps(old, to), _steps(new, tn)
    pos = {t: i for i, t in enumerate(nt)}
    atol = float(getattr(old.variables[ov], "scale_factor", 0.0))
    for i, a in _final_in_old(old, ov, want, np):
        j = pos.get(ot[i])
        if j is None:
            return f"final step {ot[i]} of the replaced file is missing"
        b = new.variables[var][j]
        if not np.ma.allclose(a, b, rtol=1e-6, atol=atol):
            return f"final step {ot[i]} differs from the replaced file"
    return None


# --- report helpers ----------------------------------------------------------


def summary(st: pl.DataFrame) -> pl.DataFrame:
    """Files and period range by (group, status)."""
    return (
        st.group_by("group", "status")
        .agg(
            files=pl.len(),
            first=pl.col("period").min(),
            last=pl.col("period").max(),
        )
        .sort("group", "status")
    )


# --- rolling products: expiry ----------------------------------------------------
# A rolling product's file (ERA5T) is deleted once it is before the window and
# the final product (ERA5) holds its whole period as final data. Nothing here
# deletes: scripts/expire_rolling.py does, after re-checking each file.

EXPIRY_SCHEMA = {
    "path": pl.String,
    "rel_path": pl.String,
    "group": pl.String,
    "variable_id": pl.String,
    "period": pl.String,
    "size": pl.Int64,
    "final_path": pl.String,
    "status": pl.String,  # expire / keep_in_window / keep_no_final / unknown_file
    "detail": pl.String,
}


def rolling_files(m: ProductManifest, store_root: str | os.PathLike) -> list[dict]:
    """Files of a rolling product's cds groups on the store: one listing per
    (group, variable) directory; names that match no group are
    ``unknown_file`` (never expired)."""
    from whoi_cmip.catalog.reanalysis import group_regex

    store = Path(store_root)
    root = store / m.store_prefix
    out = []
    for g in m.groups:
        if g.cds is None:
            continue
        rx = group_regex(g)
        for var in g.variables:
            probe = _local(m, g, var, {"date": date(2000, 1, 1)})
            d = store / Path(probe).parent
            try:
                names = sorted(os.listdir(d))
            except FileNotFoundError:
                continue
            for name in names:
                p = d / name
                rel = p.relative_to(root).as_posix()
                hit = rx.fullmatch(rel)
                ok = hit is not None and hit["variable"] == var and not p.is_symlink()
                out.append(
                    {
                        "path": str(p),
                        "rel_path": p.relative_to(store).as_posix(),
                        "group": g.remote_dir,
                        "variable_id": var,
                        "period": hit["date"] if ok else None,
                        "size": p.lstat().st_size,
                        "known": ok and p.is_file(),
                    }
                )
    return out


def _final_steps(path: Path) -> list[tuple[str, str | None]]:
    """(ISO time, expver) per step of a final-product file."""
    import netCDF4

    from whoi_cmip.ncinfo import time_var

    with netCDF4.Dataset(path, mode="r") as ds:
        tn = time_var(ds)
        if tn is None:
            return []
        steps = _steps(ds, tn)
        ev: list = [None] * len(steps)
        if "expver" in ds.variables and ds.variables["expver"].dimensions == (tn,):
            v = ds.variables["expver"][...]
            ev = [str(x) for x in (v.tolist() if hasattr(v, "tolist") else [v])]
    return list(zip(steps, ev))


def final_holds(
    m_final: ProductManifest,
    store_root: str | os.PathLike,
    group: str,
    variable: str,
    period: str,
) -> tuple[bool, str | None, str]:
    """(held, final file, why): whether the final product holds the whole
    period (a day ``YYYY-MM-DD`` or a month ``YYYY-MM``) of ``variable`` in
    the group with the same ``remote_dir``, every step with its expver.
    Unreadable or missing files are not held."""
    store = Path(store_root)
    want = m_final.source.expver
    g = next(
        (x for x in m_final.groups if x.remote_dir == group and x.cds is not None),
        None,
    )
    if g is None or variable not in g.variables:
        return False, None, f"no final group {group} with {variable}"
    y = int(period[:4])
    if g.dated:
        if len(period) != 10 or not g.cds_daily:
            return False, None, f"final group {group} is daily, period {period}"
        rel = _local(m_final, g, variable, {"date": date.fromisoformat(period)})
        need = len(g.cds.request["time"])
    elif g.yearly:
        rel = _local(m_final, g, variable, {"year": y})
        need = 1
    else:
        return False, None, f"final group {group}: no date or year files"
    path = store / rel
    if not path.is_file():
        return False, str(path), "final file missing"
    try:
        steps = _final_steps(path)
    except (OSError, RuntimeError, ValueError, KeyError, IndexError) as exc:
        return False, str(path), f"final file unreadable: {type(exc).__name__}"
    mine = [ev for t, ev in steps if t.startswith(period)]
    if len(mine) < need:
        return False, str(path), f"final file has {len(mine)} steps of {period}"
    if any(ev != want for ev in mine):
        return False, str(path), f"final file {period} not all expver {want}"
    return True, str(path), "final"


def expired(
    m: ProductManifest,
    m_final: ProductManifest,
    store_root: str | os.PathLike,
    today: date,
) -> pl.DataFrame:
    """Every file of rolling product ``m`` with an expiry status: ``expire``
    (before the window, and ``final_holds``), ``keep_in_window``,
    ``keep_no_final`` (before the window, final not there yet) or
    ``unknown_file`` (matches no group: never expired)."""
    if m.source is None or m.source.window != "rolling":
        raise ValueError(f"{m.product}: not a rolling product")
    if m_final.source is None or m_final.source.window != "final":
        raise ValueError(f"{m_final.product}: not a final product")
    start, _ = window_for(m, today)
    rows = []
    for f in rolling_files(m, store_root):
        known = f.pop("known")
        r = f | {"final_path": None, "status": None, "detail": None}
        if not known:
            r["status"], r["detail"] = "unknown_file", "matches no group"
        elif _period_end(r["period"]) >= start:
            r["status"] = "keep_in_window"
        else:
            held, fp, why = final_holds(
                m_final, store_root, r["group"], r["variable_id"], r["period"]
            )
            r["final_path"], r["detail"] = fp, why
            r["status"] = "expire" if held else "keep_no_final"
        rows.append(r)
    return pl.DataFrame(rows, schema=EXPIRY_SCHEMA)


def _period_end(period: str) -> date:
    if len(period) == 7:
        return month_end(int(period[:4]), int(period[5:]))
    return date.fromisoformat(period)


# --- rolling products: refresh -----------------------------------------------
# ERA5T can be republished with no flag. A weekly refresh re-fetches every
# month file in the window and one day per variable, and compares values.


def refresh_rows(st: pl.DataFrame, today: date) -> pl.DataFrame:
    """Mark the present files a refresh re-fetches: every month file, and
    for each daily (group, variable) one present day, rotating weekly."""
    week = today.toordinal() // 7
    pick: set[str] = set()
    ok = st.filter(pl.col("status") == "present_ok")
    for i, ((_, _), sub) in enumerate(
        ok.sort("period").group_by("group", "variable_id", maintain_order=True)
    ):
        periods = sub["period"].to_list()
        if periods and len(periods[0]) == 7:
            pick.update(sub["rel_path"].to_list())
        elif periods:
            pick.add(sub["rel_path"][(week + i) % len(periods)])
    return st.with_columns(
        status=pl.when(pl.col("rel_path").is_in(sorted(pick)))
        .then(pl.lit("refresh"))
        .otherwise(pl.col("status"))
    )


def same_data(a: str | os.PathLike, b: str | os.PathLike) -> str | None:
    """None if two files hold the same steps, expver and values of their
    one data variable, else what differs."""
    import netCDF4
    import numpy as np

    from whoi_cmip.ncinfo import time_var

    with netCDF4.Dataset(a, "r") as x, netCDF4.Dataset(b, "r") as y:
        tx, ty = time_var(x), time_var(y)
        if _steps(x, tx) != _steps(y, ty):
            return "time steps differ"
        ex = read_expver(a)[1]
        ey = read_expver(b)[1]
        if ex != ey:
            return f"expver {sorted(set(ex or []))} vs {sorted(set(ey or []))}"
        skip = {tx, "expver", "number", "latitude", "longitude", "pressure_level"}
        names = sorted(set(x.variables) - skip)
        if names != sorted(set(y.variables) - skip):
            return "variables differ"
        for n in names:
            va, vb = x.variables[n][...], y.variables[n][...]
            if va.shape != vb.shape:
                return f"{n}: shape differs"
            if (
                not np.ma.allequal(va, vb)
                or (np.ma.getmaskarray(va) != np.ma.getmaskarray(vb)).any()
            ):
                return f"{n}: values differ"
    return None
