import io
import json
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from backend.app.corpus import Corpus, sha256_file
from backend.app.datasets import write_json
from pipeline.collect_wiki import WIKI_API, collect
from pipeline.ingest_mediawiki import ingest, refresh_from_browser


def base_corpus(path):
    path.mkdir()
    doc = {"id": "github-fish", "title": "Catfish", "text": "Structured fish data.", "source_type": "github",
           "source_url": "https://example.invalid/data.json", "categories": ["fishing"], "license": "test fixture",
           "revision_or_commit": "fixture-1", "retrieved_at": "2026-11-14T00:00:00Z", "game_version": None}
    corpus = path / "corpus.jsonl"
    corpus.write_text(json.dumps(doc) + "\n", encoding="utf-8")
    write_json(path / "corpus-manifest.json", {"corpus_sha256": sha256_file(corpus), "sources": [{"source_type": "github", "name": "test source"}]})


def successful_collection(monkeypatch, output):
    payload = {"parse": {"pageid": 123, "title": "Catfish", "revid": 456,
                         "text": '<div class="mw-parser-output"><p>Catfish live in rivers.</p></div>',
                         "categories": [{"category": "Fish"}]}}
    def parse(request, timeout):
        params = parse_qs(urlsplit(request.full_url).query)
        assert params["action"] == ["parse"]
        assert params["redirects"] == ["1"]
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr("urllib.request.urlopen", parse)
    collect("https://example.invalid/mediawiki/api.php", output, titles=["Catfish", "Fish alias"], delay=0)


def test_api_collector_deduplicates_redirects_and_records_actual_source(monkeypatch, tmp_path):
    output = tmp_path / "live.jsonl"
    successful_collection(monkeypatch, output)
    rows = [json.loads(line) for line in output.read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["aliases"] == ["Fish alias"]
    assert rows[0]["source_url"] == "https://example.invalid/Catfish"
    report = json.loads(output.with_suffix(".manifest.json").read_text())
    assert report["collection_sha256"] == sha256_file(output)


def test_live_ingestion_preserves_github_and_builds_valid_manifest(monkeypatch, tmp_path):
    raw = tmp_path / "live.jsonl"
    successful_collection(monkeypatch, raw)
    base = tmp_path / "base"
    base_corpus(base)
    output = tmp_path / "prepared"
    report = ingest(raw, base, output)
    corpus = Corpus(output)
    assert report["document_count"] == 2
    assert corpus.get("wiki-123")["categories"] == ["fishing"]
    assert corpus.get("github-fish")["revision_or_commit"] == "fixture-1"
    assert corpus.sources[0]["status"] == "completed MediaWiki API collection"


@pytest.mark.parametrize(("headers", "failure_reason"), [
    ({}, "http_error"),
    ({"cf-mitigated": "challenge", "cf-ray": "fixture-ray"}, "cloudflare_challenge"),
])
def test_collection_failure_cannot_overwrite_existing_data(monkeypatch, tmp_path, headers, failure_reason):
    output = tmp_path / "live.jsonl"
    output.write_text("previous successful bytes", encoding="utf-8")
    def denied(*args, **kwargs):
        raise HTTPError("https://example.invalid", 403, "Forbidden", headers, None)
    monkeypatch.setattr("urllib.request.urlopen", denied)
    with pytest.raises(HTTPError):
        collect("https://example.invalid/api.php", output, titles=["Catfish"], delay=0)
    assert output.read_text() == "previous successful bytes"
    report = json.loads(output.with_suffix(".manifest.json").read_text())
    assert report["status"] == "failed"
    assert report["http_status"] == 403
    assert report["failure_reason"] == failure_reason
    assert report.get("cf_ray") == headers.get("cf-ray")
    with pytest.raises(ValueError, match="successfully completed"):
        ingest(output, tmp_path / "unused", tmp_path / "must-not-exist")
    assert not (tmp_path / "must-not-exist").exists()


def test_tampered_collection_is_rejected_before_output(monkeypatch, tmp_path):
    output = tmp_path / "live.jsonl"
    successful_collection(monkeypatch, output)
    output.write_text(output.read_text() + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        ingest(output, tmp_path / "unused", tmp_path / "must-not-exist")
    assert not (tmp_path / "must-not-exist").exists()


def test_browser_refresh_updates_one_wiki_revision_and_keeps_other_records(tmp_path):
    base = tmp_path / "base"
    base_corpus(base)
    original = Corpus(base).get("github-fish")
    wiki = {**original, "id": "wiki-123", "source_type": "wiki", "revision_or_commit": "455",
            "source_transport": "github-pinned-wiki-snapshot", "snapshot_id": "fixture",
            "aliases": ["Fish alias"]}
    corpus_path = base / "corpus.jsonl"
    with corpus_path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(wiki) + "\n")
    write_json(base / "corpus-manifest.json", {
        "corpus_sha256": sha256_file(corpus_path), "sources": [
            {"source_type": "wiki", "snapshot_id": "fixture", "document_count": 1},
            {"source_type": "github", "document_count": 1},
        ],
    })
    raw = tmp_path / "sample.json"
    write_json(raw, {"endpoint": WIKI_API, "acquisition": "browser", "documents": [{
        "requestedTitle": "Catfish", "url": f"{WIKI_API}?action=parse&page=Catfish",
        "httpStatus": 200, "retrievedAt": "2026-11-18T00:00:00Z",
        "response": {"parse": {"title": "Catfish", "pageid": 123, "revid": 456,
                               "text": '<div class="mw-parser-output"><p>Catfish live in rivers.</p></div>',
                               "categories": [{"category": "Fish"}]}},
    }]})
    destination = tmp_path / "prepared"
    report = refresh_from_browser(raw, base, destination)
    refreshed = Corpus(destination)
    article = refreshed.get("wiki-123")
    assert report["document_count"] == 2
    assert refreshed.get("github-fish") == original
    assert Corpus(base).get("wiki-123") == wiki
    assert article["text"] == "Catfish live in rivers."
    assert article["revision_or_commit"] == "456"
    assert article["browser_capture_sha256"] == sha256_file(raw)
    assert article["aliases"] == ["Fish alias"]
    assert article["categories"] == ["fishing"]
    assert "snapshot_id" not in article
    assert article["source_url"].endswith("title=Catfish&oldid=456")
    assert [source["document_count"] for source in report["sources"]] == [1, 0, 1]
