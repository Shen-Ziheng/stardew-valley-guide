"""Validated corpus plus a transactional SQLite document store."""
import hashlib
import json
import sqlite3
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Corpus:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.path = data_dir / "corpus.jsonl"
        self.db_path = data_dir / "catalog.sqlite"
        self.documents = {}
        self.sha256 = None
        self.sources = []
        self.manifest = {}
        if self.path.exists():
            self.load()

    def load(self):
        docs = {}
        for number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            doc = json.loads(line)
            required = ("id", "title", "text", "source_url", "source_type", "categories", "license")
            if any(key not in doc for key in required):
                raise ValueError(f"Corpus line {number} is missing required provenance fields")
            if doc["id"] in docs:
                raise ValueError(f"Duplicate document ID at line {number}")
            if not doc["text"].strip():
                raise ValueError(f"Empty document at line {number}")
            docs[doc["id"]] = doc
        self.documents = docs
        self.sha256 = sha256_file(self.path)
        manifest_path = self.data_dir / "corpus-manifest.json"
        self.manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
        if self.manifest.get("corpus_sha256") != self.sha256:
            raise ValueError("Corpus provenance manifest is missing or does not match corpus bytes")
        self.sources = self.manifest.get("sources", [])
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            conn.execute("DELETE FROM documents")
            conn.executemany("INSERT INTO documents VALUES (?, ?)",
                             [(key, json.dumps(doc, ensure_ascii=False)) for key, doc in docs.items()])

    def get(self, document_id: str):
        return self.documents.get(document_id)

    def summary(self):
        categories = {name: sum(name in doc["categories"] for doc in self.documents.values())
                      for name in ("crops", "fishing", "bundles", "gifts")}
        return {
            "document_count": len(self.documents), "categories": categories,
            "corpus_sha256": self.sha256, "sources": self.sources,
            "created_at": self.manifest.get("created_at"),
            "game_versions": sorted({d["game_version"] for d in self.documents.values() if d.get("game_version")}),
        }
