"""Extract tar.gz archives of NetCDF files into staging (ORAS5 first).

Some holdings are stored as archives (ORAS5: one ``.tar.gz`` per variable,
member and year, 12 monthly NetCDF3 files each). This module unpacks them
into the staging tree, next to where the files will be installed, and checks
every file, so the reviewed move tools can install them and quarantine the
archives (``docs/archive/oras5-plan.md``).

Per archive (``extract_archive``):

1. Read the members from the archive (the store is only read). Only regular
   files with a safe, unique, non-hidden base name are accepted; a member in a
   sub-directory keeps only its base name. The raw member's sha256 and size
   are recorded while it is unpacked into node-local ``scratch``.
2. Optionally rewrite it as NetCDF4 (``nccopy -4 -d 1 -s``: deflate level 1,
   shuffle) and, with ``compare``, check the copy holds the same variables,
   dimensions, attributes and values (raw, unmasked and unscaled; NaN equals
   NaN).
3. Check the file (``ncinfo.check_file``): status ``ok``; the variable named
   at the start of the file name is present (``expect_var``); its first time
   is in the ``YYYYMM`` named in the file name. Archives named ``_YYYY`` must
   hold exactly the 12 months of that year.
4. Copy it to ``<staging>/<rel>`` (``.part``, then rename; mode 644), where
   ``<rel>`` is the archive's directory relative to the store root plus the
   member's base name.

A file already in the store at ``<store>/<rel>`` is compared with the raw
member: identical (``store_same``) means the store copy can be replaced by the
staged one; anything else (``store_differs``) blocks the archive.

``repair_manifest`` turns the logs into one repair manifest: a ``redownload``
action per staged file (``url: archive://<archive>#<member>``, sha256 of the
staged file; ``local_path`` is the store copy it replaces, if any), then a
``quarantine`` action per archive whose members all passed.
``plan_moves.py repairs`` plans it like any repair, so installs come first and
archives are quarantined only after their files are in place.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import polars as pl

from whoi_cmip.manifest import RepairAction, RepairManifest

ARCHIVE_SUFFIX = ".tar.gz"
BUF = 8 << 20
# ORAS5: votemper_ORAS5_1m_197901_grid_T_02.nc, sosaline_ORAS5_1m_197901_r1x1.nc
DEFAULT_VAR_RE = r"^(?P<var>[A-Za-z0-9]+)_ORAS5_"
_MONTH_RE = re.compile(r"_(?P<ym>\d{6})(?:[_.])")
_YEAR_RE = re.compile(r"_(?P<y>\d{4})(?:_[^/]*)?\.tar\.gz$")

LOG_SCHEMA = {
    "archive": pl.String,
    "archive_bytes": pl.Int64,
    "archive_status": pl.String,
    "member": pl.String,
    "raw_bytes": pl.Int64,
    "raw_sha256": pl.String,
    "rel_path": pl.String,
    "staged": pl.String,
    "staged_bytes": pl.Int64,
    "staged_sha256": pl.String,
    "staged_format": pl.String,
    "store_path": pl.String,
    "status": pl.String,
    "error": pl.String,
}
# member statuses that let the archive pass
MEMBER_OK = ("ok", "store_same")


def find_archives(root: str | os.PathLike) -> list[Path]:
    """Every ``*.tar.gz`` under ``root`` (no symlinks followed), sorted."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        out += [Path(dirpath) / f for f in filenames if f.endswith(ARCHIVE_SUFFIX)]
    return sorted(p for p in out if not p.is_symlink())


def shards(root: str | os.PathLike) -> list[str]:
    """Directories holding archives, relative to ``root`` (one array task
    each: ORAS5 ``<grid>/<var>/<member>``)."""
    root = Path(root)
    return sorted({str(a.parent.relative_to(root)) for a in find_archives(root)})


def _safe_name(m: tarfile.TarInfo) -> str | None:
    """Base name of a member that may be extracted, else None."""
    pp = PurePosixPath(m.name)
    if not m.isfile() or pp.is_absolute() or ".." in pp.parts or not pp.name:
        return None
    if pp.name.startswith(".") or "/" in pp.name:
        return None
    return pp.name


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(BUF):
            h.update(chunk)
    return h.hexdigest()


def _copy_member(tf: tarfile.TarFile, m: tarfile.TarInfo, dst: Path) -> str:
    """Write member ``m`` to ``dst``; return its sha256."""
    h = hashlib.sha256()
    src = tf.extractfile(m)
    if src is None:
        raise OSError(f"cannot read member {m.name}")
    with src, open(dst, "wb") as out:
        while chunk := src.read(BUF):
            h.update(chunk)
            out.write(chunk)
    return h.hexdigest()


