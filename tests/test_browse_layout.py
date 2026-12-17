"""Playwright tests of the dataset browser (site/browse.qmd, site/js/browse.js):
layout, loading and error states. Older behavior tests are in
test_browse_page.py (Chrome --dump-dom); new browser tests go here.

Uses the Chrome or Chromium that test_browse_page finds (no Playwright browser
download) and its test server with synthetic data/. Needs a rendered site
(`uv run quarto render site --no-execute`); skipped otherwise, unless
REQUIRE_BROWSER is set. On failure, a Playwright trace and a screenshot go to
test-results/<test name>/ (`uv run playwright show-trace <trace.zip>`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, Route, expect
from test_browse_page import MISSING, PAGE, REQUIRED, _data, _Server

RESULTS = Path(__file__).resolve().parent.parent / "test-results"
WIDE = {"width": 1400, "height": 1000}  # filters beside the table (>= 992 px)
NARROW = {"width": 800, "height": 1000}  # filters stacked above the table

pytestmark = pytest.mark.skipif(
    MISSING and not REQUIRED,
    reason="needs Chrome and a rendered site (quarto render site --no-execute)",
)


@pytest.fixture
def server():
    srv = _Server(_data())
    yield srv
    srv.close()


def _open(browser: Browser, request, viewport) -> Page:
    """A page in a fresh context, traced; the trace is kept if the test fails."""
    ctx = browser.new_context(viewport=viewport)
    ctx.tracing.start(screenshots=True, snapshots=True)
    page = ctx.new_page()

    def finish():
        rep = getattr(request.node, "rep_call", None)
        if rep is not None and rep.failed:
            out = RESULTS / re.sub(r"[^\w.-]+", "_", request.node.name)
            out.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=out / "page.png", full_page=True)
            ctx.tracing.stop(path=out / "trace.zip")
        else:
            ctx.tracing.stop()
        ctx.close()

    request.addfinalizer(finish)
    return page


def _ready(page: Page) -> None:
    expect(page.locator("#browse")).to_have_attribute("data-ready", "true")


def _rem(page: Page) -> float:
    return float(
        page.evaluate("getComputedStyle(document.documentElement).fontSize")[:-2]
    )


def _box(page: Page, selector: str) -> dict:
    box = page.locator(selector).bounding_box()
    assert box, f"{selector} not visible"
    return box


def test_facet_titles_show_available_values(browser, server, request):
    page = _open(browser, request, WIDE)
    page.goto(f"{server.url}/{PAGE}")
    _ready(page)

    def n(key: str):
        return page.locator(f'[data-facet="{key}"] summary .facet-n')

    # variables split from "so,thetao,zos": tas, tos, pr, so, thetao, zos
    expect(n("variable_id")).to_have_text("6")
    expect(n("variable_id")).to_have_attribute("title", "6 values available")
    expect(n("experiment_id")).to_have_text("2")
    expect(n("source_id")).to_have_text("2")

    page.locator('[data-facet="source_id"] li', has_text="ModelB").locator(
        "input"
    ).check()
    expect(n("experiment_id")).to_have_text("1")  # historical only
    expect(n("variable_id")).to_have_text("2")  # tas, pr
    # a facet's own picks don't narrow it (OR within a facet)
    expect(n("source_id")).to_have_text("2")

    # right-aligned with the value counts in the list below
    title = _box(page, '[data-facet="experiment_id"] summary .facet-n')
    value = _box(page, '[data-facet="experiment_id"] li .facet-count')
    assert title["x"] + title["width"] == pytest.approx(
        value["x"] + value["width"], abs=1
    )


def test_table_ends_with_filter_panel_on_wide_screens(browser, server, request):
    page = _open(browser, request, WIDE)
    page.goto(f"{server.url}/{PAGE}")
    _ready(page)
    facets, results, table = (
        _box(page, s) for s in ("#browse-facets", ".browse-results", "#browse-table")
    )
    panel = float(
        page.locator("#browse-facets").evaluate("e => getComputedStyle(e).maxHeight")[
            :-2
        ]
    )
    foot = _box(page, "#browse-table-foot")
    assert results["y"] == pytest.approx(facets["y"], abs=1)
    assert results["height"] == pytest.approx(panel, abs=1)
    # table, then its "Rows a–b of n" line, end with the results pane
    assert foot["y"] >= table["y"] + table["height"] - 1
    assert foot["y"] + foot["height"] == pytest.approx(
        results["y"] + results["height"], abs=1
    )
    # rows scroll inside the table, not the page
    assert page.locator(".tabulator-tableholder").evaluate("e => e.clientHeight") > 0


@pytest.mark.parametrize(
    "viewport", [WIDE, {"width": 1920, "height": 1080}], ids=["1400", "1920"]
)
def test_browser_uses_full_width_and_ends_above_bar(browser, server, request, viewport):
    page = _open(browser, request, viewport)
    page.goto(f"{server.url}/{PAGE}")
    _ready(page)
    browse = _box(page, "#browse")
    # wider than the text column that Get data keeps
    assert browse["width"] > _box(page, "#gd-summary")["width"] + 200
    gutter = 1.5 * _rem(page) + 1
    assert browse["x"] <= gutter
    width = page.evaluate("document.documentElement.clientWidth")  # less scrollbar
    assert browse["x"] + browse["width"] >= width - gutter
    # scroll so the panes are in view: neither runs under the sticky bar
    page.locator(".browse-main").evaluate(
        "e => window.scrollTo(0, e.getBoundingClientRect().top + scrollY - 72)"
    )
    bar = _box(page, "#browse-bar")
    for sel in ("#browse-facets", ".browse-results"):
        box = _box(page, sel)
        assert box["y"] + box["height"] <= bar["y"] + 1, sel


def test_table_scroll_is_visible_and_keyboard_reachable(browser, server, request):
    # short viewport, so the 6 synthetic rows overflow the table
    page = _open(browser, request, {"width": 1400, "height": 420})
    page.goto(f"{server.url}/{PAGE}")
    _ready(page)
    holder = page.locator(".tabulator-tableholder")
    expect(holder).to_have_attribute("tabindex", "0")
    foot = page.locator("#browse-table-foot")
    expect(foot).to_contain_text("of 6")
    expect(page.locator(".browse-table-wrap")).to_have_class(re.compile("more-below"))
    before = foot.text_content()
    holder.focus()
    # A redraw right after load (column visibility) can reset the scroll, so
    # scroll again until the footer follows.
    for _ in range(20):
        holder.evaluate("e => e.scrollTo(0, e.scrollHeight)")
        page.wait_for_timeout(100)
        if foot.text_content() != before:
            break
    expect(foot).not_to_have_text(before or "")
    expect(page.locator(".browse-table-wrap")).not_to_have_class(
        re.compile("more-below")
    )


def test_table_is_short_on_narrow_screens(browser, server, request):
    page = _open(browser, request, NARROW)
    page.goto(f"{server.url}/{PAGE}")
    _ready(page)
    # min(60vh, 32rem): short enough to leave page to scroll by touch
    assert _box(page, ".browse-table-wrap")["height"] == pytest.approx(
        min(0.6 * NARROW["height"], 32 * _rem(page)), abs=1
    )


def test_get_data_waits_for_a_search_filter_or_pick(browser, server, request):
    page = _open(browser, request, WIDE)
    shards: list[str] = []
    page.on(
        "request", lambda r: shards.append(r.url) if "/data/files/" in r.url else None
    )
    page.goto(f"{server.url}/{PAGE}")
    _ready(page)
    tabs = page.locator("#get-data ~ .panel-tabset, .panel-tabset").first
    expect(tabs).to_be_hidden()
    expect(page.locator("#gd-summary")).to_contain_text("No datasets chosen yet")
    expect(page.locator("#gd-python pre")).to_have_count(0)
    expect(page.locator("#browse-bar a.btn")).to_have_attribute("aria-disabled", "true")
    assert shards == []

    page.locator('[data-facet="source_id"] li', has_text="ModelB").locator(
        "input"
    ).check()
    expect(tabs).to_be_visible()
    expect(page.locator("#gd-python pre")).to_contain_text("cat.search(")
    expect(page.locator("#browse-bar a.btn")).not_to_have_attribute(
        "aria-disabled", "true"
    )
    # clearing the filters brings the empty state back
    page.locator(".browse-facets-head button", has_text="Clear filters").click()
    expect(tabs).to_be_hidden()


def test_loading_placeholders_until_catalog_arrives(browser, server, request):
    page = _open(browser, request, WIDE)
    # Hold the summary request until the loading state is checked. (The sync
    # API runs route handlers on this thread, so the handler must not block.)
    held: list[Route] = []
    page.route("**/data/catalog_summary.json", lambda route: held.append(route))
    page.goto(f"{server.url}/{PAGE}", wait_until="domcontentloaded")
    browse = page.locator("#browse")
    expect(browse).to_have_attribute("aria-busy", "true")
    expect(page.locator("#browse-search")).to_be_disabled()
    expect(page.locator("#browse-intro")).to_have_text("Loading the catalog…")
    assert page.locator("#browse-facets .browse-skeleton-facet").count() == 3
    # the spinner shows only after 300 ms, so fast loads don't flash
    expect(page.locator(".browse-loading")).to_be_visible()

    assert len(held) == 1
    held[0].continue_()
    _ready(page)
    expect(browse).to_have_attribute("aria-busy", "false")
    expect(page.locator("#browse-search")).to_be_enabled()
    expect(page.locator(".browse-skeleton, .browse-loading")).to_have_count(0)
    expect(page.locator("#browse-count strong")).to_have_text("6 datasets")


def test_failed_catalog_shows_error(browser, server, request):
    page = _open(browser, request, WIDE)
    page.route("**/data/catalog_summary.json", lambda route: route.fulfill(status=500))
    page.goto(f"{server.url}/{PAGE}")
    expect(page.locator("#browse-intro .alert-danger")).to_contain_text(
        "could not load"
    )
    expect(page.locator("#browse")).to_have_attribute("aria-busy", "false")
    expect(page.locator("#browse-table")).to_have_text("Not loaded.")
    expect(page.locator("#browse-search")).to_be_disabled()
    expect(page.locator(".browse-skeleton")).to_have_count(0)


def test_large_https_request_points_to_faster_access(browser, request):
    data = _data()
    config = json.loads(data["site_config.json"])
    data["site_config.json"] = json.dumps({**config, "https_large_gb": 1}).encode()
    server = _Server(data)
    request.addfinalizer(server.close)
    page = _open(browser, request, WIDE)
    page.goto(f"{server.url}/{PAGE}?source_id=ModelB")  # 2 datasets, 3 GB > 1 GB
    _ready(page)
    page.locator('[aria-controls$="-3"], .nav-link', has_text="HTTPS download").click()
    warn = page.locator("#gd-https-large")
    expect(warn).to_contain_text("3 GB")
    expect(warn).to_contain_text("up to about 1 GB")
    expect(warn.locator('a[href="access.html#smb-share"]')).to_be_visible()
    expect(warn.locator("a", has_text="Globus")).to_have_attribute(
        "href", "access.html#globus"
    )  # the test site has no Globus link


def test_small_https_request_has_no_warning(browser, server, request):
    page = _open(browser, request, WIDE)
    page.goto(f"{server.url}/{PAGE}?source_id=ModelB")  # 3 GB, under 10 GB
    _ready(page)
    page.locator(".nav-link", has_text="HTTPS download").click()
    expect(page.locator("#gd-urls-download")).to_be_visible()
    expect(page.locator("#gd-https-large")).to_have_count(0)
