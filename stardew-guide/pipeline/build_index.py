"""Build a content-addressed Anserini Lucene index; publish manifest only on success."""
import argparse
import importlib.metadata
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from backend.app.config import DATA_DIR, INDEX_DIR
from backend.app.corpus import Corpus
from backend.app.datasets import now, write_json


def build(data_dir=DATA_DIR, index_dir=INDEX_DIR):
    corpus = Corpus(data_dir)
    if not corpus.documents:
        raise ValueError("No corpus is available; prepare verified source data first")
    version = importlib.metadata.version("pyserini")
    package = Path(importlib.util.find_spec("pyserini").origin).parent
    jars = list((package / "resources" / "jars").glob("anserini-*-fatjar.jar"))
    if len(jars) != 1:
        raise RuntimeError("Expected one pinned Anserini fat JAR in the Pyserini distribution")
    index_id = f"en-{version}-{corpus.sha256[:16]}"
    index_dir.mkdir(parents=True, exist_ok=True)
    destination = index_dir / index_id
    manifest = {"index_id": index_id, "corpus_sha256": corpus.sha256, "document_count": len(corpus.documents),
                "pyserini_version": version, "anserini_jar": jars[0].name,
                "language": "en", "analyzer": "EnglishAnalyzer", "created_at": now()}
    if destination.exists():
        if not list(destination.glob("segments_*")):
            raise RuntimeError("Existing content-addressed index is incomplete; do not overwrite it blindly")
        write_json(index_dir / "manifest.json", manifest)
        print(f"Reusing verified content-addressed index {index_id}")
        return
    with tempfile.TemporaryDirectory(prefix="stardew-index-") as temporary:
        root = Path(temporary)
        inputs = root / "jsonl"
        inputs.mkdir()
        with (inputs / "documents.jsonl").open("w", encoding="utf-8") as out:
            for doc in corpus.documents.values():
                aliases = " ".join(doc.get("aliases", []))
                out.write(json.dumps({"id": doc["id"], "contents": doc["title"] + "\n" + aliases + "\n" + doc["text"]}, ensure_ascii=False) + "\n")
        java = str(Path(os.environ["JAVA_HOME"]) / "bin" / "java") if os.environ.get("JAVA_HOME") else "java"
        command = [java, "-Xmx1g", "-cp", str(jars[0]), "io.anserini.index.IndexCollection",
                   "-collection", "JsonCollection", "-input", str(inputs), "-index", str(root / "index"),
                   "-generator", "DefaultLuceneDocumentGenerator", "-threads", "2", "-storeRaw"]
        subprocess.run(command, check=True)
        if not list((root / "index").glob("segments_*")):
            raise RuntimeError("Anserini did not produce Lucene segment files")
        shutil.move(str(root / "index"), str(destination))
    write_json(index_dir / "manifest.json", manifest)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--index-dir", type=Path, default=INDEX_DIR)
    args = parser.parse_args()
    build(args.data_dir, args.index_dir)
