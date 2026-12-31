"""LX7 acceptance checks for the interactive interlinear Word Study assets."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

from framework.lexical.tools.logical_hash import compute_logical_hash

PACK_ARTIFACT = Path("bhf_web/static/data/lexicon/lexicon-pack.json.gz")
PACK_MANIFEST = Path("bhf_web/static/data/lexicon/lexicon-pack.manifest.json")
BUDGET_BYTES = 10_000_000
EXPECTED_LOGICAL_SHA256 = "67b3b000bef50a0c687089dd1227c90c4978116b39d4b60006f28809c5029c77"
EXPECTED_PACK_VERSION = "lx6-67b3b000bef50a0c"
EXPECTED_PACK_SHA256 = "29ae52cfcf3bc8a1fc1675e079c092a0ea7cebbd3e3fde97a784a532b0a868f9"


def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def test_lx7_static_assets_load_order_privacy_and_service_worker_cache():
    template = _read("bhf_web/templates/index.html")
    offline_template = _read("bhf_web/templates/offline.html")
    style = _read("bhf_web/static/style.css")
    sw = _read("bhf_web/static/sw.js")
    module = _read("bhf_web/static/lexicon-interlinear.js")
    htmx = _read("bhf_web/static/htmx-lite.js")
    controller_start = htmx.index("/* LX7 interactive interlinear Word Study controller. */")
    controller_end = htmx.index("async function requestDeterministicStudyAction", controller_start)
    controller = htmx[controller_start:controller_end]

    assert "static_asset('/lexicon-interlinear.js') }}?v=20261227lx7" in template
    assert template.index("static_asset('/lexicon-alignment.js') }}?v=") < template.index("static_asset('/lexicon-interlinear.js') }}?v=20261227lx7")
    assert template.index("static_asset('/lexicon-interlinear.js') }}?v=20261227lx7") < template.index("static_asset('/htmx-lite.js') }}?v=20261228reader1")
    assert "static_asset('/style.css') }}?v=20261228reader1" in template
    assert "static_asset('/style.css') }}?v=20261228reader1" in offline_template
    assert "static_asset('/htmx-lite.js') }}?v=20261228reader1" in template
    assert '@import url("./styles/lexicon.css?v=20261227lx7");' in style
    assert "const CACHE_VERSION = \"v90\";" in sw
    assert '"/static/lexicon-interlinear.js?v=20261227lx7"' in sw
    assert '"/static/lexicon-interlinear.js"' in sw
    assert '"/static/htmx-lite.js?v=20261228reader1"' in sw
    assert '"/static/styles/lexicon.css?v=20261227lx7"' in sw
    assert "lexicon-pack.json.gz" not in sw
    assert "lexicon-pack.manifest.json" not in sw
    assert 'requestUrl.pathname.startsWith("/static/data/lexicon/")' in sw

    # The new module is a pure renderer and the controller keeps the token
    # endpoint reference-only and the translation text local.
    assert interlinear_purity(module)
    assert "BHFLexiconInterlinear" in htmx
    assert "shouldUseInterlinearWordStudy" in htmx
    assert "/api/lexicon/verse-tokens?book=${encodeURIComponent(book)}&chapter=${encodeURIComponent(chapter)}&verse=${encodeURIComponent(verse)}" in controller
    assert "deterministicStudyPayload(action)" in controller
    assert "selectedText: \"\"" in controller
    assert "PLAISIO does not infer a token from English word position" in controller
    assert "Your selected translation text stays on this device and is not sent to the server." in controller
    assert "data-preserve-on-workspace-show" in htmx
    assert "Back to Word Study" in controller
    for forbidden in ("/api/generate", "openai", "anthropic", "generated definition"):
        assert forbidden.lower() not in module.lower()


def interlinear_purity(module: str) -> bool:
    checks = [
        "fetch(" not in module,
        "XMLHttpRequest" not in module,
        "localStorage" not in module,
        "sessionStorage" not in module,
        "indexedDB" not in module,
        "document." not in module,
        "window." not in module,
    ]
    api = module[module.index("return {"):]
    for name in (
        "buildVerseModel",
        "buildPassageModel",
        "candidateTokensForSpan",
        "renderInterlinear",
        "renderCandidateChooser",
        "renderSelectedDetailBasic",
        "languageAttributes",
        "orientationForLanguage",
        "tokenIdentity",
    ):
        checks.append(name in api)
    return all(checks)


def test_lx7_offline_pack_dataset_hash_budget_and_no_duplicate_dataset():
    manifest = json.loads(PACK_MANIFEST.read_text(encoding="utf-8"))
    raw = PACK_ARTIFACT.read_bytes()
    assert len(raw) == 8_832_836
    assert len(raw) <= BUDGET_BYTES
    assert manifest["bytes"] == len(raw)
    assert manifest["budget_bytes"] == BUDGET_BYTES
    assert hashlib.sha256(raw).hexdigest() == EXPECTED_PACK_SHA256
    assert manifest["sha256"] == EXPECTED_PACK_SHA256
    assert manifest["pack_version"] == EXPECTED_PACK_VERSION
    assert manifest["dataset_logical_sha256"] == EXPECTED_LOGICAL_SHA256
    assert manifest["contains_private_text"] is False
    assert manifest["auto_download"] is False
    payload = json.loads(gzip.decompress(raw))
    assert payload["dataset_logical_sha256"] == EXPECTED_LOGICAL_SHA256
    assert payload["pack_version"] == EXPECTED_PACK_VERSION
    assert payload["counts"]["tokens"] == 444_339
    assert payload["counts"]["entries"] == 14_197
    assert payload["counts"]["expanded_entries"] == 14_947
    assert b"SQLite format 3" not in gzip.decompress(raw)

    # No separate offline lexical dataset or duplicate pack was introduced.
    packs = sorted(Path("bhf_web/static").rglob("lexicon-pack.json.gz"))
    assert packs == [PACK_ARTIFACT]
    assert not list(Path("bhf_web/static").rglob("*lexicon*offline*json.gz"))
    databases = sorted(Path("framework/lexical").rglob("*.sqlite"))
    assert len(databases) <= 1

    database_path = Path("framework/lexical/database/lexicon.sqlite")
    if database_path.is_file():
        assert compute_logical_hash(database_path)["logical_sha256"] == EXPECTED_LOGICAL_SHA256
    db_manifest = json.loads(
        Path("framework/lexical/database/lexicon.manifest.json").read_text(encoding="utf-8")
    )
    assert db_manifest["logical_sha256"] == EXPECTED_LOGICAL_SHA256


def test_lx7_scholarly_sources_and_ckl_records_remain_unchanged():
    # LX7 is a presentation/interaction phase: no new lexical dataset, source
    # license rewrite, or CKL scholarly curation is included.
    manifest = json.loads(PACK_MANIFEST.read_text(encoding="utf-8"))
    assert manifest["dataset_schema_version"] == 5
    payload = json.loads(gzip.decompress(PACK_ARTIFACT.read_bytes()))
    assert payload["dataset_schema_version"] == 5
    assert len(payload["sources"]) == 14
    assert len(payload["source_decisions"]) == 12
    assert payload["tables"]["senses"]["id"] and len(payload["tables"]["senses"]["id"]) == 27_170
    assert len(payload["tables"]["citations"]["sense"]) == 54_442
    assert len(payload["tables"]["relations"]["id"]) == 23_934
    source_names = [source.get("source") or "" for source in payload["sources"]]
    assert any("STEPBible" in name for name in source_names)
    assert all(
        (source.get("license") or "").strip()
        and (source.get("attribution") or "").strip()
        and len(source.get("revision") or "") == 40
        for source in payload["sources"]
    )


def test_lx7_report_links_screenshots_and_audit_status():
    import re

    report = _read("docs/lexicon-v1-lx7-report.md")
    assert "AC-O2 status: BLOCKED (manual checks outstanding)" in report
    assert "Owner acceptance checklist" in report
    assert "infer a token from English word position" in report
    assert "67b3b000bef50a0c687089dd1227c90c4978116b39d4b60006f28809c5029c77" in report
    links = re.findall(r"\]\(([^)]+)\)", report)
    assert links
    for target in links:
        if target.startswith("http"):
            continue
        assert (Path("docs") / target).resolve().is_file(), target
    screenshots = sorted(Path("docs/screenshots").glob("lexicon-lx7-*.png"))
    assert len(screenshots) >= 20
    referenced = {target for target in links if target.startswith("screenshots/")}
    assert referenced <= {f"screenshots/{path.name}" for path in screenshots}
    assert {
        "screenshots/lexicon-lx7-desktop-greek-interlinear-light.png",
        "screenshots/lexicon-lx7-desktop-hebrew-interlinear-dark.png",
        "screenshots/lexicon-lx7-mobile-greek-interlinear-light.png",
        "screenshots/lexicon-lx7-mobile-aramaic-interlinear-dark.png",
        "screenshots/lexicon-lx7-desktop-greek-ambiguous-chooser-light.png",
        "screenshots/lexicon-lx7-desktop-greek-expanded-definitions-dark.png",
        "screenshots/lexicon-lx7-offline-word-study-light.png",
    } <= referenced

    audit = _read("docs/lexicon-v1-readiness-audit.md")
    assert "LX2–LX7 are implemented" in audit
    assert "**AC-O2 remains BLOCKED**" in audit
    assert "lexicon-v1-lx7-report.md" in audit
    docs_index = _read("docs/README.md")
    assert "lexicon-v1-lx7-report.md" in docs_index
    word_study = _read("docs/word-study.md")
    assert "## Interactive Interlinear (LX7)" in word_study
