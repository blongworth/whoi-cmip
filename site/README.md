# Site (Quarto)

Static site for `cmip.whoi.edu`. Original plan: `../docs/archive/static-site-plan.md`; operations: `../docs/runbook-site.md`.

- **Quarto 1.10.19** (pinned; install the same version on HPC in `~/opt/quarto`, which `slurm/build_site.sbatch` puts on `PATH`).
- Python environment: the repo's uv project, `site` group (`uv sync --all-groups`).

```bash
# from the repo root
L=/proj/cmip6/catalog/live   # ~/mnt/cmip6/catalog/live on a mac with the mount
uv run scripts/summarize_catalog.py --catalog $L/whoi_cmip6.csv --catalog $L/whoi_20crv3.csv --products manifests/catalogs.yaml --out site/data
# add --vocab $L/whoi_cmip_vocabulary.csv once the vocabulary is in live
uv run quarto render site      # or: uv run quarto preview site
```

- `_variables.yml` holds hosts, prefixes, and addresses. `_TBD` values are
  placeholders. The pre-render step copies the browser's settings into
  `data/site_config.json`.
- `data/` is generated and not committed: the catalog summary from
  `summarize_catalog.py` (above; `variables.json`, the store vocabulary for
  the Variables page and the browser's search, is empty without `--vocab`;
  `facet_labels.json`, CMIP6 CV descriptions of facet values, comes from
  `vocab/sources/cmip6_cv.csv`)
  and `site_config.json` from the pre-render
  step. `holdings.json` (Products and Store contents pages) is the store
  inventory, which the site build copies from
  `catalog/live/whoi_holdings.json` (`docs/audit-runbook.md` 8c); for a
  local preview copy it by hand, or leave it out. For a quick preview without
  the store, build it from the test fixtures:
  `uv run scripts/summarize_catalog.py --catalog tests/fixtures/sample_catalog.csv --catalog tests/fixtures/whoi_20crv3.csv --products manifests/catalogs.yaml --vocab tests/fixtures/whoi_cmip_vocabulary.csv --out site/data`
- The dataset browser (`browse.qmd`) is a plain ES module, `js/browse.js`,
  with shared helpers in `js/common.js` (no build step; the other interactive
  pages are still OJS, see `docs/js-conversion-plan.md`). Its headless-Chrome
  tests are `tests/test_browse_page.py`: they run against `_site/`, so render
  first; without Chrome or a rendered site they are skipped (CI sets
  `REQUIRE_BROWSER=1` so they cannot be).
- `vendor/` holds pinned third-party JavaScript, CSS, and fonts (Tabulator for
  the browser, the OJS stdlib pieces the other pages use, and the cosmo
  font), so pages load nothing from CDNs. `vendor/vendor.yml` lists each file
  with its version, source URL, and sha256. `uv run scripts/vendor_js.py`
  downloads and checks them; after bumping a version, run it with `--update`
  to record the new hashes, then commit the files. `theme.scss` and
  `fonts.css` stop cosmo from loading Google Fonts.
- Light and dark themes (navbar toggle; the first visit follows the OS
  setting): `theme.scss` holds the light colors and all the rules,
  `theme-dark.scss` only overrides variables plus a few dark-only rules
  (Tabulator). New rules use the role variables (`$whoi-ink`,
  `$whoi-surface`, `$whoi-muted`, ...), not palette colors, so they work in
  both themes.
- Notebook pages also need require.js, jQuery, plotly.js and MathJax, which
  Quarto and plotly inject as CDN URLs. The post-render step
  `scripts/localize_site_scripts.py` points those at `vendor/` (each file's
  `url` and `aliases` in `vendor.yml`) and fails the render if any other
  external script or stylesheet is left. After upgrading Quarto or the plotly
  Python package, a failing render names the new URL: add it to `vendor.yml`
  and run `vendor_js.py --update`.
- Notebooks (`notebooks/*.ipynb`) are committed without outputs. Quarto writes
  outputs back into the working copies; a git filter keeps them out of commits
  (set up once per clone: `README.md`, "Notebooks in git"). `quarto render` executes
  them where the catalog is reachable (hydra, or a Mac with the mount) and
  caches results in `_freeze/` (`freeze: auto`; untracked and ignored). CI
  renders with `--no-execute`, so its pages have code but no output.
  Set `WHOI_CMIP_CATALOG` (and optionally `WHOI_CMIP_DATA_ROOT`) to point the
  quickstart at another catalog.
- `store.qmd` (Store contents) prints its tables from `site/data/` in a Python
  cell (`whoi_cmip.store_stats`), with `freeze: false` so every render picks up
  new numbers. Not a generated include: Quarto resolves includes before
  pre-render scripts run, so a gitignored include fails on a clean checkout.
  Under CI's `--no-execute` the page renders without the tables.
- Remove `old_site_url` from `_variables.yml` and the "Old site" navbar entry in
  `_quarto.yml` when the old server is retired (task 6.3).
