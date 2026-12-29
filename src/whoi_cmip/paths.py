"""Store locations on VAST: the one list of default paths.

Python defaults use these constants. The sbatch and shell scripts keep their
own ``${VAR:-/proj/cmip6/...}`` defaults so they run without Python;
``tests/test_paths.py`` checks those against this list, so change both
together. Scripts that write or delete still take their roots as required
arguments (no default) so each run names its target.
"""

from __future__ import annotations

from pathlib import PurePosixPath

ROOT = PurePosixPath("/proj/cmip6")
DATA = ROOT / "data"  # live data tree (DRS layout); catalog paths start here
CATALOG = ROOT / "catalog"
NEXT = CATALOG / "next"  # built catalogs waiting for checks
LIVE = CATALOG / "live"  # checked catalogs the site and users read
NCINFO = CATALOG / "ncinfo"  # check_nc.py results: <tree>/<date>/ncinfo_*.parquet
VOCAB_CACHE = CATALOG / "vocab-cache"  # scan_var_attrs.py samples, kept between runs
SITE = ROOT / "site"  # published site releases; the VM pulls from here
UPDATES = ROOT / "updates"  # one directory per run: <product or "audit">/<stamp>/
LOGS = ROOT / "logs"  # Slurm job logs and cron.log
STAGING = ROOT / "tmp" / "staging"  # downloads land here before install
QUARANTINE = ROOT / "tmp" / "quarantine"  # files replaced by an update

ALL = {
    "ROOT": ROOT,
    "DATA": DATA,
    "CATALOG": CATALOG,
    "NEXT": NEXT,
    "LIVE": LIVE,
    "NCINFO": NCINFO,
    "VOCAB_CACHE": VOCAB_CACHE,
    "SITE": SITE,
    "UPDATES": UPDATES,
    "LOGS": LOGS,
    "STAGING": STAGING,
    "QUARANTINE": QUARANTINE,
}
