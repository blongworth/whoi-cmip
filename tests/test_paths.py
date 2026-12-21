"""Shell defaults for store paths must agree with whoi_cmip.paths."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from whoi_cmip import paths

REPO = Path(__file__).resolve().parent.parent
SHELL_FILES = sorted(
    [
        *REPO.glob("slurm/*.sbatch"),
        *REPO.glob("scripts/*.sh"),
        *REPO.glob("scripts/audit/*.sh"),
    ]
)
# ${VAR:-/proj/...} or ${VAR:=/proj/...}, and plain VAR=/proj/... assignments.
DEFAULT = re.compile(
    r"\$\{(?P<var>[A-Z_]+):[-=](?P<path>/proj/[^}\s\"']*)\}"
    r"|^\s*(?P<avar>[A-Za-z_]+)=\"?(?P<apath>/proj/[^\s\"']*)",
    re.MULTILINE,
)
# Subpaths of a paths.py location that a job uses on purpose.
ALLOWED_SUBPATHS = {paths.QUARANTINE / "era5t"}
KNOWN = {str(p) for p in (*paths.ALL.values(), *ALLOWED_SUBPATHS)}


def shell_defaults() -> list[tuple[str, str, str]]:
    found = []
    for f in SHELL_FILES:
        for m in DEFAULT.finditer(f.read_text()):
            var = m["var"] or m["avar"]
            path = m["path"] or m["apath"]
            found.append((str(f.relative_to(REPO)), var, path.rstrip("/")))
    return found


def test_finds_defaults():
    # Guard against the pattern silently matching nothing.
    files = {f for f, _, _ in shell_defaults()}
    assert "slurm/update_era5t.sbatch" in files
    assert "slurm/build_site.sbatch" in files


@pytest.mark.parametrize(("file", "var", "path"), shell_defaults())
def test_shell_default_matches_paths(file, var, path):
    assert path in KNOWN, (
        f"{file}: {var} defaults to {path}, which is not in whoi_cmip/paths.py; "
        "add it there or fix the default"
    )


def test_pattern_catches_drift():
    text = 'STORE="${STORE:-/proj/cmip6/dat}"\nL=/proj/cmip6/catalog/livee\n'
    got = {
        (m["var"] or m["avar"], m["path"] or m["apath"]) for m in DEFAULT.finditer(text)
    }
    assert got == {("STORE", "/proj/cmip6/dat"), ("L", "/proj/cmip6/catalog/livee")}
    assert not {p for _, p in got} & KNOWN
