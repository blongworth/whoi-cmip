"""Who ran this, for logs and manifests.

Maintainers work as the shared service account (``sudo -iu``), so the login
name alone doesn't say who acted. sudo sets ``SUDO_USER`` to the person, and
Slurm jobs submitted with ``--export=ALL`` inherit it. A cron job has none:
there the account itself is the answer.
"""

from __future__ import annotations

import getpass
import os


def who() -> str:
    """The login name, with the person behind it when run through sudo."""
    user = getpass.getuser()
    person = os.environ.get("SUDO_USER")
    if person and person not in (user, "root"):
        return f"{user} (for {person})"
    return user
