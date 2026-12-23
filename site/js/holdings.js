// @ts-check
// Products page (site/holdings.qmd): one card per product, to help people
// choose one. Browse (browse.js) stays the place to search datasets; each
// card links there.
//
// Data (site/data/):
//   products.json     summarize_catalog.py --products: manifest fields
//                     (title, kind, realm, domain, ..., citation) and, for
//                     catalogued products, stats (datasets, files, GB,
//                     frequencies, years, variables)
//   holdings.json     store inventory (catalog/live/whoi_holdings.json, copied
//                     by the site build; summarize_other.py --site-json):
//                     files and TB per non-CMIP6 product (optional)
//   variables.json    store vocabulary: long and standard names, for search
//                     (optional)
//   site_config.json  vast_prefix
//
// Products sharing a `family` (GLORYS12V1 daily, monthly, statics) are one
// card; the first in manifest order leads.
//
// URL state: ?search=&kind=&realm=&coverage=&frequency=&catalogued=&provider=
// &sort=&compare=a,b. #<product> opens that product's card;
// #other-holdings (old links) shows the products not in the catalog.

import {loadJson, fmt, plural, el, put, size, searchWords} from "./common.js";

const KIND = {
  "model-output": "Climate model output",
  reanalysis: "Reanalysis",
  "state-estimate": "Ocean state estimate",
  "observational-analysis": "Observation-based analysis"
};
const REALM = {atmosphere: "Atmosphere", ocean: "Ocean", "sea-ice": "Sea ice", land: "Land"};
const FREQ = {
  subhr: "sub-hourly", "1hr": "hourly", "3hr": "3-hourly", "6hr": "6-hourly", day: "daily",
  "5day": "5-day", mon: "monthly", yr: "yearly", dec: "decadal", fx: "fixed"
};
const FREQ_ORDER = Object.keys(FREQ);
const freqLabel = (f) => FREQ[f] ?? f;
const byFreq = (a, b) => (FREQ_ORDER.indexOf(a) + 1 || 99) - (FREQ_ORDER.indexOf(b) + 1 || 99) || a.localeCompare(b);

/** Facets: key (URL), label, values(card), label for a value. */
const FACETS = [
  {key: "kind", label: "Type", values: (c) => (c.kind ? [c.kind] : []), name: (v) => KIND[v] ?? v},
  {key: "realm", label: "Realm", values: (c) => c.realm, name: (v) => REALM[v] ?? v},
  {key: "coverage", label: "Coverage", values: (c) => (c.coverage ? [c.coverage] : []),
   name: (v) => (v === "global" ? "Global" : "Regional")},
  {key: "frequency", label: "Time step", values: (c) => c.frequencies, name: freqLabel,
   order: byFreq},
  {key: "catalogued", label: "In the catalog", values: (c) => [c.catalogued ? "yes" : "no"],
   name: (v) => (v === "yes" ? "Yes: browse and download" : "No: path only"), order: (a, b) => b.localeCompare(a)},
  {key: "provider", label: "Provider", values: (c) => (c.provider ? [c.provider] : []), name: (v) => v}
];
const MAX_COMPARE = 4;

/** A small Copy button for a text (citations read better as prose than as code). */
function copyButton(text) {
  const btn = el("button", {type: "button", class: "btn btn-sm btn-outline-secondary py-0 ms-2"}, "Copy");
  btn.addEventListener("click", () => navigator.clipboard.writeText(text).then(() => {
    btn.textContent = "Copied";
    setTimeout(() => (btn.textContent = "Copy"), 1500);
  }));
  return btn;
}

const $ = (id) => /** @type {HTMLElement} */ (document.getElementById(id));
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const uniq = (xs) => [...new Set(xs)];

