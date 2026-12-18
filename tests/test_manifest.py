from datetime import date, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from whoi_cmip.manifest import (
    CatalogsManifest,
    CoreManifest,
    FetchManifest,
    GlobusConfig,
    Move,
    MoveManifest,
    ProductManifest,
    RepairAction,
    RepairManifest,
    dump,
    load,
)

REPO = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 11, 6, 12, 0)


def test_repo_manifests_valid():
    load(REPO / "manifests/core.yaml", CoreManifest)
    load(REPO / "manifests/catalogs.yaml", CatalogsManifest)
    load(REPO / "manifests/globus.yaml", GlobusConfig)


# Every committed manifest still matches its schema, so a schema change that
# breaks a product spec or a past run's record fails here, not on HPC.
SCHEMAS = {
    "products": ProductManifest,
    "fetch": FetchManifest,
    "moves": MoveManifest,
    "repairs": RepairManifest,
}
MANIFESTS = [
    (p, model)
    for d, model in SCHEMAS.items()
    for p in sorted((REPO / "manifests" / d).glob("*.yaml"))
]


@pytest.mark.parametrize(
    ("path", "model"),
    MANIFESTS,
    ids=[p.relative_to(REPO).as_posix() for p, _ in MANIFESTS],
)
def test_repo_manifest_matches_schema(path, model):
    load(path, model)


def test_core_expand():
    core = CoreManifest.model_validate(
        {
            "requirements": [
                {
                    "name": "a",
                    "facets": {"source_id": ["X", "Y"], "variable_id": ["tas", "pr"]},
                }
            ]
        }
    )
    assert len(core.requirements[0].expand()) == 4


@pytest.mark.parametrize(
    "req",
    [
        {"name": "a", "facets": {"model": "X"}},  # unknown facet
        {"name": "a", "facets": {}},
        {"name": "a", "facets": {"source_id": []}},
        {"name": "a", "facets": {"source_id": "X"}, "typo": 1},
    ],
)
def test_core_invalid(req):
    with pytest.raises(ValidationError):
        CoreManifest.model_validate({"requirements": [req]})


def test_core_duplicate_names():
    r = {"name": "a", "facets": {"source_id": "X"}}
    with pytest.raises(ValidationError, match="duplicate"):
        CoreManifest.model_validate({"requirements": [r, r]})


def test_repair_action_rules():
    RepairAction(action="report_only", reason="retracted")
    with pytest.raises(ValidationError, match="redownload needs"):
        RepairAction(action="redownload", reason="x", url="https://e/x.nc")
    with pytest.raises(ValidationError, match="content_check"):
        RepairAction(
            action="redownload", reason="x", url="https://e/x.nc", drs_rel_path="x.nc"
        )
    # no checksum: size alone, or a content check, is enough
    RepairAction(
        action="redownload", reason="x", url="u", drs_rel_path="x.nc", size_bytes=3
    )
    RepairAction(
        action="redownload",
        reason="x",
        url="u",
        drs_rel_path="x.nc",
        content_check=True,
    )
    with pytest.raises(ValidationError, match="local_path"):
        RepairAction(action="quarantine", reason="x")
    with pytest.raises(ValidationError, match="relative"):
        RepairAction(
            action="redownload",
            reason="x",
            url="u",
            checksum="c",
            drs_rel_path="/abs/x.nc",
        )


def _moves(*pairs):
    return [{"src": s, "dst": d, "kind": "reorg"} for s, d in pairs]


def test_move_manifest_rules():
    m = MoveManifest(
        created=NOW, created_by="t", description="d", moves=_moves(("/a/1", "/b/1"))
    )
    assert not m.approved
    m.approved_by, m.approved_on = "Brett", date(2026, 11, 6)
    assert m.approved
    with pytest.raises(ValidationError, match="same dst"):
        MoveManifest(
            created=NOW,
            created_by="t",
            description="d",
            moves=_moves(("/a/1", "/b/1"), ("/a/2", "/b/1")),
        )
    with pytest.raises(ValidationError, match="chained"):
        MoveManifest(
            created=NOW,
            created_by="t",
            description="d",
            moves=_moves(("/a/1", "/b/1"), ("/b/1", "/c/1")),
        )
    with pytest.raises(ValidationError, match="absolute"):
        Move(src="a/1", dst="/b/1", kind="reorg")
    with pytest.raises(ValidationError, match="absolute"):
        Move(src="/a/../1", dst="/b/1", kind="reorg")
    with pytest.raises(ValidationError, match="src == dst"):
        Move(src="/a/1", dst="/a/1", kind="reorg")


def test_roundtrip(tmp_path):
    r = RepairManifest(
        created=NOW,
        created_by="test",
        actions=[
            RepairAction(
                action="redownload",
                reason="size_mismatch",
                url="https://example.org/x.nc",
                checksum="ab",
                checksum_type="SHA256",
                drs_rel_path="CMIP/a/x.nc",
                evidence={"local_size": 1, "esgf_size": 2},
            )
        ],
    )
    p = dump(r, tmp_path / "r.yaml", header="generated\nreview me")
    assert p.read_text().startswith("# generated\n# review me\n")
    assert load(p, RepairManifest) == r


def test_catalogs_invalid():
    with pytest.raises(ValidationError):
        CatalogsManifest.model_validate(
            {
                "products": [
                    {"name": "x", "root": "rel", "builder": "cmip6", "output": "o"}
                ]
            }
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("kind", "model"),  # not one of the kinds
        ("realm", ["seaice"]),  # sea-ice
        ("url", "http://example.org"),  # https only
        ("family", "Has Space"),
        ("use_fr", "typo"),  # unknown key
        ("summary", "quoted text"),  # without summary_source
        ("summary_source", "http://example.org"),
    ],
)
def test_products_page_fields_checked(field, value):
    base = {"name": "x", "root": "/a/x", "builder": "cmip6", "output": "o"}
    CatalogsManifest.model_validate(
        {"products": [{**base, "kind": "reanalysis", "realm": ["sea-ice"]}]}
    )
    with pytest.raises(ValidationError):
        CatalogsManifest.model_validate({"products": [{**base, field: value}]})
    listed = {"name": "y", "path": "y", "description": "d"}
    with pytest.raises(ValidationError):
        CatalogsManifest.model_validate(
            {"products": [base], "listed": [{**listed, field: value}]}
        )


def test_enabled_outputs(tmp_path, capsys):
    import enabled_catalogs

    prod = {"root": "/x", "builder": "cmip6", "enabled": True}
    m = CatalogsManifest.model_validate(
        {
            "products": [
                {**prod, "name": "a", "root": "/a", "output": "whoi_a"},
                {
                    **prod,
                    "name": "b",
                    "root": "/b",
                    "output": "whoi_b",
                    "enabled": False,
                },
                {**prod, "name": "c", "root": "/c", "output": "whoi_c"},
            ]
        }
    )
    assert m.enabled_outputs == ["whoi_a", "whoi_c"]
    path = dump(m, tmp_path / "catalogs.yaml")
    assert enabled_catalogs.main([str(path)]) == 0
    assert capsys.readouterr().out.split() == ["whoi_a", "whoi_c"]
    # the repo manifest: every enabled catalog the site build reads
    repo = load(REPO / "manifests/catalogs.yaml", CatalogsManifest)
    assert "whoi_cmip6" in repo.enabled_outputs