def same_netcdf(a: str | os.PathLike, b: str | os.PathLike) -> str | None:
    """None if the two files hold the same dimensions, variables (values,
    dtypes, attributes) and global attributes; else what differs."""
    import netCDF4
    import numpy as np

    with netCDF4.Dataset(a) as x, netCDF4.Dataset(b) as y:
        for ds in (x, y):
            ds.set_auto_maskandscale(False)
        if {k: len(v) for k, v in x.dimensions.items()} != {
            k: len(v) for k, v in y.dimensions.items()
        }:
            return "dimensions differ"
        if set(x.variables) != set(y.variables):
            return "variables differ"
        if _attrs(x) != _attrs(y):
            return "global attributes differ"
        for n, v in x.variables.items():
            w = y.variables[n]
            if v.dimensions != w.dimensions or v.dtype != w.dtype:
                return f"{n}: dims or dtype differ"
            # _FillValue etc. are kept; storage attributes are not attributes
            if _attrs(v) != _attrs(w):
                return f"{n}: attributes differ"
            p, q = v[...], w[...]
            nan = np.issubdtype(np.asarray(p).dtype, np.floating)
            if not np.array_equal(p, q, equal_nan=nan):
                return f"{n}: values differ"
    return None


def _attrs(obj) -> dict:
    import numpy as np

    out = {}
    for k in obj.ncattrs():
        v = obj.getncattr(k)
        out[k] = v.tolist() if isinstance(v, np.ndarray) else v
    return out


def _check_member(path: Path, name: str, var_re: re.Pattern | None) -> str | None:
    """Problem with an unpacked file (status), or None."""
    from whoi_cmip.ncinfo import check_file

    r = check_file(path)
    if r["nc_status"] != "ok":
        return f"nc_{r['nc_status']}"
    m = var_re.search(name) if var_re is not None else None
    if m is not None and m["var"] not in (r["data_vars"] or []):
        return "var_missing"
    if (m := _MONTH_RE.search(name)) is not None:
        ym = m["ym"]
        first = r["time_first"] or ""
        if first[:7] != f"{ym[:4]}-{ym[4:]}":
            return "time_mismatch"
    return None