/** Group products into cards (one per family). */
function buildCards(products, inventory, vocab) {
  const longNames = new Map(); // product key -> vocabulary words
  for (const v of vocab) {
    const k = v.product ?? v.collection;
    if (!longNames.has(k)) longNames.set(k, []);
    longNames.get(k).push(v.long_name, v.standard_name, v.nc_name);
  }
  const groups = new Map();
  for (const [key, p] of Object.entries(products)) {
    const g = p.family ?? key;
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push({key, ...p, inv: inventory[key] ?? null});
  }
  return [...groups.values()].map((members, order) => {
    const lead = members[0];
    const stats = members.map((m) => m.stats).filter(Boolean);
    const inv = members.map((m) => m.inv).filter(Boolean);
    const catalogued = stats.length > 0;
    const starts = stats.map((s) => s.year_start).filter((y) => y != null);
    const ends = stats.map((s) => s.year_end).filter((y) => y != null);
    const variables = uniq(stats.flatMap((s) => s.variables ?? []));
    const card = {
      key: lead.key,
      order,
      members,
      title: lead.title ?? lead.description ?? lead.key,
      kind: lead.kind ?? null,
      realm: uniq(members.flatMap((m) => m.realm ?? [])),
      domain: lead.domain ?? null,
      coverage: lead.domain ? (/^(near-)?global/i.test(lead.domain) ? "global" : "regional") : null,
      resolution: lead.resolution ?? null,
      provider: lead.provider ?? null,
      url: lead.url ?? null,
      summary: lead.summary ?? null, // provider's words, verbatim
      summary_source: lead.summary_source ?? null,
      description: lead.description ?? null,
      catalogued,
      frequencies: uniq(stats.flatMap((s) => s.frequencies ?? [])).sort(byFreq),
      yearStart: starts.length ? Math.min(...starts) : null,
      yearEnd: ends.length ? Math.max(...ends) : null,
      years: lead.years ?? null, // manifest text, for products without catalog years
      n_datasets: catalogued ? sum(stats.map((s) => s.n_datasets)) : null,
      n_files: catalogued ? sum(stats.map((s) => s.n_files)) : inv.length ? sum(inv.map((i) => i.n_files ?? (i.n_nc ?? 0) + (i.n_other ?? 0))) : null,
      size_gb: catalogued ? sum(stats.map((s) => s.size_gb)) : inv.length ? sum(inv.map((i) => (i.size_tb ?? 0) * 1000)) : null,
      variables,
      n_variables: catalogued ? Math.max(variables.length, ...stats.map((s) => s.n_variables ?? 0)) : null,
      cmip6: lead.key === "cmip6" ? lead.stats ?? null : null
    };
    card.search = [
      ...members.flatMap((m) => [m.key, m.title, m.description, m.years]),
      card.provider, card.domain, card.resolution, card.summary,
      card.kind && KIND[card.kind], ...card.realm.map((r) => REALM[r]),
      ...card.frequencies.map(freqLabel), ...card.variables,
      ...members.flatMap((m) => longNames.get(m.key) ?? []),
      ...(card.cmip6?.experiments ?? [])
    ].filter(Boolean).join(" ").replace(/[-_.,]/g, " ").toLowerCase();
    return card;
  });
}

/**
 * The provider's description with a link to its canonical source; or,
 * without one, the manifest description.
 */
function summaryEl(c, compact = false) {
  if (!c.summary) return el(compact ? "span" : "p", {class: "product-use"}, c.description ?? "—");
  const host = new URL(c.summary_source).hostname.replace(/^www\./, "");
  return el(compact ? "span" : "p", {class: "product-use"},
    c.summary, " ",
    el("span", {class: "product-source"}, "(source: ", el("a", {href: c.summary_source, rel: "noopener"}, host), ")"));
}

const domainText = (c) => (c.domain?.toLowerCase() === "global" ? "Global" : c.domain);

const yearsText = (c) => (c.yearStart != null
  ? (c.yearEnd != null && c.yearEnd !== c.yearStart ? `${c.yearStart}–${c.yearEnd}` : `${c.yearStart}`)
  : c.years);

