"""Playwright tests of the Products page (site/holdings.qmd, site/js/holdings.js):
cards, search, filters, links to Browse, #product links, comparison.

Same setup as test_browse_layout (needs Chrome and a rendered site; skipped
otherwise unless REQUIRE_BROWSER is set), with synthetic data/ below.
"""

from __future__ import annotations

import json

import pytest
from playwright.sync_api import Page, expect
from test_browse_layout import NARROW, WIDE, _open
from test_browse_page import CONFIG, MISSING, REQUIRED, _Server

PAGE = "holdings.html"

pytestmark = pytest.mark.skipif(
    MISSING and not REQUIRED,
    reason="needs Chrome and a rendered site (quarto render site --no-execute)",
)


def _stats(n, gb, freqs, y0=None, y1=None, variables=("tas",)):
    return {
        "n_datasets": n,
        "n_files": n * 2,
        "size_gb": gb,
        "frequencies": list(freqs),
        "year_start": y0,
        "year_end": y1,
        "n_variables": len(variables),
        "variables": list(variables),
    }


PRODUCTS = {
    "cmip6": {
        "description": "CMIP6 holdings",
        "catalogued": True,
        "path": "cmip6",
        "title": "CMIP6 climate model output",
        "kind": "model-output",
        "realm": ["atmosphere", "ocean"],
        "domain": "global",
        "provider": "WCRP",
        "summary": "CMIP coordinates climate model simulations.",
        "summary_source": "https://example.org/cmip6",
        "stats": {
            **_stats(5, 3000.0, ["mon", "day"], 1850, 2100, ("tas", "tos")),
            "n_models": 2,
            "n_experiments": 2,
            "experiments": ["historical", "piControl"],
            "by_model": [],
        },
    },
    "era5": {
        "description": "ECMWF ERA5",
        "catalogued": True,
        "path": "era5/reanalysis",
        "title": "ERA5 atmospheric reanalysis",
        "kind": "reanalysis",
        "realm": ["atmosphere", "land"],
        "domain": "global",
        "provider": "ECMWF",
        "url": "https://example.org/era5",
        "citation": "Hersbach et al. (2020)",
        "stats": _stats(4, 384.5, ["1hr", "mon"], 1979, 2024, ("2m_temperature",)),
    },
    "glorys": {
        "description": "GLORYS daily",
        "catalogued": True,
        "path": "ocean_reanalysis/glorys",
        "title": "GLORYS ocean reanalysis",
        "kind": "reanalysis",
        "realm": ["ocean"],
        "domain": "global",
        "provider": "Mercator",
        "family": "glorys",
        "stats": _stats(2, 900.0, ["day"], 1993, 2024, ("thetao", "so")),
    },
    "glorys_monthly": {
        "description": "GLORYS monthly",
        "catalogued": True,
        "path": "ocean_reanalysis/glorys_monthly",
        "title": "Monthly means",
        "family": "glorys",
        "stats": _stats(1, 100.0, ["mon"], 1993, 2024, ("thetao",)),
    },
    "hycom": {
        "description": "HYCOM NW Atlantic",
        "catalogued": True,
        "path": "ocean_reanalysis/hycom",
        "title": "HYCOM (NW Atlantic)",
        "kind": "reanalysis",
        "realm": ["ocean"],
        "domain": "NW Atlantic, 30-60N, 85-40W",
        "provider": "HYCOM",
        "stats": _stats(1, 50.0, ["day"], 1994, 2015, ("water_temp",)),
    },
    "cfsr": {
        "description": "NCEP CFSR",
        "catalogued": False,
        "path": "ocean_reanalysis/cfsr",
        "title": "CFSR",
        "kind": "reanalysis",
        "realm": ["atmosphere", "ocean"],
        "domain": "global",
        "provider": "NCEP",
        "years": "1979-2010",
        "caveats": "Being sorted out.",
    },
}
HOLDINGS = {
    "generated": "2026-12-01",
    "products": {"cfsr": {"n_files": 1200, "n_nc": 1200, "size_tb": 4.5}},
}
VOCAB = [
    {
        "collection": "ocean_reanalysis",
        "product": "glorys",
        "nc_name": "so",
        "long_name": "Sea water salinity",
        "standard_name": "sea_water_salinity",
    }
]


def _data(products=PRODUCTS) -> dict[str, bytes]:
    files = {
        "products.json": products,
        "holdings.json": HOLDINGS,
        "variables.json": VOCAB,
        "site_config.json": CONFIG,
    }
    return {k: json.dumps(v).encode() for k, v in files.items()}


@pytest.fixture
def server():
    srv = _Server(_data())
    yield srv
    srv.close()


def _go(page: Page, url: str) -> None:
    page.goto(url)
    expect(page.locator("#products")).to_have_attribute("data-ready", "true")


def _titles(page: Page) -> list[str]:
    return page.locator(".product-title").all_inner_texts()


