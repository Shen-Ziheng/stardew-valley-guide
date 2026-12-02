"""Retrieve and rank documents with Lucene BM25."""
import importlib.metadata
import hashlib
import json
import re
import threading
import time
from pathlib import Path

from backend.app.config import BM25_B, BM25_K1, CATEGORIES, EXPANSION_WEIGHT, ORIGINAL_WEIGHT
from backend.app.expansion import expand_query, load_lexicon


class SearchUnavailable(RuntimeError):
    pass


def snippet(text: str, terms: list[str], length=260):
    text = re.sub(r"\s+", " ", text).strip()
    words = [re.escape(term) for term in terms if len(term) > 2]
    match = re.search(r"\b(?:" + "|".join(words) + r")\b", text, re.I) if words else None
    start = max(0, match.start() - 65) if match else 0
    if start:
        following_space = text.find(" ", start)
        if following_space != -1:
            start = following_space + 1
    excerpt = text[start:start + length]
    return ("…" if start else "") + excerpt + ("…" if start + length < len(text) else "")


class SearchEngine:
    def __init__(self, corpus, index_dir: Path):
        self.corpus = corpus
        self.index_dir = index_dir
        self.lock = threading.RLock()
        self.ready = False
        self.error = None
        self.searcher = None
        self.manifest = {}
        self._load()

    def _load(self):
        try:
            manifest_path = self.index_dir / "manifest.json"
            if not self.corpus.documents:
                raise SearchUnavailable("No verified corpus is installed. Run the data setup command.")
            if not manifest_path.exists():
                raise SearchUnavailable("The Lucene index has not been built. Run the index command.")
            self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if self.manifest["corpus_sha256"] != self.corpus.sha256:
                raise SearchUnavailable("The index does not match the corpus. Rebuild the index before searching.")
            if importlib.metadata.version("pyserini") != self.manifest["pyserini_version"]:
                raise SearchUnavailable("The installed Pyserini version differs from the index manifest.")
            self.lexicon = load_lexicon()
            from pyserini.pyclass import autoclass, JFloat, JHashMap
            self.JFloat, self.JHashMap = JFloat, JHashMap
            self.analyzer_utils = autoclass("io.anserini.analysis.AnalyzerUtils")
            self.generator = autoclass("io.anserini.search.query.BagOfWordsQueryGenerator")()
            self.searcher = autoclass("io.anserini.search.SimpleSearcher")(str(self.index_dir / self.manifest["index_id"]))
            self.searcher.set_bm25(BM25_K1, BM25_B)
            self.ready = True
        except Exception as error:
            self.error = str(error)

    def identity(self):
        if not self.ready:
            raise SearchUnavailable(self.error or "Search is unavailable")
        identity = {"engine": "Anserini / Lucene BM25 via Pyserini", "index_id": self.manifest["index_id"],
                "corpus_sha256": self.corpus.sha256, "pyserini_version": self.manifest["pyserini_version"],
                "analyzer": "EnglishAnalyzer (Porter stemming, default stopwords)",
                "query_preprocessing": "shared-question-stopwords-v1",
                "bm25": {"k1": BM25_K1, "b": BM25_B}, "lexicon_sha256": self.lexicon[1],
                "original_weight": ORIGINAL_WEIGHT, "expansion_weight": EXPANSION_WEIGHT}
        identity["retrieval_signature"] = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        return identity

    def search(self, query: str, method="expanded", category="all", page=1, page_size=10):
        if not self.ready:
            raise SearchUnavailable(self.error or "Search is unavailable")
        if method not in ("bm25", "expanded") or category not in CATEGORIES:
            raise ValueError("Unknown retrieval method or category")
        if not query.strip() or len(query) > 500:
            raise ValueError("Enter a question between 1 and 500 characters")
        if page < 1 or page_size < 1 or page_size > 50:
            raise ValueError("Invalid result page")
        started = time.perf_counter()
        details = expand_query(query, enabled=method == "expanded", lexicon=self.lexicon)
        with self.lock:
            analyzer = self.searcher.get_analyzer()
            weights = {}
            for token in self.analyzer_utils.analyze(analyzer, details["retrieval_text"]):
                weights[str(token)] = ORIGINAL_WEIGHT
            original_tokens = set(weights)
            effective = []
            for added in details["expanded_terms"]:
                tokens = [str(token) for token in self.analyzer_utils.analyze(analyzer, added["term"])]
                novel = [token for token in tokens if token not in weights]
                if novel:
                    effective.append(added)
                    for token in novel:
                        weights[token] = EXPANSION_WEIGHT
            # Report only terms that actually contribute a new analyzed clause.
            details["expanded_terms"] = effective
            details["analyzed_original_terms"] = sorted(original_tokens)
            java_weights = self.JHashMap()
            for token, weight in sorted(weights.items()):
                java_weights.put(token, self.JFloat(weight))
            java_query = self.generator.buildQuery("contents", java_weights)
            details["executed"] = str(java_query.toString())
            # This course-size corpus is exhaustively retrieved, so the match count and category filter are exact.
            hits = self.searcher.search(java_query, max(1, len(self.corpus.documents))) if weights else []
            matched = []
            for hit in hits:
                doc = self.corpus.get(str(hit.docid))
                if doc is None:
                    raise SearchUnavailable("Index contains a document absent from its corpus")
                if category == "all" or category in doc["categories"]:
                    matched.append((float(hit.score), doc))
        matched.sort(key=lambda item: (-item[0], item[1]["id"]))
        count = len(matched)
        total_pages = (count + page_size - 1) // page_size
        if page > max(total_pages, 1):
            raise ValueError("Result page is outside the available matches")
        terms = re.findall(r"\w+", query) + [term["term"] for term in details["expanded_terms"]]
        start = (page - 1) * page_size
        results = [{**doc, "score": score, "rank": rank, "snippet": snippet(doc["text"], terms)}
                   for rank, (score, doc) in enumerate(matched[start:start + page_size], start + 1)]
        return {"query": query, "method": method, "category": category, "query_details": details,
                "results": results, "matched_count": count, "page": page, "page_size": page_size,
                "page_count": total_pages, "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
                "index_id": self.manifest["index_id"]}

    def close(self):
        if self.searcher:
            self.searcher.close()
