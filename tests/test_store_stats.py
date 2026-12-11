"""scripts/write_store_stats.py: the Store contents page tables."""

import json

import write_store_stats as wss

PRODUCTS = {
    "cmip6": {
        "catalogued": True,
        "stats": {
            "n_datasets": 10,
            "n_files": 40,
            "size_gb": 3000.0,
            "by_model": [
                {
                    "source_id": "ModelA",
                    "n_datasets": 6,
                    "n_files": 30,
                    "size_gb": 2000.0,
                },
                {
                    "source_id": "ModelB",
                    "n_datasets": 4,
                    "n_files": 10,
                    "size_gb": 1000.0,
                },
            ],
        },
    },
    "era5": {
        "catalogued": True,
        "stats": {"n_datasets": 2, "n_files": 20, "size_gb": 500.0},
    },
    "cfsr": {"catalogued": False},
    "prism": {"catalogued": False},
}
HOLDINGS = {
    "generated": "2026-12-01",
    "products": {"cfsr": {"n_files": 100, "n_nc": 100, "size_tb": 4.0}},
}


def test_totals_and_tables():
    md = wss.markdown(PRODUCTS, HOLDINGS, {"catalog_version": "2026-11-30"})
    assert "catalog of 2026-11-30 and the inventory of 2026-12-01" in md
    assert "| In the catalog | 2 | 12 | 60 | 3.50 |" in md
    assert "| Not in the catalog | 2 | — | 100 | 4.00 |" in md
    assert "| **Total** | **4** | **12** | **160** | **7.50** |" in md
    assert "cover 1 of 2" in md  # prism has no inventory
    # by product: largest first, unknown sizes last
    order = [ln.split("]")[0][3:] for ln in md.splitlines() if ln.startswith("| [")]
    assert order[:4] == ["cfsr", "CMIP6", "era5", "prism"]
    assert "| [ModelA](browse.html?source_id=ModelA) | 6 | 30 | 2,000.0 |" in md


def test_no_inventory_no_total():
    md = wss.markdown(PRODUCTS, {}, {})
    assert "**Total**" not in md
    assert "| Not in the catalog | 2 | — | — | — |" in md


def test_main_writes_include(tmp_path):
    (tmp_path / "data").mkdir()
    assert wss.main(["--site", str(tmp_path)]) == 0
    assert "not available" in (tmp_path / "_store-stats.md").read_text()
    (tmp_path / "data/products.json").write_text(json.dumps(PRODUCTS))
    assert wss.main(["--site", str(tmp_path)]) == 0
    text = (tmp_path / "_store-stats.md").read_text()
    assert "## CMIP6 by model {#cmip6-by-model}" in text
