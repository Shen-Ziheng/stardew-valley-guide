import json

import pytest

from backend.app import expansion
from backend.app.search import SearchEngine, SearchUnavailable


def test_actual_lucene_ranking_category_and_pagination(indexed_fixture):
    _, _, engine = indexed_fixture
    result = engine.search("catfish river rain", method="bm25")
    assert result["results"][0]["id"] == "test-fish"
    assert result["results"][0]["score"] > 0
    assert result["query_details"]["expanded_terms"] == []
    assert engine.search("catfish", category="crops")["results"] == []
    result = engine.search("spring", method="bm25", page_size=1)
    assert result["matched_count"] >= 2
    second = engine.search("spring", method="bm25", page_size=1, page=2)
    assert result["results"][0]["id"] != second["results"][0]["id"]
    assert second["results"][0]["rank"] == 2


def test_expansion_is_real_weighted_query_and_no_fake_fallback(indexed_fixture):
    _, _, engine = indexed_fixture
    assert engine.search("presents", method="bm25")["results"] == []
    expanded = engine.search("presents", method="expanded")
    assert expanded["results"][0]["id"] == "test-villager"
    assert "0.35" in expanded["query_details"]["executed"]
    # gift/gifts share a stem: only one actual new clause may be reported.
    assert len([x for x in expanded["query_details"]["expanded_terms"] if x["term"] in ("gift", "gifts")]) == 1
    assert engine.search("zxqvnonexistentterm")["results"] == []
    assert engine.search("the and of")["results"] == []
    with pytest.raises(ValueError):
        engine.search(" ")


def test_missing_index_is_explicit(indexed_fixture, tmp_path):
    _, _, engine = indexed_fixture
    missing = SearchEngine(engine.corpus, tmp_path / "missing")
    assert not missing.ready
    with pytest.raises(SearchUnavailable):
        missing.search("Catfish")


def test_engine_pins_the_lexicon_for_queries_and_run_identity(indexed_fixture, tmp_path, monkeypatch):
    _, index, fixture_engine = indexed_fixture
    path = tmp_path / "expansions.json"
    data, _ = expansion.load_lexicon()
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(expansion, "LEXICON", path)
    engine = SearchEngine(fixture_engine.corpus, index)
    try:
        identity = engine.identity()
        data["rules"] = []
        path.write_text(json.dumps(data), encoding="utf-8")
        result = engine.search("presents", method="expanded")
        assert result["results"][0]["id"] == "test-villager"
        assert result["query_details"]["lexicon_sha256"] == identity["lexicon_sha256"]
        assert engine.identity() == identity
        restarted = SearchEngine(fixture_engine.corpus, index)
        try:
            assert restarted.identity()["lexicon_sha256"] != identity["lexicon_sha256"]
            assert restarted.search("presents", method="expanded")["results"] == []
        finally:
            restarted.close()
    finally:
        engine.close()
