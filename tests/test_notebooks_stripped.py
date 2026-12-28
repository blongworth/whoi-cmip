"""Notebooks are committed without outputs (.gitattributes, nbstripout).

Reads the staged version, not the working copy: site builds write outputs
into the working copies, and the git filter keeps them out of commits.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="needs a git checkout")
def test_tracked_notebooks_have_no_outputs():
    paths = git("ls-files", "*.ipynb").splitlines()
    assert paths
    bad = [
        p
        for p in paths
        for c in json.loads(git("show", f":{p}"))["cells"]
        if c.get("outputs") or c.get("execution_count") is not None
    ]
    assert not bad, (
        f"outputs committed in {sorted(set(bad))}: set up the filter "
        '(README.md, "Notebooks in git"), then git add --renormalize'
    )
