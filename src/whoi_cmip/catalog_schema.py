"""Column schemas for the intake-esm catalog and the site's dataset summary.

Single source of truth shared by the sample catalog generator, the site
summary (``scripts/summarize_catalog.py``), and the tests. A future
``build_catalog.py`` should write ``CATALOG_SCHEMA`` columns too.

CMIP6 facet names come from ``drs.DRS_DIR_FACETS``. Reanalysis rows use
``product``, ``frequency``, ``level`` and ``variable_id``; CMIP6-only facets
are null for them, and vice versa. ``level`` (e.g. ``2m``, ``sfc``, ``prs``)
separates reanalysis datasets that reuse one variable name at several levels
(20CRv3 ``air``); ``variable_id`` stays the native NetCDF variable name.

Generic (non-CMIP) products use the same reanalysis facets under their own
``collection`` (``ocean_reanalysis``, ``observations``). Their files often
hold several variables, so ``variable_id`` is the names joined with ``,``
(``thetao,so,zos``) and the id joins them with ``-``. ``level`` may be null
there.

``nc_name`` is the variable's name inside the files, and is the column
intake-esm keeps as data (``variable_column_name``): when it joins a
dataset's files, every other variable becomes a coordinate. It equals
``variable_id`` except where the catalog names a variable differently from
its files: ERA5 ``variable_id`` is the CDS name (``2m_temperature``) and
``nc_name`` the ECMWF short name (``t2m``; the product manifest's
``nc_names``). Multi-variable files list several names (``so,thetao,zos``),
which intake-esm cannot use until list columns work (docs/todo.md).
"""

from __future__ import annotations

import polars as pl

from whoi_cmip import drs, paths

COLLECTIONS = ("cmip6", "reanalysis", "ocean_reanalysis", "observations")

# DRS directory facets except version (version is common to all collections).
CMIP6_FACETS = drs.DRS_DIR_FACETS[:-1]
REANALYSIS_FACETS = ("product", "frequency", "level", "variable_id")
FACETS = (*CMIP6_FACETS, *(f for f in REANALYSIS_FACETS if f not in CMIP6_FACETS))

# File level, one row per NetCDF file (intake-esm CSV).
CATALOG_SCHEMA = {
    "master_id": pl.String,
    "collection": pl.String,
    "path": pl.String,
    **{f: pl.String for f in FACETS},
    "version": pl.String,
    "time_range": pl.String,
    "size_bytes": pl.Int64,
    "nc_name": pl.String,
}

# Columns that identify one dataset (down to version).
DATASET_KEYS = ["collection", *FACETS, "version"]


def nc_name_expr() -> pl.Expr:
    """``nc_name``, defaulting to ``variable_id`` where null or absent."""
    return pl.coalesce(pl.col("nc_name"), pl.col("variable_id")).alias("nc_name")


def read_catalog(source, **kwargs) -> pl.DataFrame:
    """A catalog CSV as ``CATALOG_SCHEMA`` columns, in order. Catalogs built
    before ``nc_name`` existed get it from ``variable_id``."""
    df = pl.read_csv(source, schema_overrides=CATALOG_SCHEMA, **kwargs)
    if "nc_name" not in df.columns:
        df = df.with_columns(nc_name=pl.lit(None, pl.String))
    return df.with_columns(nc_name_expr()).select(list(CATALOG_SCHEMA))


def variable_token_expr() -> pl.Expr:
    """``variable_id`` as one id token: ``thetao,so`` becomes ``thetao-so``;
    characters outside ``[A-Za-z0-9_-]`` (ERA5 ``p84.162``) become ``_``.
    Plain names are unchanged."""
    return (
        pl.col("variable_id")
        .str.replace_all(",", "-")
        .str.replace_all(r"[^A-Za-z0-9_-]", "_")
    )


def master_id_expr() -> pl.Expr:
    """ESGF-style unversioned dataset id (ESGF ``master_id``), e.g.
    ``CMIP6.CMIP.NCAR.CESM2.historical.r1i1p1f1.Amon.tas.gn``,
    ``reanalysis.20crv3.3hr.2m.air``,
    ``ocean_reanalysis.bran2020.mon.eta_t`` (null ``level`` left out) or,
    for a non-CMIP6 ensemble member (generic ``member`` rule),
    ``ocean_reanalysis.oras5.mon.ORCA025.opa0.votemper``."""
    cmip6 = pl.concat_str(
        [pl.lit("CMIP6"), *(pl.col(f) for f in CMIP6_FACETS)], separator="."
    )
    rean = pl.concat_str(
        [
            pl.col("collection"),
            *(pl.col(f) for f in REANALYSIS_FACETS[:-1]),
            pl.col("member_id"),
            variable_token_expr(),
        ],
        separator=".",
        ignore_nulls=True,
    )
    return (
        pl.when(pl.col("collection") == "cmip6")
        .then(cmip6)
        .otherwise(rean)
        .alias("master_id")
    )


def dataset_id_expr() -> pl.Expr:
    """Versioned dataset id (ESGF ``instance_id``): ``<master_id>.<version>``.

    This is also the intake-esm group key, because the descriptor groups on
    ``["master_id", "version"]`` joined with ``.``."""
    return pl.concat_str([master_id_expr(), pl.col("version")], separator=".").alias(
        "dataset_id"
    )


# Dataset level, one row per dataset (site/data/catalog_summary.json).
# relative_path is relative to the data root (e.g. "cmip6/CMIP/..."); it never
# contains an absolute path. The site builds VAST paths and URLs from prefixes.
# file_list is the site-relative JSON shard (one per source_id or product)
# mapping dataset_id -> file names, fetched on demand for download lists.
SUMMARY_SCHEMA = {
    "dataset_id": pl.String,
    "collection": pl.String,
    **{f: pl.String for f in FACETS},
    "version": pl.String,
    "time_start": pl.String,
    "time_end": pl.String,
    "n_files": pl.UInt32,
    "size_gb": pl.Float64,
    "relative_path": pl.String,
    "file_list": pl.String,
}

# Default data root; the catalog's ``path`` column starts with this. Notebooks
# and the site swap it for another prefix (HTTPS, a local copy).
DEFAULT_DATA_ROOT = str(paths.DATA)

# Store vocabulary, one row per catalogued variable: whoi_cmip_vocabulary.csv,
# shipped next to the catalogs (``vocab.py``). Keys match catalog rows:
# CMIP6 rows have ``table_id`` (``product`` and ``level`` null), the rest have
# ``product`` and maybe ``level``. ``variable_id`` is as in the catalog (may be
# ``thetao,so,zos``); ``nc_name`` is one NetCDF variable in those files.
VOCAB_KEYS = (
    "catalog",
    "collection",
    "product",
    "table_id",
    "level",
    "variable_id",
    "nc_name",
)
VOCAB_SCHEMA = {
    **{k: pl.String for k in VOCAB_KEYS},
    "long_name": pl.String,
    "standard_name": pl.String,
    "units": pl.String,
    "description": pl.String,
    "cell_methods": pl.String,
    "dimensions": pl.String,
    "realm": pl.String,
    "cf_description": pl.String,
    # cmip6-cmor-tables | ecmwf-param-db | netcdf | local (vocab/local.yaml;
    # source_version is then the definition's reference)
    "source": pl.String,
    "source_version": pl.String,
    # official definition vs the sampled file: match | units_differ |
    # missing_in_file | not_checked; null for netcdf rows (the file is the
    # source). Reported, never fixed.
    "nc_check": pl.String,
    # sampled file, relative to the data root
    "sample_path": pl.String,
}
VOCAB_NAME = "whoi_cmip_vocabulary"
