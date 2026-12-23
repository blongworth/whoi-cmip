"""Check a built intake-esm catalog. Reports only; never changes anything.

Checks: columns/types match CATALOG_SCHEMA, paths unique, key columns not
null, a sample of paths exists, intake-esm opens the catalog and
to_dataset_dict() loads a few sample datasets (a dataset that opens, or
has data variables, only with ``normalize_cds`` passes, and the detail says
so), each loaded dataset has data variables (``data_vars``: intake-esm keeps
as data only the ``nc_name`` names, so a comma-joined ``nc_name`` such as
``so,thetao,zos`` loads a multi-file dataset with every variable as a
coordinate; docs/todo.md), the dataset count did not
drop more than --max-drop vs the last good catalog (--previous), and the
invalid files (``<name>_invalid.parquet`` next to the JSON, written by
build_catalog.py) did not grow by more than --max-invalid-growth of all
files vs --previous (a manifest that misses a group leaves its files out of
the catalog and the dataset count unchanged; this catches it). With
--vocabulary, every variable key of the catalog has a row in the store
vocabulary (whoi_cmip_vocabulary.csv, scripts/build_vocab.py).

With --products (catalogs.yaml), datasets open with the product's
``open_kwargs`` (HYCOM drops ``tau``; ECCO V5 latlon needs
``decode_times=False``), as users must.

Exit 0 if every check passes, else 1. --report writes the results as JSON.

Example:
    uv run scripts/check_catalog.py --catalog catalog/next/whoi_cmip6.json \
        --previous catalog/live/whoi_cmip6.json --report runs/check.json
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import warnings
from pathlib import Path

import polars as pl

from whoi_cmip.catalog_schema import CATALOG_SCHEMA, VOCAB_SCHEMA
from whoi_cmip.manifest import CatalogsManifest, load
from whoi_cmip.vocab import catalog_keys, missing_keys

# Sample datasets are opened read-only. HDF5 file locking fails on VAST/NFS and
# makes good files fail to open. Must be set before HDF5 loads (lazy imports).
os.environ.setdefault("HDF5_USE_FILE_LOCKING", "FALSE")

REQUIRED = ("master_id", "collection", "path", "version")


def _intake_errors() -> tuple[type[BaseException], ...]:
    from intake_esm.source import ESMDataSourceError

    # ESMDataSourceError wraps per-dataset load failures in to_dataset_dict
    return (
        ESMDataSourceError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        IndexError,
        AttributeError,
    )


INTAKE_ERRORS = _intake_errors()


# ERA5 parameters the old CDS named by GRIB code (param 162xxx); the new CDS
# and the catalog's nc_name use the short name.
GRIB_SHORT_NAMES = {
    "p71.162": "viwve",
    "p72.162": "viwvn",
    "p84.162": "vimd",
    "p88.162": "vilwe",
    "p89.162": "vilwn",
    "p90.162": "viiwe",
    "p91.162": "viiwn",
}


def normalize_cds(ds):
    """``preprocess`` for ERA5 datasets that mix download formats. Files from
    the old CDS use ``time`` (calendar ``gregorian``) and, for pressure
    levels, ``level`` (int, ``millibars``, 1 to 1000), and name the vertical
    integrals by GRIB code (``p71.162``). Files from the new CDS (2022
    onward) use ``valid_time`` (``proleptic_gregorian``), ``pressure_level``
    (float, ``hPa``, 1000 to 1) and short names (``viwve``), and add
    ``number`` and ``expver``. Rename to the old dimension names and the
    short variable names (the catalog's ``nc_name``), drop the extras, put
    levels in ascending order, and make the calendars equal (they are the
    same after 1582). Meant for users too (docs/audit-findings.md,
    site/catalog.qmd)."""
    ren = {
        new: old
        for new, old in (("valid_time", "time"), ("pressure_level", "level"))
        if new in ds.dims
    }
    ren |= {k: v for k, v in GRIB_SHORT_NAMES.items() if k in ds.variables}
    ds = ds.rename(ren).drop_vars(["number", "expver"], errors="ignore")
    if "level" in ds.dims:
        ds = ds.sortby("level")
    if "time" in ds.dims and ds["time"].dtype == object:  # cftime
        ds = ds.convert_calendar("standard", dim="time", use_cftime=True)
    return ds


def demoted(ds) -> list[str]:
    """Non-index coordinates that look like data intake-esm demoted: fields
    of 3 or more dimensions, as many as the dataset's largest data variable
    (an old ERA5 file's ``p72.162`` next to the new files' ``viwvn``). Grid
    coordinates (2-D latitude) and bounds are smaller and not counted."""
    nd = max((ds[v].ndim for v in ds.data_vars), default=0)
    return sorted(
        str(c)
        for c in ds.coords
        if c not in ds.dims and ds[c].ndim >= 3 and ds[c].ndim >= nd
    )


def root_cause(exc: BaseException) -> str:
    """``Type: first line`` of the innermost cause of ``exc``
    (``ESMDataSourceError`` hides the xarray error that made a load fail)."""
    seen = {id(exc)}
    while (nxt := exc.__cause__ or exc.__context__) is not None and id(nxt) not in seen:
        seen.add(id(nxt))
        exc = nxt
    lines = str(exc).strip().splitlines()
    return f"{type(exc).__name__}: {lines[0] if lines else ''}"


def _csv(json_path: Path) -> Path:
    desc = json.loads(json_path.read_text())
    return json_path.parent / desc["catalog_file"]


def _read(json_path: Path) -> pl.DataFrame:
    return pl.read_csv(_csv(json_path), infer_schema_length=0)


def _n_invalid(json_path: Path) -> int | None:
    """Rows in build_catalog.py's ``<name>_invalid.parquet``; None if absent."""
    f = json_path.with_name(f"{json_path.stem}_invalid.parquet")
    return pl.scan_parquet(f).select(pl.len()).collect().item() if f.exists() else None


def run_checks(
    catalog: Path,
    previous: Path | None = None,
    sample_paths: int = 200,
    sample_datasets: int = 3,
    max_drop: float = 0.05,
    seed: int = 0,
    datasets: list[str] | None = None,
    open_kwargs: dict | None = None,
    vocabulary: Path | None = None,
    max_invalid_growth: float = 0.01,
) -> list[dict]:
    """``open_kwargs``: extra ``xarray_open_kwargs`` (the product's
    ``open_kwargs`` in catalogs.yaml). ``vocabulary``: store vocabulary CSV
    that must cover the catalog."""
    rng = random.Random(seed)
    xr_kw = {"use_cftime": True, **(open_kwargs or {})}
    if xr_kw.get("decode_times") is False:
        del xr_kw["use_cftime"]  # nothing to decode
    note = f" (open_kwargs {open_kwargs})" if open_kwargs else ""
    results: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        results.append({"check": name, "ok": bool(ok), "detail": detail})

    def add_data_vars(key: str, ds) -> None:
        # intake-esm keeps as data only the names in nc_name; anything else
        # becomes a coordinate (or is dropped)
        names = sorted(map(str, ds.data_vars))
        coords = sorted(str(c) for c in ds.coords if c not in ds.dims)
        if not names:
            add(
                "data_vars",
                False,
                f"{key}: no data variables; non-index coordinates: {coords}",
            )
        elif bad := demoted(ds):
            add("data_vars", False, f"{key}: {names}; data left as coordinates: {bad}")
        else:
            add("data_vars", True, f"{key}: {names}")

    def good(ds) -> bool:
        return bool(ds.data_vars) and not demoted(ds)

    raw = _read(catalog)
    cols = list(raw.columns)
    add("columns", cols == list(CATALOG_SCHEMA), f"got {cols}")
    try:
        df = raw.select(
            [pl.col(c).cast(t, strict=True) for c, t in CATALOG_SCHEMA.items()]
        )
        add("types", True)
    except (pl.exceptions.PolarsError, KeyError) as exc:
        add("types", False, str(exc).splitlines()[0])
        return results
    n_dup = df.height - df["path"].n_unique()
    add("unique_paths", n_dup == 0, f"{n_dup} duplicate paths")
    nulls = {c: df[c].null_count() for c in REQUIRED}
    add("required_not_null", not any(nulls.values()), json.dumps(nulls))

    paths = df["path"].to_list()
    sample = rng.sample(paths, min(sample_paths, len(paths)))
    missing = [p for p in sample if not os.path.exists(p)]
    add(
        "sample_paths_exist",
        not missing,
        f"{len(missing)}/{len(sample)} missing; e.g. {missing[:3]}",
    )

    n_ds = df.select("master_id", "version").n_unique() if df.height else 0
    if previous is not None and previous.exists():
        prev = _read(previous)
        p_ds = prev.select("master_id", "version").n_unique() if prev.height else 0
        ok = n_ds >= (1 - max_drop) * p_ds
        add(
            "dataset_count_vs_previous",
            ok,
            f"{p_ds} -> {n_ds} datasets ({prev.height} -> {df.height} files)",
        )
    else:
        add("dataset_count_vs_previous", True, f"no previous; {n_ds} datasets")

    n_inv = _n_invalid(catalog)
    p_inv = _n_invalid(previous) if previous is not None else None
    if n_inv is None:
        add("invalid_vs_previous", True, "no invalid list next to the catalog")
    elif p_inv is None:
        add("invalid_vs_previous", True, f"no previous invalid list; {n_inv} invalid")
    else:
        growth = n_inv - p_inv
        limit = max_invalid_growth * (df.height + n_inv)
        add(
            "invalid_vs_previous",
            growth <= limit,
            f"{p_inv} -> {n_inv} invalid files (growth limit {limit:.0f}: "
            f"{max_invalid_growth:.0%} of {df.height + n_inv} files)",
        )

    if vocabulary is not None:
        voc = pl.read_csv(vocabulary, schema=VOCAB_SCHEMA)
        miss = missing_keys(catalog_keys(_csv(catalog).stem, df), voc)
        add(
            "vocabulary_covers",
            miss.height == 0,
            f"{miss.height} variable keys not in {vocabulary.name}; "
            f"e.g. {miss.head(3).to_dicts()}",
        )

    import dask
    import intake

    # dask's threaded scheduler opens a dataset's files from several threads at
    # once; on hydra the netCDF4/HDF5 build segfaults (exit 139) when it does.
    # Open one file at a time.
    with warnings.catch_warnings(), dask.config.set(scheduler="synchronous"):
        warnings.simplefilter("ignore")
        try:
            cat = intake.open_esm_datastore(str(catalog))
            keys = list(cat.keys())
        except INTAKE_ERRORS as exc:
            add("intake_open", False, f"{type(exc).__name__}: {exc}")
            return results
        add("intake_open", len(keys) == n_ds, f"{len(keys)} keys, {n_ds} datasets")
        if datasets:
            unknown = [k for k in datasets if k not in keys]
            add("dataset_keys", not unknown, f"unknown: {unknown[:3]}")
            chosen = [k for k in datasets if k in keys]
        else:
            chosen = rng.sample(keys, min(sample_datasets, len(keys)))
        for key in chosen:
            try:
                # long runs (piControl past year 2262) mix pandas and cftime
                # time types unless cftime is forced; users need this too
                ds = cat[key](xarray_open_kwargs=xr_kw).to_dask()
                if good(ds):
                    add("to_dataset_dict", True, key + note)
                    add_data_vars(key, ds)
                    continue
                # e.g. old ERA5 files with GRIB-code names (alone, or next to
                # new files, which then load on a second time axis): retry as
                # below, and fall back to this result if that is no better
                plain = None
            except INTAKE_ERRORS as exc:
                msg = str(exc).strip().splitlines()[0]
                plain = f"{key}: {type(exc).__name__}: {msg}"
                if (cause := root_cause(exc)) != f"{type(exc).__name__}: {msg}":
                    plain += f" (cause: {cause})"
            # known case: files in two time formats; passes only with the
            # documented preprocess, which the detail records
            try:
                fixed = cat[key](
                    xarray_open_kwargs=xr_kw, preprocess=normalize_cds
                ).to_dask()
            except INTAKE_ERRORS:
                if plain is None:  # opened without preprocess, but no data
                    add("to_dataset_dict", True, key + note)
                    add_data_vars(key, ds)
                else:
                    add("to_dataset_dict", False, plain)
                continue
            if plain is None and not good(fixed):
                add("to_dataset_dict", True, key + note)
                add_data_vars(key, ds)
                continue
            add("to_dataset_dict", True, f"{key} (only with preprocess)")
            add_data_vars(key, fixed)
    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--catalog", required=True, help="catalog JSON")
    ap.add_argument("--previous", help="last good catalog JSON")
    ap.add_argument("--sample-paths", type=int, default=200)
    ap.add_argument("--sample-datasets", type=int, default=3)
    ap.add_argument("--max-drop", type=float, default=0.05)
    ap.add_argument(
        "--max-invalid-growth",
        type=float,
        default=0.01,
        help="fail if invalid files grow by more than this fraction of all files",
    )
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument(
        "--dataset",
        action="append",
        help="open this dataset key instead of a random sample (repeatable); "
        "e.g. reanalysis.era5.mon.plev.geopotential.v1",
    )
    ap.add_argument(
        "--products",
        help="catalogs.yaml: open datasets with the product's open_kwargs "
        "(product found by its output name = the catalog JSON stem)",
    )
    ap.add_argument(
        "--vocabulary", help="whoi_cmip_vocabulary.csv that must cover the catalog"
    )
    ap.add_argument("--report", help="write results JSON here")
    args = ap.parse_args(argv)

    open_kwargs = None
    if args.products:
        stem = Path(args.catalog).stem
        prods = load(args.products, CatalogsManifest).products
        prod = next((p for p in prods if p.output == stem), None)
        if prod is not None and prod.open_kwargs is not None:
            open_kwargs = prod.open_kwargs.kwargs()

    res = run_checks(
        Path(args.catalog),
        Path(args.previous) if args.previous else None,
        args.sample_paths,
        args.sample_datasets,
        args.max_drop,
        args.seed,
        args.dataset,
        open_kwargs,
        Path(args.vocabulary) if args.vocabulary else None,
        args.max_invalid_growth,
    )
    for r in res:
        print(f"{'PASS' if r['ok'] else 'FAIL'} {r['check']}: {r['detail']}")
    if args.report:
        Path(args.report).write_text(json.dumps(res, indent=2) + "\n")
    return 0 if all(r["ok"] for r in res) else 1


if __name__ == "__main__":
    sys.exit(main())
