"""Write site/_store-stats.md: the store's size and file counts as static
Markdown tables, included by site/store.qmd.

Run by Quarto as a pre-render step (see site/_quarto.yml), after
summarize_catalog.py has written site/data/. Reads:
    data/products.json      catalogued totals (stats) and every product
    data/holdings.json      inventory of the products not in the catalog
                            (summarize_other.py --site-json); optional
    data/site_config.json   catalog version; optional

Missing products.json gives a short note instead of the tables, so the site
still renders.

Example:
    uv run scripts/write_store_stats.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
OUT_NAME = "_store-stats.md"


def _read(path: Path, empty):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError, json.JSONDecodeError:
        return empty


def _n(x: float | None, digits: int = 0) -> str:
    return "—" if x is None else f"{x:,.{digits}f}"


def _name(key: str) -> str:
    return "CMIP6" if key == "cmip6" else key


def _inv_files(inv: dict) -> int:
    return inv.get("n_files", (inv.get("n_nc") or 0) + (inv.get("n_other") or 0))


def rows(products: dict, holdings: dict) -> list[dict]:
    """One row per product: name, catalogued, datasets, files, TB (None if
    not known). Catalogued: from stats; others: from the inventory."""
    inv = holdings.get("products", {})
    out = []
    for key, p in products.items():
        st = p.get("stats")
        if st:
            out.append(
                {
                    "key": key,
                    "catalogued": True,
                    "datasets": st["n_datasets"],
                    "files": st["n_files"],
                    "tb": st["size_gb"] / 1000,
                }
            )
        elif not p.get("catalogued"):
            i = inv.get(key)
            out.append(
                {
                    "key": key,
                    "catalogued": False,
                    "datasets": None,
                    "files": _inv_files(i) if i else None,
                    "tb": i.get("size_tb") if i else None,
                }
            )
    return out


def _total(rs: list[dict], k: str) -> float | None:
    vals = [r[k] for r in rs if r[k] is not None]
    return sum(vals) if vals else None


def markdown(products: dict, holdings: dict, config: dict) -> str:
    if not products:
        return (
            "*Store totals are not available in this build "
            "(no `data/products.json`).*\n"
        )
    rs = rows(products, holdings)
    cat = [r for r in rs if r["catalogued"]]
    other = [r for r in rs if not r["catalogued"]]
    n_inv = sum(r["files"] is not None for r in other)
    lines = []
    src = []
    if config.get("catalog_version"):
        src.append(f"catalog of {config['catalog_version']}")
    if holdings.get("generated"):
        src.append(f"inventory of {holdings['generated']}")
    if src:
        lines += [f"Counts from the {' and the '.join(src)}.", ""]

    lines += [
        "## Totals {#totals}",
        "",
        "| | Products | Datasets | Files | Size (TB) |",
        "|---|---:|---:|---:|---:|",
        (
            f"| In the catalog | {len(cat)} | {_n(_total(cat, 'datasets'))} "
            f"| {_n(_total(cat, 'files'))} | {_n(_total(cat, 'tb'), 2)} |"
        ),
        (
            f"| Not in the catalog | {len(other)} | — "
            f"| {_n(_total(other, 'files'))} | {_n(_total(other, 'tb'), 2)} |"
        ),
    ]
    if n_inv:
        lines.append(
            f"| **Total** | **{len(rs)}** | **{_n(_total(cat, 'datasets'))}** "
            f"| **{_n(_total(rs, 'files'))}** | **{_n(_total(rs, 'tb'), 2)}** |"
        )
    lines.append("")
    if other and n_inv < len(other):
        lines += [
            (
                f"Products not in the catalog: file counts and sizes cover {n_inv} "
                f"of {len(other)} (the others are not in the inventory yet)."
            ),
            "",
        ]

    lines += [
        "## By product {#by-product}",
        "",
        "Largest first. Datasets are counted only for products in the catalog.",
        "",
        "| Product | In catalog | Datasets | Files | Size (TB) |",
        "|---|---|---:|---:|---:|",
    ]
    for r in sorted(rs, key=lambda r: (-(r["tb"] or -1), r["key"])):
        name = _name(r["key"])
        lines.append(
            f"| [{name}](holdings.qmd#{r['key']}) | {'yes' if r['catalogued'] else 'no'} "
            f"| {_n(r['datasets'])} | {_n(r['files'])} | {_n(r['tb'], 2)} |"
        )
    lines.append("")

    by_model = products.get("cmip6", {}).get("stats", {}).get("by_model")
    if by_model:
        lines += [
            "## CMIP6 by model {#cmip6-by-model}",
            "",
            "Each model opens the [browser](browse.qmd) filtered to it.",
            "",
            "| Model (source_id) | Datasets | Files | Size (GB) |",
            "|---|---:|---:|---:|",
        ]
        for m in by_model:
            lines.append(
                f"| [{m['source_id']}](browse.html?source_id={m['source_id']}) "
                f"| {_n(m['n_datasets'])} | {_n(m['n_files'])} "
                f"| {_n(m['size_gb'], 1)} |"
            )
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site", default=str(SITE), help="site directory")
    args = ap.parse_args(argv)
    site = Path(args.site)
    data = site / "data"
    text = markdown(
        _read(data / "products.json", {}),
        _read(data / "holdings.json", {}),
        _read(data / "site_config.json", {}),
    )
    (site / OUT_NAME).write_text(
        "<!-- generated by scripts/write_store_stats.py; do not edit -->\n\n" + text
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
