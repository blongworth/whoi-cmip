"""Rolling products (ERA5T; docs/runbook-era5t.md): expiry, refresh, freshness.

A rolling product keeps a window of preliminary data (``cds.window_for``).
Its files are deleted once they are before the window and the final product
(ERA5) holds their whole period as final data (``expired``,
scripts/expire_rolling.py). Because the CDS can republish ERA5T without a
flag, a weekly refresh re-fetches part of the window and compares it with
the store (``refresh_rows``, ``same_data``, scripts/compare_refresh.py).
``newest_day`` is the job's freshness check.

Nothing here writes to or deletes from the store.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import polars as pl

from whoi_cmip.cds import _local, _steps, month_end, read_expver, window_for
from whoi_cmip.manifest import ProductManifest

# --- expiry ---------------------------------------------------------------------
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


# --- refresh --------------------------------------------------------------------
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


# --- freshness ------------------------------------------------------------------


def newest_day(m: ProductManifest, store_root: str | os.PathLike) -> str | None:
    """The newest day (``YYYY-MM-DD``) of a daily group's files on the
    store, or None if there are none."""
    days = [
        f["period"]
        for f in rolling_files(m, store_root)
        if f["known"] and f["period"] and len(f["period"]) == 10
    ]
    return max(days) if days else None