def extract_archive(
    archive: str | os.PathLike,
    store_root: str | os.PathLike,
    staging_root: str | os.PathLike,
    scratch: str | os.PathLike,
    convert: bool = True,
    compare: bool = True,
    var_regex: str | None = DEFAULT_VAR_RE,
    nccopy: str = "nccopy",
) -> list[dict]:
    """Unpack one archive into staging and check it. One log row per member
    (``LOG_SCHEMA``); every row carries the archive's status (``ok`` only if
    every member passed and, for ``_YYYY`` archives, all 12 months are there).
    Never raises for a bad archive."""
    archive, store, staging = Path(archive), Path(store_root), Path(staging_root)
    rel_dir = archive.parent.relative_to(store)
    var_re = re.compile(var_regex) if var_regex else None
    work = Path(scratch) / f"x{os.getpid()}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    base = {"archive": str(archive), "archive_bytes": archive.stat().st_size}
    rows: list[dict] = []

    def row(**kw) -> dict:
        r = dict.fromkeys(LOG_SCHEMA) | base | kw
        rows.append(r)
        return r

    try:
        with tarfile.open(archive, "r:gz") as tf:
            names: set[str] = set()
            for m in tf:
                if m.isdir():
                    continue
                name = _safe_name(m)
                if name is None or name in names:
                    row(member=m.name, status="bad_member", error="unsafe or duplicate")
                    continue
                names.add(name)
                rel = str(rel_dir / name)
                r = row(member=m.name, rel_path=rel, raw_bytes=m.size)
                raw = work / name
                r["raw_sha256"] = _copy_member(tf, m, raw)
                out = raw
                r["staged_format"] = "as_archived"
                if convert:
                    out = work / f"{name}.nc4"
                    p = subprocess.run(
                        [nccopy, "-4", "-d", "1", "-s", str(raw), str(out)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    if p.returncode != 0:
                        r.update(status="convert_failed", error=p.stderr.strip()[-300:])
                        raw.unlink(missing_ok=True)
                        out.unlink(missing_ok=True)
                        continue
                    r["staged_format"] = "netcdf4"
                    if compare and (diff := same_netcdf(raw, out)):
                        r.update(status="compare_failed", error=diff)
                        raw.unlink(missing_ok=True)
                        out.unlink(missing_ok=True)
                        continue
                if problem := _check_member(out, name, var_re):
                    r.update(status=problem)
                    raw.unlink(missing_ok=True)
                    out.unlink(missing_ok=True)
                    continue
                existing = store / rel
                status = "ok"
                if os.path.lexists(existing):
                    r["store_path"] = str(existing)
                    same = existing.is_file() and not existing.is_symlink()
                    same = same and _sha256(existing) == r["raw_sha256"]
                    status = "store_same" if same else "store_differs"
                r["staged_sha256"] = _sha256(out)
                r["staged_bytes"] = out.stat().st_size
                dst = staging / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                part = dst.with_name(dst.name + ".part")
                shutil.copyfile(out, part)
                os.chmod(part, 0o644)
                if part.stat().st_size != r["staged_bytes"]:
                    part.unlink()
                    r.update(status="stage_size_mismatch")
                    continue
                os.replace(part, dst)
                r.update(staged=str(dst), status=status)
                raw.unlink(missing_ok=True)
                out.unlink(missing_ok=True)
    except (OSError, tarfile.TarError, EOFError) as exc:
        row(status="archive_error", error=f"{type(exc).__name__}: {exc}")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    status = "ok"
    if not rows:
        status = "empty"
    elif any(r["status"] not in MEMBER_OK for r in rows):
        status = "failed"
    elif (y := _YEAR_RE.search(archive.name)) is not None:
        months = {
            m["ym"]
            for r in rows
            if (m := _MONTH_RE.search(PurePosixPath(r["member"]).name))
        }
        if months != {f"{y['y']}{mm:02d}" for mm in range(1, 13)} or len(rows) != 12:
            status = "months_incomplete"
    for r in rows:
        r["archive_status"] = status
    return rows


def repair_manifest(
    log: pl.DataFrame, product: str, created_by: str, inputs: dict[str, str]
) -> tuple[RepairManifest, pl.DataFrame]:
    """(manifest, summary): installs for the members of every archive whose
    status is ``ok``, then a quarantine per such archive. ``log`` holds one
    run per archive (the CLI replaces an archive's rows when it re-runs it).
    ``summary`` is one row per archive with its status and whether it is in
    the manifest."""
    log = log.cast(LOG_SCHEMA).with_row_index("_i")
    dup = log.filter(pl.col("rel_path").is_not_null()).filter(
        pl.col("rel_path").is_duplicated()
    )
    if dup.height:
        raise ValueError(
            f"{dup.height} log rows share a rel_path (an archive logged twice?): "
            f"{dup['rel_path'].unique().sort().head(3).to_list()}"
        )
    good = log.filter(pl.col("archive_status") == "ok")
    actions: list[RepairAction] = []
    for r in good.iter_rows(named=True):
        replace = r["status"] == "store_same"
        actions.append(
            RepairAction(
                action="redownload",
                reason="replaces_store_copy" if replace else "extracted_from_archive",
                dataset_id=product,
                local_path=r["store_path"] if replace else None,
                drs_rel_path=r["rel_path"],
                url=f"archive://{r['archive']}#{r['member']}",
                checksum=r["staged_sha256"],
                checksum_type="sha256",
                size_bytes=r["staged_bytes"],
                evidence={
                    "archive": r["archive"],
                    "member": r["member"],
                    "raw_sha256": r["raw_sha256"],
                    "raw_bytes": r["raw_bytes"],
                    "format": r["staged_format"],
                },
            )
        )
    arch = (
        log.group_by("archive")
        .agg(
            pl.col("archive_status").first(),
            pl.col("archive_bytes").first(),
            n_members=pl.len(),
            staged_bytes=pl.col("staged_bytes").sum(),
            problems=pl.col("status").filter(~pl.col("status").is_in(MEMBER_OK)),
            _i=pl.col("_i").min(),
        )
        .sort("_i")
        .drop("_i")
        .with_columns(in_manifest=pl.col("archive_status") == "ok")
    )
    for r in arch.filter("in_manifest").iter_rows(named=True):
        actions.append(
            RepairAction(
                action="quarantine",
                reason="archive_extracted",
                dataset_id=product,
                local_path=r["archive"],
                evidence={
                    "n_members": r["n_members"],
                    "archive_bytes": r["archive_bytes"],
                    "staged_bytes": r["staged_bytes"],
                },
            )
        )
    m = RepairManifest(
        created=datetime.now(UTC),
        created_by=created_by,
        inputs=inputs,
        actions=actions,
    )
    return m, arch.with_columns(problems=pl.col("problems").list.join(","))
