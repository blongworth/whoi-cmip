"""Summarize intake-esm catalog CSVs into the site's dataset-level summary.

--catalog may be given more than once. A later catalog replaces every row of
earlier catalogs in the same file-list shard (collection + source_id or
product), so ``--catalog sample.csv --catalog whoi_20crv3.csv`` swaps the
sample's synthetic 20CRv3 for the real one and keeps the rest of the sample.

Only reads the catalogs; writes to --out:
    catalog_summary.json      one record per dataset (catalog_schema.SUMMARY_SCHEMA)
    catalog_summary.parquet   same, with --parquet
    catalog_stats.json        headline counts and the source catalogs
    files/<shard>.json        dataset_id -> file paths relative to the
                              dataset's relative_path, one shard per
                              source_id (cmip6) or product (reanalysis)
    products.json             with --products: product -> description,
                              citation, license, acknowledgment (dataset
                              page), catalogued, path, years, caveats,
                              open_kwargs, the Products page fields (title,
                              kind, realm, domain, ...) and, for catalogued
                              products, stats (datasets, files, GB,
                              frequencies, years, variables; CMIP6 also
                              models, experiments, by_model)
    variables.json            store vocabulary rows (--vocab,
                              whoi_cmip_vocabulary.csv) for the variables in
                              the summary (SITE_VOCAB_COLS); the browser joins
                              them to datasets by VOCAB_JOIN_KEYS. Empty list
                              without --vocab
    facet_labels.json         facet -> value -> description from the CMIP6
                              controlled vocabulary snapshot
                              (--sources/cmip6_cv.csv), for values in the
                              summary; {} if the snapshot is missing

``relative_path`` is the dataset directory relative to --root (for non-CMIP6
products split into year dirs, the directory that holds them all). The
summary never contains absolute paths; the site adds prefixes from its config.

Example:
    uv run scripts/summarize_catalog.py \\
        --catalog /proj/cmip6/catalog/live/whoi_cmip6.csv \\
        --catalog /proj/cmip6/catalog/live/whoi_20crv3.csv --out site/data
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import polars as pl

from whoi_cmip.catalog_schema import (
    CATALOG_SCHEMA,
    DATASET_KEYS,
    DEFAULT_DATA_ROOT,
    SUMMARY_SCHEMA,
    VOCAB_SCHEMA,
    dataset_id_expr,
    read_catalog,
)
from whoi_cmip.manifest import CatalogsManifest, ProductManifest, load
from whoi_cmip.vocab_sources import CV_SCHEMA, SOURCE_FILES

GB = 1e9
# Catalog names (CSV stem, which is also the descriptor id) of synthetic catalogs.
SYNTHETIC_CATALOGS = {"sample_catalog"}
# Vocabulary key shared with the summary (no catalog: the summary has none).
VOCAB_JOIN_KEYS = ["collection", "product", "table_id", "level", "variable_id"]
SITE_VOCAB_COLS = [
    *VOCAB_JOIN_KEYS,
    "nc_name",
    "long_name",
    "standard_name",
    "units",
    "description",
    "realm",
    "source",
    "source_version",
]


def shard_expr() -> pl.Expr:
    """File-list shard of a row: one per source_id (cmip6) or product."""
    return pl.format(
        "files/{}.{}.json", "collection", pl.coalesce("source_id", "product")
    )


def _common_dir(dirs: list[str]) -> str:
    return os.path.commonpath(dirs) if len(dirs) > 1 else dirs[0]


def summarize(lf: pl.LazyFrame, root: str = DEFAULT_DATA_ROOT) -> pl.LazyFrame:
    prefix = root.rstrip("/") + "/"
    return (
        lf.with_columns(
            relative_path=pl.col("path")
            .str.strip_prefix(prefix)
            .str.replace(r"/[^/]*$", ""),
            time_start=pl.col("time_range").str.split("-").list.first(),
            time_end=pl.col("time_range").str.split("-").list.last(),
        )
        .group_by(DATASET_KEYS)
        .agg(
            time_start=pl.col("time_start").min(),
            time_end=pl.col("time_end").max(),
            n_files=pl.len(),
            size_gb=(pl.col("size_bytes").sum() / GB).round(3),
            relative_path=pl.col("relative_path").unique().sort(),
            n_dirs=pl.col("relative_path").n_unique(),
        )
        .with_columns(
            relative_path=pl.col("relative_path").map_elements(
                _common_dir, return_dtype=pl.String
            )
        )
        .with_columns(
            dataset_id_expr(),
            file_list=shard_expr(),
        )
        .sort("dataset_id")
    )


def file_lists(lf: pl.LazyFrame) -> dict[str, dict[str, list[str]]]:
    """{file_list shard: {dataset_id: [file paths]}}.

    Paths are relative to the dataset's ``relative_path`` (the common directory
    of its files), so datasets spread over subdirectories (e.g. one per year)
    keep them: ``2020/<name>.nc``.
    """
    df = (
        lf.with_columns(dataset_id_expr(), shard=shard_expr())
        .group_by("shard", "dataset_id")
        .agg(pl.col("path").sort())
        .sort("shard", "dataset_id")
        .collect()
    )
    out: dict[str, dict[str, list[str]]] = {}
    for r in df.iter_rows(named=True):
        paths = r["path"]
        base = _common_dir([os.path.dirname(p) for p in paths]) + "/"
        out.setdefault(r["shard"], {})[r["dataset_id"]] = [
            p.removeprefix(base) for p in paths
        ]
    return out


def combine(catalogs: list[tuple[str, pl.DataFrame]]) -> pl.DataFrame:
    """Stack catalogs; a later one replaces earlier rows in shards it covers.

    Adds a ``catalog`` column with the name of the catalog each row came from.
    """
    out = pl.DataFrame(
        schema={**CATALOG_SCHEMA, "catalog": pl.String, "shard": pl.String}
    )
    for name, df in catalogs:
        df = df.with_columns(catalog=pl.lit(name), shard=shard_expr())
        out = pl.concat(
            [out.filter(~pl.col("shard").is_in(df["shard"].unique().implode())), df]
        )
    return out.drop("shard")


def _rel_root(root: str, data_root: str) -> str | None:
    prefix = data_root.rstrip("/") + "/"
    return root.rstrip("/").removeprefix(prefix) if root.startswith(prefix) else None


def product_info(
    catalogs_yaml: str | Path, data_root: str = DEFAULT_DATA_ROOT
) -> dict[str, dict]:
    """{product: {description, citation, license, acknowledgment, catalogued,
    path, years, caveats, open_kwargs, <ProductGuide fields>}} for every
    product in ``catalogs.yaml`` (enabled or not) and every ``listed``
    holding (``catalogued: false``). A reanalysis spec's
    citation/license/acknowledgment fill in what the entry leaves out. Keys
    are the catalog ``product`` facet (the spec's ``product`` for
    reanalysis, the entry ``name`` otherwise; ``cmip6`` for the CMIP6
    collection, whose datasets have no product). ``path`` is relative to
    ``data_root`` (None if the root is outside it)."""
    path = Path(catalogs_yaml)
    m = load(path, CatalogsManifest)
    out = {}
    for p in m.products:
        info = {
            "description": p.description,
            "citation": p.citation,
            "license": p.license,
            "acknowledgment": p.acknowledgment,
            "catalogued": p.enabled,
            "path": _rel_root(p.root, data_root),
            "years": p.years,
            "caveats": p.caveats,
            "open_kwargs": p.open_kwargs.kwargs() if p.open_kwargs else None,
            **p.guide(),
        }
        key = p.name
        if p.spec:
            spec = load(path.parent / p.spec, ProductManifest)
            key = spec.product
            info["description"] = info["description"] or spec.title
            for k in ("citation", "license", "acknowledgment"):
                info[k] = info[k] or getattr(spec, k)
        out[key] = info
    for h in m.listed:
        out[h.name] = {
            "description": h.description,
            "citation": h.citation,
            "license": h.license,
            "acknowledgment": h.acknowledgment,
            "catalogued": False,
            "path": h.path,
            "years": h.years,
            "caveats": h.caveats,
            "open_kwargs": None,
            **h.guide(),
        }
    return out


# CMIP6 table_id -> frequency (first match; "6hrPlev" before "hr").
_TABLE_FREQ = (
    ("subhr", "subhr"),
    ("1hr", "1hr"),
    ("3hr", "3hr"),
    ("6hr", "6hr"),
    ("hr", "1hr"),
    ("day", "day"),
    ("mon", "mon"),
    ("dec", "dec"),
    ("yr", "yr"),
    ("fx", "fx"),
)


def table_frequency(table_id: str | None) -> str | None:
    """Frequency of a CMIP6 table (``Amon`` -> ``mon``, ``6hrPlev`` -> ``6hr``,
    ``Ofx`` -> ``fx``); None if unknown."""
    t = (table_id or "").lower()
    return next((f for k, f in _TABLE_FREQ if k in t), None)


def product_stats(ds: pl.DataFrame, top: int = 40) -> dict[str, dict]:
    """Per product (``product``, or ``collection`` for CMIP6) of the dataset
    summary: datasets, files, GB, frequencies, first and last year, number of
    variables and the ``top`` most common. CMIP6 also gets models,
    experiments (most common first) and per-model totals (``by_model``, for
    the Store contents page). Sums match the summary, so the Products page
    agrees with Browse."""
    df = ds.with_columns(
        key=pl.coalesce("product", "collection"),
        freq=pl.coalesce(
            "frequency",
            pl.col("table_id").map_elements(table_frequency, return_dtype=pl.String),
        ),
    )
    out: dict[str, dict] = {}
    for (key,), g in df.group_by("key", maintain_order=True):
        var_n = (
            g.select(pl.col("variable_id").str.split(","))
            .explode("variable_id")
            .drop_nulls()
            .group_by("variable_id")
            .len()
            .sort(["len", "variable_id"], descending=[True, False])
        )
        years = (
            g.select(
                lo=pl.col("time_start").str.slice(0, 4).cast(pl.Int32, strict=False),
                hi=pl.col("time_end").str.slice(0, 4).cast(pl.Int32, strict=False),
            )
            .select(pl.col("lo").min(), pl.col("hi").max())
            .row(0)
        )
        st = {
            "n_datasets": g.height,
            "n_files": int(g["n_files"].sum()),
            "size_gb": round(float(g["size_gb"].sum()), 3),
            "frequencies": sorted(g["freq"].drop_nulls().unique().to_list()),
            "year_start": years[0],
            "year_end": years[1],
            "n_variables": var_n.height,
            "variables": var_n["variable_id"].head(top).to_list(),
        }
        if key == "cmip6":
            st["n_models"] = g["source_id"].n_unique()
            exp = g.group_by("experiment_id").len()
            st["n_experiments"] = exp.height
            st["experiments"] = (
                exp.sort(["len", "experiment_id"], descending=[True, False])
                .head(8)["experiment_id"]
                .to_list()
            )
            st["by_model"] = (
                g.group_by("source_id")
                .agg(
                    n_datasets=pl.len(),
                    n_files=pl.col("n_files").sum(),
                    size_gb=pl.col("size_gb").sum().round(3),
                )
                .sort("source_id")
                .to_dicts()
            )
        out[key] = st
    return dict(sorted(out.items()))


def site_vocabulary(vocab: pl.DataFrame, ds: pl.DataFrame) -> pl.DataFrame:
    """Vocabulary rows for the variables in the summary ``ds``, with only
    the columns the site uses."""
    return (
        vocab.join(
            ds.select(VOCAB_JOIN_KEYS).unique(),
            on=VOCAB_JOIN_KEYS,
            how="semi",
            nulls_equal=True,
        )
        .select(SITE_VOCAB_COLS)
        .unique(maintain_order=True)
        .sort(SITE_VOCAB_COLS[:6], nulls_last=True)
    )


def facet_labels(cv: pl.DataFrame, ds: pl.DataFrame) -> dict[str, dict[str, str]]:
    """{facet: {value: description}} for the CV values found in ``ds``."""
    out: dict[str, dict[str, str]] = {}
    for facet, g in cv.drop_nulls("description").group_by("facet", maintain_order=True):
        (name,) = facet
        if name not in ds.columns:
            continue
        present = set(ds[name].drop_nulls().to_list())
        labels = {
            v: d
            for v, d in g.select("value", "description").iter_rows()
            if v in present
        }
        if labels:
            out[name] = dict(sorted(labels.items()))
    return dict(sorted(out.items()))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--catalog",
        action="append",
        required=True,
        help="intake-esm catalog CSV; repeat to combine (later ones win per shard)",
    )
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--root", default=DEFAULT_DATA_ROOT, help="data root prefix")
    ap.add_argument("--parquet", action="store_true", help="also write parquet")
    ap.add_argument(
        "--products",
        help="catalogs.yaml: write products.json (dataset and Products pages)",
    )
    ap.add_argument(
        "--vocab", help="whoi_cmip_vocabulary.csv: write variables.json for the site"
    )
    ap.add_argument(
        "--sources",
        default="vocab/sources",
        help="vocabulary snapshots (cmip6_cv.csv): write facet_labels.json",
    )
    args = ap.parse_args(argv)

    prefix = args.root.rstrip("/") + "/"
    catalogs = []
    for path in args.catalog:
        name = Path(path).stem
        df = read_catalog(path)
        if (n_bad := df.filter(~pl.col("path").str.starts_with(prefix)).height) > 0:
            ap.error(f"{name}: {n_bad} paths do not start with --root {prefix}")
        if not df["path"].is_unique().all():
            ap.error(f"{name}: duplicate paths")
        ids = summarize(df.lazy(), args.root).select("dataset_id").collect()
        if not ids["dataset_id"].is_unique().all():
            ap.error(f"{name}: duplicate dataset_id")
        catalogs.append((name, df))
    if len({n for n, _ in catalogs}) < len(catalogs):
        ap.error("catalog names (file stems) must be unique")

    rows = combine(catalogs)
    lf = rows.drop("catalog").lazy()
    ds = summarize(lf, args.root).collect()
    # CMIP6 and reanalysis datasets are one directory each; generic products
    # may split a dataset over year dirs (relative_path is their parent)
    split = (pl.col("n_dirs") > 1) & pl.col("collection").is_in(["cmip6", "reanalysis"])
    if (n_split := ds.filter(split).height) > 0:
        ap.error(f"{n_split} datasets span more than one directory")
    if not ds["dataset_id"].is_unique().all():
        ap.error("duplicate dataset_id across catalogs")
    ds = ds.select(list(SUMMARY_SCHEMA)).cast(pl.Schema(SUMMARY_SCHEMA))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    ds.write_json(out / "catalog_summary.json")
    files_dir = out / "files"
    files_dir.mkdir(exist_ok=True)
    for old in files_dir.glob("*.json"):
        old.unlink()
    for shard, lists in file_lists(lf).items():
        (out / shard).write_text(json.dumps(lists, separators=(",", ":")) + "\n")
    if args.parquet:
        ds.write_parquet(out / "catalog_summary.parquet")
    per_catalog = rows.select("catalog", *DATASET_KEYS).unique().group_by("catalog")
    n_by_catalog = dict(per_catalog.len().iter_rows())
    stats = {
        "catalogs": [
            {
                "name": name,
                "n_datasets": n_by_catalog.get(name, 0),
                "synthetic": name in SYNTHETIC_CATALOGS,
            }
            for name, _ in catalogs
        ],
        "n_datasets": ds.height,
        "n_files": int(ds["n_files"].sum()),
        "size_tb": round(float(ds["size_gb"].sum()) / 1000, 3),
        "by_collection": {
            r["collection"]: r["len"]
            for r in ds.group_by("collection").len().sort("collection").to_dicts()
        },
        "by_product": {
            r["product"]: r["len"]
            for r in ds.drop_nulls("product")
            .group_by("product")
            .len()
            .sort("product")
            .to_dicts()
        },
    }
    (out / "catalog_stats.json").write_text(json.dumps(stats, indent=2) + "\n")
    if args.products:
        info = product_info(args.products, args.root)
        # Catalogued products get their totals; one missing from the manifest
        # (a synthetic sample product) gets a bare entry.
        for key, st in product_stats(ds).items():
            info.setdefault(key, {"catalogued": True})["stats"] = st
        (out / "products.json").write_text(json.dumps(info, indent=2) + "\n")
    voc = pl.DataFrame(schema={c: VOCAB_SCHEMA[c] for c in SITE_VOCAB_COLS})
    if args.vocab:
        voc = site_vocabulary(pl.read_csv(args.vocab, schema=VOCAB_SCHEMA), ds)
        n_none = ds.join(voc, on=VOCAB_JOIN_KEYS, how="anti", nulls_equal=True).height
        if n_none:
            print(f"{n_none} datasets have no vocabulary entry", file=sys.stderr)
    voc.write_json(out / "variables.json")
    cv_path = Path(args.sources) / SOURCE_FILES["cmip6-cv"][0]
    labels = {}
    if cv_path.exists():
        labels = facet_labels(pl.read_csv(cv_path, schema=CV_SCHEMA), ds)
    else:
        print(f"{cv_path} missing: facet_labels.json is empty", file=sys.stderr)
    (out / "facet_labels.json").write_text(json.dumps(labels, indent=1) + "\n")
    print(json.dumps(stats), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
