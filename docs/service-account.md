# Service account: setup, cutover and daily use

How the project moves from a personal hydra account to a shared service
account, and how maintainers work there afterwards. Status: 2026-12-28, code
ready, nothing done on hydra yet. Progress and
reasons: `docs/service-account-plan.md`. In this page `$SVC` is the account's name;
don't write the name, keys or addresses into the repo (it is public).

- The service account runs the scheduled jobs and everything that writes to
  the store. Maintainers act as it with `sudo -iu $SVC`, from their own login.
- Code and settings change through `main` on GitHub, from personal clones.
- AI agents may run on hydra under a maintainer's own account, never as
  `$SVC`: it holds the keys, and its home is shared.

## Where things are

| What | Where |
|---|---|
| Scheduled checkout | `~$SVC/whoi-cmip`: `main`, no local changes, updated with `wcmip pull` |
| Work tree | `~$SVC/whoi-cmip-work`: for work that writes manifests, on a branch |
| Keys | `~$SVC/.cdsapirc`, `~$SVC/.config/earthdata/token`, `~$SVC/.ssh/id_ed25519` (GitHub deploy key), all mode 600 |
| Job and cron logs | `/proj/cmip6/logs/` |
| Run outputs and move logs | `/proj/cmip6/updates/<product or audit>/<stamp>/` |
| Header checks, vocabulary samples | `/proj/cmip6/catalog/ncinfo/<tree>/<date>/`, `/proj/cmip6/catalog/vocab-cache/` |

Files on `/proj/cmip6` are group `sg-cmip6-mgr`, mode 664, directories 2775.
This matters for moves: they are hard links, and Linux normally refuses to
link another account's file unless you may write to it.

## Daily use

```bash
sudo -iu $SVC
wcmip status                 # checkout, cron, jobs, newest reports, live catalogs
wcmip logs                   # newest logs; wcmip logs era5t shows the last one
wcmip site --submit          # without --submit it only prints the command
wcmip pull                   # after a merge to main; refuses while a job runs
```

Reading logs and `updates/` needs no `sudo`.

Work that writes manifests (new products, repairs, replacements):

```bash
cd ~/whoi-cmip-work
git fetch && git switch -c ops/<date>-<what> origin/main
uv sync --frozen --all-groups      # then use `uv run ...` here, not `wcmip`
# plan, review, approve, apply (docs/audit-runbook.md)
git add manifests && git commit --author "Your Name <you@example.org>"
git push -u origin HEAD            # open the pull request from your own account
```

Move logs and manifests record `$SVC (for <your login>)`.

## 1. Requests (drafts, for the maintainer to send)

**To HPC support:**

> We are moving the CMIP6 store's scheduled jobs from a personal account to a
> service account on hydra. Could you please:
>
> 1. Confirm the account exists, with a home directory, and that
>    `sg-cmip6-mgr` is its group (primary, if possible).
> 2. Let the project's maintainers use `sudo -iu` to it (list to follow).
> 3. Add it to `/etc/cron.allow` on hydra-l1, and give it a Slurm association
>    with QOS `whoi`.
> 4. Confirm its home quota. It needs about two Python environments, the uv
>    cache and Quarto.
> 5. Set the setgid bit and group `sg-cmip6-mgr` on `/proj/cmip6/data` and the
>    directories below it that are owned by other accounts. New product
>    directories currently get the wrong group.
>
> Also: may maintainers run an AI coding agent on the login nodes, under
> their own accounts? Heavy work would still go through Slurm.

**To IT:**

> Could we have a mailing-list address for failure mail from the CMIP6 store's
> scheduled jobs, with the project's maintainers as members?

**On GitHub (repository settings):**

1. Deploy key: the service account's public key, with write access.
2. A ruleset on `main` that requires a pull request. Put repository admins on
   its bypass list, and not deploy keys.

## 2. Store directories and permissions (STOP: maintainer)

From the personal account that owns the files: only an owner can change a
mode. Do this after the `umask 002` change is on `main` and pulled, or new
files bring the problem back.

