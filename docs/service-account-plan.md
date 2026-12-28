# Service account plan: `$SVC`, data out of the repo, `wcmip` commands

Approved 2026-12-28. In this page `$SVC` is the account's name (kept out of the
repo, which is public). The step-by-step commands are in
`docs/service-account.md`; this page has the reasons, order and dates.

## Progress

| Phase | State (2026-12-28) |
|---|---|
| A: data out of the repo | code done |
| B: `wcmip`, setup script | code done |
| C: requests | drafted (`docs/service-account.md`, 1); **to send** |
| D: permissions and copies | **next, on hydra** (sections 2-3), after this is merged and pulled |
| E: setup, trial, cutover | sections 4-6; not before the ERA5 October run (2027-01-08) |
| F: docs | repo docs done; `/proj/cmip6/README.md` at cutover |

Changes made while building it:

- Each move manifest records its own log file (`log`, from `plan_moves.py
  --run-dir`), not a run directory: additions and replacements of one run would
  otherwise share a log, and a rollback would undo both.
- `schedule.sh` does not check the umask: the cron line and the jobs set it.
  `wcmip status` shows it.
- `scripts/audit/fix_modes.py` does phase D's group and mode changes.
- `wcmip` is linked into `~/.local/bin`; the `.venv` is not put on `PATH`.

Not tested yet: the setup script's uv and Quarto downloads, and anything that
needs Slurm.

## Context

Operations are tied to one personal hydra account: the scheduled checkout and
its crontab, `logs/` and `runs/` inside that checkout (including move logs that
rollback needs), the CDS and Earthdata keys, and ownership of everything
written to the store.

Goal:
- `$SVC` runs the scheduled jobs. Authorized maintainers act as it with
  `sudo -iu $SVC` for updates, new products, catalogs and site builds.
- Machine-produced files live on VAST, one place per kind.
- Common actions are one command, `wcmip ...`, that works from any directory.

## Status on 2026-12-28

What changed since the previous revision of the plan:

| Change | Effect on this plan |
|---|---|
| ERA5T ran unattended and clean for the first time (`2026-W53`: 842 files planned, installed, catalog promoted) | There is a known-good job to move |
| The ERA5 October run is due by hand on 2027-01-08; the ERA5 cron line waits for two clean manual months | Cut over after it (see Timing) |
| New tree `data/cesm`, group `domain_users`, no setgid | Added to phase D |
| CMIP6 invalid-list moves done; logs in `runs/2026-12-23_*` | More run dirs to copy in phase D |
| Notebook output filter (`nbstripout`), set once per clone | Added to `$SVC` setup |
| `/proj/cmip6/README.md` says `var/` is "not managed by this project" | Logs go to a new `/proj/cmip6/logs/`, not `var/log` |

**Corrections to the previous version:**
- `sbatch --chdir` would not work. The jobs `cd` to `$SLURM_SUBMIT_DIR`, the
  directory `sbatch` was called from, so `wcmip` must call it from the repo.
- `main` is **not** protected today and has no rulesets. That is a step to do.
- The repo is public, so cloning needs no key. The deploy key is only for
  pushing.
- ncinfo is kept per **tree** (`ocean_reanalysis`, `cmems`, `prism`), not per
  product, and a later re-check overrides an earlier one.
- `var/log` and `data/` belong to another account, so the maintainer can't
  `chmod` them.
- `updates/era5` has 22 run dirs, not 24.

## Decisions

- Access: `sudo -iu $SVC`.
- Jobs use the maintainer's CDS and Earthdata keys for now; project accounts
  are a todo.
- `$SVC` pushes branches with a write deploy key, never `main`.
- In git: code, input manifests, reviewed per-run manifests (the approval
  record). On VAST: logs, run outputs, move logs, ncinfo, vocabulary cache.
- **Differs from the 2026-12-18 answer:** the checkouts are in `$SVC`'s
  home, not project space. With logs and runs moved out they hold only code.

## Layout

```
~$SVC/whoi-cmip/         scheduled checkout: clean main, pull only
~$SVC/whoi-cmip-work/    git worktree for work that writes manifests; pushes branches
/proj/cmip6/logs/                      Slurm and cron logs (new)
/proj/cmip6/updates/<scope>/<stamp>/   every run; scope = product, or `audit`
/proj/cmip6/catalog/ncinfo/<tree>/<date>/   header-check results (new)
/proj/cmip6/catalog/vocab-cache/       vocabulary attribute cache (new)
```

Group `sg-cmip6-mgr`, directories 2775, files 664.

## Who runs what

Decided 2026-12-28: Claude runs on hydra under the maintainer's own account,
**never as `$SVC`**. That account holds the CDS, Earthdata and GitHub keys,
its home is shared by every maintainer, and Claude's actions there could not be
told apart from a person's.

| Phase | Where | Who |
|---|---|---|
| A, B, F | laptop, then PR and CI | Claude; maintainer reviews and merges |
| C | - | Claude drafts, maintainer sends |
| D | hydra, maintainer's account | Claude builds the target list from the move logs and prepares commands; maintainer approves each one |
| E | hydra, `$SVC` | maintainer runs `scripts/setup_service_account.sh` and the checklist; Claude, in a second session under the maintainer's account, reads logs and checks modes |