def test_one_card_per_product_family(browser, server, request):
    page = _open(browser, request, WIDE)
    _go(page, f"{server.url}/{PAGE}")
    # the two GLORYS entries share a card, led by the first
    assert _titles(page) == [
        "CMIP6 climate model output",
        "ERA5 atmospheric reanalysis",
        "GLORYS ocean reanalysis",
        "HYCOM (NW Atlantic)",
        "CFSR",
    ]
    expect(page.locator("#products-count")).to_have_text("5 products")
    glorys = page.locator("article#glorys")
    expect(glorys).to_contain_text("3 datasets")  # 2 + 1
    expect(glorys).to_contain_text("1993–2024 · daily, monthly")
    expect(glorys.locator("a", has_text="Browse 3 datasets")).to_have_attribute(
        "href", "browse.html?product=glorys&product=glorys_monthly"
    )
    expect(page.locator("article#cmip6 a.btn", has_text="Browse")).to_have_attribute(
        "href", "browse.html?collection=cmip6"
    )
    expect(page.locator("article#cmip6")).to_contain_text("2 models")
    # the provider's description with a link to its source; others: the
    # manifest description, no link
    summary = page.locator("article#cmip6 .product-use")
    expect(summary).to_contain_text("CMIP coordinates climate model simulations.")
    expect(summary.locator("q")).to_have_count(0)
    expect(summary.locator("a")).to_have_attribute("href", "https://example.org/cmip6")
    expect(page.locator("article#era5 .product-use")).to_have_text("ECMWF ERA5")
    expect(page.locator("article#era5 .product-use a")).to_have_count(0)
    # not in the catalog: inventory size, no Browse button
    cfsr = page.locator("article#cfsr")
    expect(cfsr).to_contain_text("1,200 files · 4.5 TB")
    expect(cfsr).to_contain_text("Path only")
    expect(cfsr.locator("a", has_text="Browse")).to_have_count(0)


def test_search_and_filters(browser, server, request):
    page = _open(browser, request, WIDE)
    _go(page, f"{server.url}/{PAGE}")
    # vocabulary long names are searchable
    page.locator("#products-search").fill("salinity")
    expect(page.locator(".product-title")).to_have_count(1)
    assert _titles(page) == ["GLORYS ocean reanalysis"]
    assert "search=salinity" in page.url
    page.locator("#products-search").fill("")
    expect(page.locator(".product-title")).to_have_count(5)

    regional = page.locator('[data-facet="coverage"] li', has_text="Regional")
    expect(regional.locator(".facet-count")).to_have_text("1")
    regional.locator("input").check()
    expect(page.locator(".product-title")).to_have_count(1)
    assert _titles(page) == ["HYCOM (NW Atlantic)"]
    expect(page.locator("#products-chips")).to_contain_text("Coverage: Regional")
    assert "coverage=regional" in page.url
    page.locator("#products-chips button", has_text="Clear all").click()
    expect(page.locator(".product-title")).to_have_count(5)


def test_url_state_is_restored(browser, server, request):
    page = _open(browser, request, WIDE)
    _go(page, f"{server.url}/{PAGE}?realm=atmosphere&sort=size")
    # by size, largest first: CMIP6 3 TB, CFSR 4.5 TB, ERA5 0.38 TB
    assert _titles(page) == [
        "CFSR",
        "CMIP6 climate model output",
        "ERA5 atmospheric reanalysis",
    ]
    expect(page.locator("#products-sort")).to_have_value("size")


def test_old_other_holdings_link_shows_products_not_in_catalog(
    browser, server, request
):
    page = _open(browser, request, WIDE)
    _go(page, f"{server.url}/{PAGE}#other-holdings")
    assert _titles(page) == ["CFSR"]
    assert page.url.endswith("?catalogued=no")


def test_product_link_opens_its_card(browser, server, request):
    page = _open(browser, request, WIDE)
    # a family member opens the family's card, even when filtered out
    _go(page, f"{server.url}/{PAGE}?kind=model-output#glorys_monthly")
    card = page.locator("article#glorys")
    expect(card.locator("details.product-details")).to_have_attribute("open", "")
    expect(card.locator("tr#glorys_monthly")).to_contain_text("Monthly means")
    expect(card).to_be_in_viewport()
    # citation and path in the details
    page.goto(f"{server.url}/{PAGE}#era5")
    era5 = page.locator("article#era5")
    expect(era5.locator(".product-citation")).to_contain_text("Hersbach et al.")
    expect(era5).to_contain_text(f"{CONFIG['vast_prefix']}/era5/reanalysis")


def test_compare_products(browser, server, request):
    page = _open(browser, request, WIDE)
    _go(page, f"{server.url}/{PAGE}")
    expect(page.locator("#products-compare")).to_be_hidden()
    page.locator("article#era5 .product-compare input").check()
    expect(page.locator("#products-compare")).to_contain_text("Tick another")
    page.locator("article#hycom .product-compare input").check()
    table = page.locator(".products-compare-table")
    expect(table.locator("thead th")).to_have_count(3)
    expect(table.locator("tr", has_text="Coverage")).to_contain_text("NW Atlantic")
    assert "compare=era5%2Chycom" in page.url or "compare=era5,hycom" in page.url
    page.locator("#products-compare button", has_text="Clear comparison").click()
    expect(page.locator("#products-compare")).to_be_hidden()


def test_narrow_screen_has_no_sideways_scroll(browser, server, request):
    page = _open(browser, request, NARROW)
    _go(page, f"{server.url}/{PAGE}#era5")
    expect(page.locator("#products-filters-toggle")).to_be_visible()
    expect(page.locator("#products-facets")).to_be_hidden()
    over = page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert over <= 0


def test_missing_products_json_shows_error(browser, request):
    data = _data()
    del data["products.json"]
    server = _Server(data)
    request.addfinalizer(server.close)
    page = _open(browser, request, WIDE)
    page.goto(f"{server.url}/{PAGE}")
    expect(page.locator("#products-list .alert-danger")).to_contain_text(
        "Could not load"
    )
    expect(page.locator("#products")).to_have_attribute("aria-busy", "false")