```bash
umask 002
mkdir -p /proj/cmip6/logs /proj/cmip6/catalog/{ncinfo,vocab-cache}
R=/proj/cmip6/updates/audit/$(date +%F)_modes; mkdir -p $R
trees=(); for t in catalog site updates logs tmp/staging tmp/quarantine \
    data/era5t data/cesm data/reanalysis; do trees+=(--tree /proj/cmip6/$t); done
uv run scripts/audit/fix_modes.py --group sg-cmip6-mgr "${trees[@]}" \
    --log 'runs/*/*moves*.jsonl' --log '/proj/cmip6/updates/*/*/*moves*.jsonl' \
    --report $R/modes.tsv              # dry run; then add --execute
```

The move logs cover files installed into `data/cmip6`, `data/era5` and
`data/ocean_reanalysis` without walking them. `other owner` rows are for HPC
support. A large tree may take more than a few seconds: use `sbatch --wrap`.

## 3. Copy run data out of the personal clone (STOP: maintainer)

Copy, don't move. Look at `ls runs/` first and choose the scope (a product, or
`audit`) for each directory.

```bash
U=/proj/cmip6/updates; C="rsync -rtv --chmod=D2775,F664 --ignore-existing"
$C runs/2026-12-11_merra2/  $U/merra2/2026-12-11/     # every run with a move log
$C runs/2026-11-12_L4/scan/ $U/audit/2026-11-12_L4/scan/
$C runs/vocab/              /proj/cmip6/catalog/vocab-cache/
$C runs/<run>/ncinfo_<tree>/ /proj/cmip6/catalog/ncinfo/<tree>/<date>/
$C logs/                    /proj/cmip6/logs/personal-clone/
```

`build_catalog.sbatch` reads every `ncinfo/<tree>/<date>/`, and the later date
wins for a file checked twice. So date a re-check after repairs later than the
check it corrects, and copy a tree's checks completely: a missing one makes
good files invalid, or lets a broken file in. Compare the first catalog built
this way with `live` before promoting it.

Keep the originals until section 5 has passed.

## 4. Set up the account

As `$SVC` on a login node. Get the script from a personal clone or the raw
file on GitHub; it is a dry run unless `--execute`, and safe to re-run.

```bash
bash setup_service_account.sh --account $SVC --mail <list address>
bash setup_service_account.sh --account $SVC --mail <list address> --execute
```

Then by hand, in an editor or with `ssh-keygen -t ed25519`: the CDS key, the
Earthdata token and the GitHub deploy key. Run the script once more to check
that each has mode 600.

## 5. Trial

- [ ] `cd ~/whoi-cmip && uv run pytest`; `wcmip status`
- [ ] `wcmip catalog build glorys12v1 --submit`; the catalog matches `live`
- [ ] `wcmip catalog promote --name whoi_glorys12v1 --next <output> --report <output>/checks/whoi_glorys12v1.json` (dry run)
- [ ] `wcmip site --submit`; `BUILD_OK` shows the right commit
- [ ] `wcmip run rollback_moves --log /proj/cmip6/updates/merra2/2026-12-11/moves.jsonl` (dry run)
- [ ] a hard link to a file owned by the personal account works:
      `ln /proj/cmip6/tmp/<test file> /proj/cmip6/tmp/<test file>.link`
- [ ] new files are group `sg-cmip6-mgr`, mode 664
- [ ] a failing job sends mail: `sbatch --mail-type=FAIL --mail-user=$CMIP_NOTIFY_EMAIL -o /proj/cmip6/logs/%x_%j.out --wrap false`

## 6. Cutover (STOP: maintainer)

Tuesday to Friday, on hydra-l1. Remove first: `--dependency=singleton` works
per account, so two crontabs would run the job twice.

1. Personal account: `scripts/schedule.sh --remove`, then `crontab -l`.
2. `$SVC`: `wcmip schedule` (every check `[ok]`), `wcmip schedule --install`,
   `crontab -l`.
3. After the next Monday run: `wcmip status`, `wcmip logs era5t`, and
   `report.md` (additions installed, catalog promoted).
4. Update "Service account" in `/proj/cmip6/README.md`, and remove this item
   from `docs/todo.md`.

To go back: `--remove` on `$SVC`, `--install` on the personal account.