- Before starting on hydra, confirm that HPC allows Claude on the login nodes.
  Heavy work still goes through Slurm.
- In that session keep approval prompts on, and add deny rules for
  `~/.cdsapirc`, `~/.config/earthdata`, `~/.netrc`, `~/.globus` and `~/.ssh`.
  Deny rules are a guard, not a guarantee: a shell command could still reach
  those files.
- After cutover, Claude diagnoses failures from the maintainer's account,
  since logs and `updates/` are group-readable.

## Phase A: data out of the repo

1. **`paths.py`:** add `LOGS`, `NCINFO`, `VOCAB_CACHE`, also to `ALL`.
2. **Logs:** `schedule.cron`, `submit_site_build.sh` and
   `submit_holdings_build.sh` pass `--output` under `/proj/cmip6/logs`
   (`%x_%j.out`; `%x_%A_%a.out` for arrays), and cron appends to
   `/proj/cmip6/logs/cron.log`. The `#SBATCH --output=logs/...` lines stay as
   the fallback for a plain `sbatch`.
3. **Run dirs:** job headers, docstrings and `docs/audit-runbook.md` use
   `/proj/cmip6/updates/<scope>/<date>_<label>` instead of `runs/...`. Change
   the default `OUT` in `submit_holdings_build.sh` to
   `updates/audit/<date>_holdings`. Other output roots stay required.
4. **Build inputs:**
   - `NCINFO` becomes optional in `build_catalog.sbatch`. If unset,
     `build_catalog.py --ncinfo-root` loads every `<tree>/<date>/` in date
     order. `generic.load_ncinfo` already lets the last directory win.
   - `VAR_ATTRS` defaults to the vocabulary cache.
5. **Move-log link:** optional `run_dir` on `MoveManifest`, written by
   `plan_moves.py --run-dir`. `apply_moves.py` then defaults `--log` to
   `<run_dir>/moves.jsonl`, and `rollback_moves.py` accepts `--manifest`.
6. **Group write:**
   - `umask 002` in every sbatch script that writes, and in the cron lines.
   - `archives.py:269` sets mode 644 explicitly: change it to 664.
   - This matters for moves, not just tidiness. `movelog.py` moves files with
     a hard link, and Linux normally refuses to hard-link another account's
     file unless you can write to it. A 644 file installed by one account
     could then not be moved or quarantined by the other.
7. **Who did it:** under a shared account, `getpass.getuser()` records only
   `$SVC`. Add a helper that returns `$SVC (for <SUDO_USER>)` and use it
   in `movelog.py`, `plan_moves.py`, `plan_product.py`, `plan_repairs.py`,
   `plan_additions.py` and `extract_archives.py`.
8. **Site build:** `build_site.sbatch` runs an unlocked `uv sync` in the
   checkout that ERA5T also uses. Make it `uv sync --frozen --all-groups`, and
   use `uv run --frozen` in the rest of the job.
9. **`schedule.sh`:** add checks for umask 0002, `sg-cmip6-mgr` membership and
   a writable log directory.

## Phase B: `wcmip` commands

`[project.scripts] wcmip = "whoi_cmip.cli:main"`, one flat module
`src/whoi_cmip/cli.py`. `uv sync` installs it into the checkout's `.venv`, and
`$SVC` has `~/whoi-cmip/.venv/bin` on `PATH`. In development, use
`uv run wcmip`.

