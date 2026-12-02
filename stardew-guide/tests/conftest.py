import json
from pathlib import Path

import pytest

from backend.app.corpus import Corpus, sha256_file
from backend.app.datasets import write_json
from backend.app.search import SearchEngine
from pipeline.build_index import build


@pytest.fixture(scope="session")
def indexed_fixture(tmp_path_factory):
    root = tmp_path_factory.mktemp("real-lucene")
    data = root / "data"
    data.mkdir()
    rows = []
    for identifier, title, text, category in [
        ("test-crop", "Parsnip", "Spring crop parsnip grows in four days. Harvest vegetables from seeds.", "crops"),
        ("test-fish", "Catfish", "Catfish fish lives in a river during spring and fall rain. Fishing location and weather.", "fishing"),
        ("test-villager", "Abigail", "Abigail loves gifts of amethyst and pumpkin. Villager friendship and birthday.", "gifts"),
        ("test-bundle", "Spring Crops Bundle", "Community center pantry bundle requires parsnip potato green bean cauliflower.", "bundles"),
    ]:
        rows.append({"id": identifier, "title": title, "text": text, "categories": [category],
                     "source_url": f"https://example.invalid/{identifier}", "source_type": "test-fixture",
                     "license": "Synthetic test-only data", "revision_or_commit": "test-1", "retrieved_at": "2026-01-01T00:00:00Z", "game_version": None})
    path = data / "corpus.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    write_json(data / "corpus-manifest.json", {"corpus_sha256": sha256_file(path), "sources": []})
    index = root / "index"
    build(data, index)
    engine = SearchEngine(Corpus(data), index)
    assert engine.ready, engine.error
    yield data, index, engine
    engine.close()