const sizeText = (c) => [
  c.n_datasets != null ? plural(c.n_datasets, "dataset") : null,
  c.n_files != null ? plural(c.n_files, "file") : null,
  c.size_gb != null ? size(c.size_gb) : null
].filter(Boolean).join(" · ");

/** Browse URL for a card's catalogued members. */
function browseUrl(c) {
  const p = new URLSearchParams();
  for (const m of c.members) {
    if (!m.stats) continue;
    if (m.key === "cmip6") p.append("collection", "cmip6");
    else p.append("product", m.key);
  }
  return `browse.html?${p}`;
}

async function main() {
  const [products, holdings, vocab, config] = await Promise.all([
    loadJson("products.json"),
    loadJson("holdings.json", {products: {}}),
    loadJson("variables.json", []),
    loadJson("site_config.json", {})
  ]);
  const cards = buildCards(products, holdings.products ?? {}, vocab);
  const byKey = new Map();
  for (const c of cards) for (const m of c.members) byKey.set(m.key, c);

  const known = new Map(FACETS.map((f) => [f.key, new Set(cards.flatMap(f.values))]));
  const state = {
    search: "",
    picks: new Map(FACETS.map((f) => [f.key, new Set()])),
    sort: "",
    compare: new Set(),
    open: new Set() // card keys with details open
  };

  // ---- URL in ----
  const params = new URLSearchParams(location.search);
  for (const [k, v] of params) {
    if (k === "search") state.search = v;
    else if (k === "sort") state.sort = v;
    else if (k === "compare") for (const c of v.split(",")) { if (byKey.has(c)) state.compare.add(byKey.get(c).key); }
    else if (known.get(k)?.has(v)) state.picks.get(k)?.add(v);
  }
  if (location.hash === "#other-holdings") state.picks.get("catalogued").add("no");

  const search = /** @type {HTMLInputElement} */ ($("products-search"));
  search.value = state.search;
  search.disabled = false;
  let timer = 0;
  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = window.setTimeout(() => { state.search = search.value; render(); }, 150);
  });
  const sortSel = /** @type {HTMLSelectElement} */ ($("products-sort"));
  sortSel.value = state.sort;
  sortSel.addEventListener("change", () => { state.sort = sortSel.value; render(); });

  // ---- filtering ----
  const matchesSearch = (c) => searchWords(state.search).every((w) => c.search.includes(w));
  const matchesFacet = (c, f) => {
    const picked = state.picks.get(f.key);
    return picked.size === 0 || f.values(c).some((v) => picked.has(v));
  };
  /** Counts per facet value, with every other facet (and the search) applied. */
  function facetCounts(f) {
    const n = new Map();
    for (const c of cards) {
      if (!matchesSearch(c) || !FACETS.every((g) => g === f || matchesFacet(c, g))) continue;
      for (const v of f.values(c)) n.set(v, (n.get(v) ?? 0) + 1);
    }
    return n;
  }
  function results() {
    const shown = cards.filter((c) => matchesSearch(c) && FACETS.every((f) => matchesFacet(c, f)));
    const cmp = {
      name: (a, b) => a.title.localeCompare(b.title),
      size: (a, b) => (b.size_gb ?? -1) - (a.size_gb ?? -1),
      start: (a, b) => (a.yearStart ?? 9999) - (b.yearStart ?? 9999)
    }[state.sort];
    return cmp ? shown.sort((a, b) => cmp(a, b) || a.order - b.order) : shown;
  }

  function setPick(key, v, on) {
    const s = state.picks.get(key);
    if (on) s.add(v); else s.delete(v);
    render();
  }
  function clearAll() {
    for (const s of state.picks.values()) s.clear();
    state.search = ""; search.value = "";
    render();
  }

  // ---- render ----
  function renderFacets() {
    const any = [...state.picks.values()].some((s) => s.size);
    const head = el("div", {class: "browse-facets-head"}, el("h2", {class: "browse-facets-title"}, "Filters"),
      any ? el("button", {type: "button", class: "btn btn-link btn-sm p-0", onclick: () => {
        for (const s of state.picks.values()) s.clear();
        render();
      }}, "Clear filters") : null);
    const sections = FACETS.map((f) => {
      const counts = facetCounts(f);
      const picked = state.picks.get(f.key);
      const vals = [...known.get(f.key)].sort(f.order ?? ((a, b) => f.name(a).localeCompare(f.name(b))));
      if (!vals.length) return null;
      return el("details", {class: "facet", open: true, "data-facet": f.key},
        el("summary", {}, el("span", {class: "facet-title"}, f.label),
          el("span", {class: "facet-picked"}, picked.size ? ` (${picked.size})` : "")),
        el("ul", {class: "facet-list"}, vals.map((v) => {
          const n = counts.get(v) ?? 0;
          const id = `pf-${f.key}-${v.replace(/[^\w-]/g, "_")}`;
          return el("li", {class: n === 0 && !picked.has(v) ? "facet-zero" : null},
            el("input", {type: "checkbox", class: "form-check-input", id, checked: picked.has(v),
              onchange: (e) => setPick(f.key, v, e.target.checked)}),
            el("label", {for: id}, el("span", {class: "facet-value"}, f.name(v))),
            el("span", {class: "facet-count"}, fmt(n)));
        })));
    });
    put($("products-facets"), head, sections);
    const n = sum([...state.picks.values()].map((s) => s.size));
    $("products-filters-toggle").textContent = n ? `Filters (${n})` : "Filters";
  }

  function renderChips() {
    const chips = [];
    for (const f of FACETS) {
      for (const v of state.picks.get(f.key)) {
        chips.push(el("span", {class: "browse-chip"}, `${f.label}: `, el("strong", {}, f.name(v)),
          el("button", {type: "button", class: "browse-chip-x", "aria-label": `Remove ${f.label} ${f.name(v)}`,
            onclick: () => setPick(f.key, v, false)}, "×")));
      }
    }
    put($("products-chips"), chips,
      chips.length || state.search ? el("button", {type: "button", class: "btn btn-sm btn-link", onclick: clearAll}, "Clear all") : null);
  }

  function dl(rows) {
    return el("dl", {class: "product-dl"}, rows.filter(([, v]) => v != null && v !== "" && !(Array.isArray(v) && !v.length))
      .flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]));
  }

  function variablesText(c) {
    if (!c.n_variables) return null;
    const shown = c.variables.slice(0, 20);
    return [
      shown.map((v, i) => [i ? ", " : "", el("code", {}, v)]),
      c.n_variables > shown.length ? ` and ${fmt(c.n_variables - shown.length)} more` : "",
      " (",
      el("a", {href: browseUrl(c)}, "all in Browse"),
      ")"
    ];
  }

  function details(c) {
    const lead = c.members[0];
    const variants = c.members.length > 1
      ? el("table", {class: "table table-sm small w-auto product-variants"},
        el("thead", {}, el("tr", {}, ["Variant", "Time step", "Datasets", "Size", ""].map((h) => el("th", {}, h)))),
        el("tbody", {}, c.members.map((m, i) => el("tr", {id: i ? m.key : null},
          el("td", {}, i ? m.title ?? m.key : "Main product", el("div", {class: "text-body-secondary"}, el("code", {}, m.key))),
          el("td", {}, (m.stats?.frequencies ?? []).map(freqLabel).join(", ") || "—"),
          el("td", {class: "text-end"}, m.stats ? fmt(m.stats.n_datasets) : "—"),
          el("td", {class: "text-end"}, m.stats ? size(m.stats.size_gb) : "—"),
          el("td", {}, m.stats ? el("a", {href: `browse.html?product=${encodeURIComponent(m.key)}`}, "Browse") : "")))))
      : null;
    const paths = c.members.filter((m) => m.path).map((m) => el("div", {}, el("code", {class: "product-path"}, `${config.vast_prefix ?? ""}/${m.path}`)));
    const cm = c.cmip6;
    return el("div", {class: "product-details-body"},
      c.summary && c.description ? el("p", {}, c.description) : null,
      dl([
        ["Years", yearsText(c)],
        ["Time steps", c.frequencies.map(freqLabel).join(", ")],
        ["Resolution", c.resolution],
        ["Coverage", domainText(c)],
        ["Realm", c.realm.map((r) => REALM[r] ?? r).join(", ")],
        ["Models", cm ? [`${fmt(cm.n_models)} models, ${fmt(cm.n_experiments)} experiments. Most held: `,
          cm.experiments.map((e, i) => [i ? ", " : "", el("code", {}, e)]), ". ",
          el("a", {href: "store.html#cmip6-by-model"}, "Size per model")] : null],
        ["Variables", variablesText(c)],
        ["Path", paths],
        ["Caveats", lead.caveats],
        ["License", lead.license],
        ["Acknowledgment", lead.acknowledgment]
      ]),
      variants,
      lead.citation ? el("div", {class: "product-citation"},
        el("h3", {class: "h6"}, "Citation ", copyButton(lead.citation)), el("p", {}, lead.citation)) : null);
  }

  function card(c) {
    const inCompare = state.compare.has(c.key);
    const cmpId = `cmp-${c.key}`;
    const det = el("details", {class: "product-details", open: state.open.has(c.key)},
      el("summary", {}, "Details, citation and paths"), details(c));
    det.addEventListener("toggle", () => {
      if (det.open) state.open.add(c.key); else state.open.delete(c.key);
    });
    const meta = [
      yearsText(c),
      c.frequencies.length ? c.frequencies.map(freqLabel).join(", ") : null,
      c.resolution,
      domainText(c)
    ].filter(Boolean);
    const cm = c.cmip6;
    return el("article", {class: "product-card", id: c.key, "aria-labelledby": `${c.key}-title`},
      el("div", {class: "product-card-head"},
        el("h2", {class: "product-title", id: `${c.key}-title`}, el("a", {href: `#${c.key}`}, c.title)),
        el("span", {class: "product-badges"},
          c.kind ? el("span", {class: "badge product-badge"}, KIND[c.kind] ?? c.kind) : null,
          el("span", {class: `badge ${c.catalogued ? "product-badge-cat" : "product-badge-path"}`},
            c.catalogued ? "In the catalog" : "Path only")),
        el("span", {class: "product-compare form-check"},
          el("input", {type: "checkbox", class: "form-check-input", id: cmpId, checked: inCompare,
            disabled: !inCompare && state.compare.size >= MAX_COMPARE,
            onchange: (e) => { if (e.target.checked) state.compare.add(c.key); else state.compare.delete(c.key); render(); }}),
          el("label", {class: "form-check-label small", for: cmpId}, "Compare"))),
      summaryEl(c),
      meta.length ? el("p", {class: "product-meta"}, meta.join(" · ")) : null,
      el("p", {class: "product-size"},
        sizeText(c) || "Size not recorded yet",
        cm ? ` · ${plural(cm.n_models, "model")} · ${plural(cm.n_experiments, "experiment")}` : "",
        c.provider ? el("span", {class: "product-provider"}, ` · ${c.provider}`) : null),
      el("div", {class: "product-actions"},
        c.catalogued
          ? el("a", {class: "btn btn-sm btn-whoi", href: browseUrl(c)}, `Browse ${plural(c.n_datasets, "dataset")} →`)
          : el("span", {class: "small text-body-secondary"}, "Not in the catalog: open the files at the path below."),
        c.url ? el("a", {class: "btn btn-sm btn-outline-secondary", href: c.url, rel: "noopener"}, "Provider site ↗") : null),
      det);
  }

  function renderCompare() {
    const box = $("products-compare");
    const sel = cards.filter((c) => state.compare.has(c.key));
    box.hidden = sel.length === 0;
    if (!sel.length) { put(box); return; }
    const rows = [
      ["Type", (c) => KIND[c.kind] ?? "—"],
      ["Summary", (c) => summaryEl(c, true)],
      ["Realm", (c) => c.realm.map((r) => REALM[r] ?? r).join(", ") || "—"],
      ["Coverage", (c) => domainText(c) ?? "—"],
      ["Resolution", (c) => c.resolution ?? "—"],
      ["Years", (c) => yearsText(c) ?? "—"],
      ["Time steps", (c) => c.frequencies.map(freqLabel).join(", ") || "—"],
      ["Variables", (c) => (c.n_variables ? fmt(c.n_variables) : "—")],
      ["Size", (c) => sizeText(c) || "—"],
      ["In the catalog", (c) => (c.catalogued ? "yes" : "no (path only)")],
      ["Provider", (c) => c.provider ?? "—"]
    ];
    put(box,
      el("div", {class: "products-compare-head"},
        el("h2", {class: "h6 m-0"}, sel.length > 1 ? `Comparing ${sel.length} products` : "Tick another product to compare"),
        el("button", {type: "button", class: "btn btn-sm btn-link", onclick: () => { state.compare.clear(); render(); }}, "Clear comparison")),
      sel.length > 1
        ? el("div", {class: "table-responsive"}, el("table", {class: "table table-sm small products-compare-table"},
          el("thead", {}, el("tr", {}, el("th", {}, ""), sel.map((c) => el("th", {scope: "col"}, el("a", {href: `#${c.key}`}, c.title))))),
          el("tbody", {}, rows.map(([label, f]) => el("tr", {}, el("th", {scope: "row"}, label), sel.map((c) => el("td", {}, f(c))))))))
        : null);
  }

  function render() {
    const focusId = document.activeElement?.id;
    const shown = results();
    const total = cards.length;
    put($("products-count"), el("strong", {}, shown.length === total ? plural(total, "product") : `${fmt(shown.length)} of ${plural(total, "product")}`));
    renderFacets();
    renderChips();
    renderCompare();
    put($("products-list"), shown.length
      ? shown.map(card)
      : el("div", {class: "gd-empty"}, el("p", {class: "mb-1"}, "No products match."),
        el("button", {type: "button", class: "btn btn-sm btn-outline-secondary", onclick: clearAll}, "Clear search and filters")));
    saveUrl();
    if (focusId && document.activeElement?.id !== focusId) document.getElementById(focusId)?.focus();
  }

  function saveUrl() {
    const p = new URLSearchParams();
    if (state.search) p.set("search", state.search);
    for (const f of FACETS) for (const v of state.picks.get(f.key)) p.append(f.key, v);
    if (state.sort) p.set("sort", state.sort);
    if (state.compare.size) p.set("compare", [...state.compare].join(","));
    const s = p.toString();
    const hash = location.hash === "#other-holdings" ? "" : location.hash;
    history.replaceState(history.state, "", `${location.pathname}${s ? `?${s}` : ""}${hash}`);
  }

  /** #<product>: open its card (a family member opens the family card) and scroll to it. */
  function openHash() {
    const key = decodeURIComponent(location.hash.slice(1));
    const c = byKey.get(key);
    if (!c) return;
    state.open.add(c.key);
    if (!results().includes(c)) { // filtered out: show it anyway
      for (const s of state.picks.values()) s.clear();
      state.search = ""; search.value = "";
    }
    render();
    document.getElementById(c.key)?.scrollIntoView({block: "start"});
  }
  window.addEventListener("hashchange", openHash);

  render();
  if (location.hash && location.hash !== "#other-holdings") openHash();
  $("products").setAttribute("aria-busy", "false");
  $("products").dataset.ready = "true";
}

main().catch((err) => {
  console.error(err);
  put($("products-list"), el("div", {class: "alert alert-danger"}, "Could not load the product list: ", String(err.message ?? err)));
  $("products").setAttribute("aria-busy", "false");
});