It finds the repo from `__file__`, runs `sbatch` from there, and adds
`--mail-user`, `--mail-type=FAIL` (only where the job sets none; 13 of 16
don't), `--output` and umask 002. It prints the command and submits only with
`--submit`.

| Command | Does |
|---|---|
| `wcmip status` | checkout commit and state, cron block, queue, newest reports, `live` dates, site `LATEST` |
| `wcmip logs [name\|job]` | list or show logs |
| `wcmip update <product>` | `update_era5t.sbatch` or `update_product.sbatch`, singleton |
| `wcmip catalog build\|promote` | `build_catalog.sbatch`; `promote_catalog.py` (dry unless `--execute`) |
| `wcmip vocab`, `wcmip holdings` | the vocabulary and store-inventory job chains |
| `wcmip site` | `build_site.sbatch` |
| `wcmip pull` | `git pull --ff-only`, `uv sync --frozen`, then the `schedule.sh` dry run; refuses while a job from this checkout is running |
| `wcmip run <script> ...` | any other script in `scripts/` or `scripts/audit/` |

**Cron keeps calling `sbatch` directly** (a change from the last version).
Nothing alerts when cron stops submitting, so the one scheduled job shouldn't
depend on the new command importing cleanly. A test checks that `wcmip update
era5t --mode refresh --expire execute` and the cron line pass the same options.

## Phase C: requests (drafts for the maintainer to send)

**HPC / IT**
- Confirm that `$SVC` exists on hydra, with a home directory, in
  `sg-cmip6-mgr` (ideally as its primary group).
- `sudo -iu $SVC` for a named group of maintainers.
- `/etc/cron.allow` on hydra-l1, and a Slurm association with QOS `whoi`.
- Setgid on `/proj/cmip6/data` and its older subtrees, which other accounts
  own. Without it each new product tree gets the wrong group, as `cesm` did.
- Home quota for two `.venv`s, the uv cache and Quarto.
- A list address for failure mail.

**GitHub (maintainer)**
- Write deploy key for `$SVC`.
- A ruleset on `main` requiring a pull request, with repository admins on the
  bypass list and deploy keys not. Direct pushes from the maintainer's own
  account keep working.

## Phase D: store permissions and copies (maintainer, STOP)

Only a file's owner can change its mode, so this runs from the personal
account, **after A6** so new files don't bring the problem back.

1. Create `/proj/cmip6/logs`, `catalog/ncinfo` and `catalog/vocab-cache`.
2. `chgrp sg-cmip6-mgr`, directories 2775, files `g+w`, on: `catalog/`,
   `site/`, `updates/`, `tmp/staging`, `tmp/quarantine`, `data/era5t`,
   `data/cesm`, `data/reanalysis`.
3. Files installed into older trees (`cmip6`, `era5`, `ocean_reanalysis`):
   take the list from the move logs, which record every directory created and
   file moved. This avoids scanning the store.
4. **Copy, don't move**, from the personal clone: ncinfo, `runs/vocab`, every
   run dir with a move log, and `logs/`. Keep the originals until a catalog
   build and a rollback dry run work from the new places.

## Phase E: set up, trial, cutover

0. **Setup script** (written with phase B, on the laptop):
   `scripts/setup_service_account.sh`, dry run unless `--execute`, safe to
   re-run, covered by shellcheck. It does step 1 except the keys, which the
   maintainer puts in place by hand; it only checks that they exist with mode
   600 and never reads them.
1. **Set up `$SVC`:** uv; Quarto 1.10.19; `.bashrc` (`PATH`, `umask 002`,
   `UV_LINK_MODE=copy`, `CMIP_NOTIFY_EMAIL`); keys at mode 600; clone and
   worktree; `uv sync --all-groups` in both; the three `git config` lines for
   the notebook filter (README, "Notebooks in git").
2. **Trial:**
   - test suite, `wcmip status`;
   - a generic catalog build, promote as a dry run;
   - a site build and publish;
   - a rollback dry run from a copied move log;
   - on a scratch directory under `tmp/`, move and roll back one 664 file
     owned by the personal account. This tests the hard-link rule in A6.
3. **Cutover (STOP):** `scripts/schedule.sh --remove` on the personal account
   first, then `--install` as `$SVC`. The order matters: `singleton` is per
   user, so two crontabs would not block each other.
4. **Afterwards:** work that writes manifests happens in `whoi-cmip-work` on a
   branch, committed with `--author` set to the maintainer, pushed, and merged
   by PR. Then `wcmip pull`.

## Phase F: docs

- `README.md`: setup, layout, common tasks, failures, handover.
- `CLAUDE.md`, `manifests/README.md`, `docs/audit-runbook.md`,
  `docs/runbook-era5t.md`, `docs/runbook-site.md`, `docs/era5-plan.md`,
  `docs/deploy-plan.md`.
- `/proj/cmip6/README.md` (maintainer): "Service account", `logs/`, `cesm/`.
- `docs/todo.md`: close the service account, `era5t` permissions and ncinfo
  items. Add project-owned CDS and Earthdata accounts, retention for `logs/`
  and `updates/`, and an alert for a missed cron run.

## Timing

| When | What |
|---|---|
| now | Send the phase C requests: they have the longest wait |
| before 2027-01-08 | Phases A and B, merged in small commits. After pulling the cron change, re-run `schedule.sh --install` on the personal account |
| 2027-01-08 | ERA5 October run by hand, personal account |
| after that run | Phase D, then E1-E2 |
| 2027-01-12 to 01-15, if IT is ready | Cutover. First `$SVC` run: Monday 2027-01-18, 03:00 UTC |
| February | ERA5 November run as `$SVC`, the second manual month; then enable its cron line there |

If the requests take longer, cut over in any later week, Tuesday to Friday.

**Related, not included:** the store activity ledger
(one append-only log of every store change; planned, not built). It would be more useful
once several people share one account. Build it after B.

## Verification

- `uv run ruff check && uv run ruff format --check && uv run pytest`, plus
  shellcheck in CI. New tests cover: the options `wcmip` passes for each job;
  dry by default; cron and CLI agreement; ncinfo order; `run_dir` defaults and
  old manifests still loading; the user helper; `umask 002` in each writing job.
- `schedule.sh` dry run as `$SVC`: every check `[ok]`. The personal crontab
  has no whoi-cmip block.
- A deliberately failing job mails the list address.
- First Monday run as `$SVC`: log in `/proj/cmip6/logs`, `report.md` shows
  additions installed and the catalog promoted, new files 664 and directories
  2775 in `sg-cmip6-mgr`.
- A second maintainer builds the site through `sudo`, and reads the log from
  their own login.
