"""Store candidate pools, relevance judgments, and frozen dataset versions."""
import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


def content_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


class DatasetStore:
    def __init__(self, data_dir: Path, query_path: Path):
        self.directory = data_dir / "annotations"
        self.state_path = self.directory / "starter.json"
        self.query_path = query_path
        self.lock = threading.RLock()
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        else:
            queries = self._load_queries()
            self.state = {
                "id": "starter", "name": "Four-topic player questions", "version": 1,
                "status": "draft", "origin": self._origin(queries), "queries": queries,
                "pools": {}, "judgments": {}, "reviews": {}, "created_at": now(),
                "index_id": None, "corpus_sha256": None, "lexicon_sha256": None, "retrieval_signature": None,
            }
            write_json(self.state_path, self.state)

    def _load_queries(self):
        queries = json.loads(self.query_path.read_text(encoding="utf-8"))
        if not isinstance(queries, list) or not queries:
            raise ValueError("The question file must contain a nonempty JSON list")
        ids = set()
        for question in queries:
            if not isinstance(question, dict):
                raise ValueError("Every question must be a JSON object")
            qid, query, origin = (question.get(key) for key in ("id", "text", "origin"))
            if not isinstance(qid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", qid) or qid in ids:
                raise ValueError("Question IDs must be unique and use letters, digits, hyphens or underscores")
            if not isinstance(query, str) or not query.strip() or len(query) > 500:
                raise ValueError(f"Question {qid} needs 1 to 500 characters")
            if question.get("topic") not in ("crops", "fishing", "bundles", "gifts") or question.get("split") not in ("dev", "test"):
                raise ValueError(f"Question {qid} needs a supported topic and a dev or test split")
            if not isinstance(origin, str) or not origin.strip():
                raise ValueError(f"Question {qid} needs a source description")
            ids.add(qid)
        return queries

    def _query(self, qid):
        query = next((q for q in self.state["queries"] if q["id"] == qid), None)
        if not query:
            raise KeyError("Unknown question")
        return query

    def summary(self):
        with self.lock:
            state = self.state
            return {key: state.get(key) for key in (
                "id", "name", "version", "status", "origin", "created_at", "frozen_at",
                "index_id", "corpus_sha256", "lexicon_sha256", "retrieval_signature", "dataset_sha256",
            )} | {
                "query_count": len(state["queries"]), "reviewed_queries": len(state["reviews"]),
                "judgment_count": sum(len(x) for x in state["judgments"].values()),
                "queries": [{**q, "reviewed": q["id"] in state["reviews"],
                             "candidate_count": len(state["pools"].get(q["id"], []))} for q in state["queries"]],
            }

    def candidates(self, qid, engine):
        with self.lock:
            query = self._query(qid)
            identity = engine.identity()
            if self.state["index_id"] and (
                self.state["index_id"] != identity["index_id"] or
                self.state["lexicon_sha256"] != identity["lexicon_sha256"] or
                self.state.get("retrieval_signature") != identity["retrieval_signature"]
            ):
                raise ValueError("Index or expansion lexicon changed. Export existing work and start a new dataset version.")
            if qid not in self.state["pools"]:
                if self.state["status"] == "frozen":
                    raise ValueError("Frozen dataset is missing its candidate pool")
                ids = set()
                for method in ("bm25", "expanded"):
                    result = engine.search(query["text"], method=method, page_size=10)
                    ids.update(item["id"] for item in result["results"])
                # Hash order deliberately hides which retrieval method proposed a result.
                self.state["pools"][qid] = sorted(ids, key=lambda doc: content_hash([qid, doc]))
                for key in ("index_id", "corpus_sha256", "lexicon_sha256", "retrieval_signature"):
                    self.state[key] = identity[key]
                write_json(self.state_path, self.state)
            judgments = self.state["judgments"].get(qid, {})
            return {
                "query": query, "status": self.state["status"],
                "review": self.state["reviews"].get(qid),
                "candidates": [{**engine.corpus.get(doc), "grade": judgments.get(doc)}
                               for doc in self.state["pools"][qid]],
            }

    def review(self, qid, grades, reviewer):
        with self.lock:
            self._query(qid)
            if self.state["status"] == "frozen":
                raise ValueError("Frozen labels are immutable. Start a new dataset version before editing.")
            if len(reviewer.strip()) < 2:
                raise ValueError("Enter the actual reviewer's name or identifier")
            pool = self.state["pools"].get(qid)
            if pool is None:
                raise ValueError("Load the candidate pool before saving a review")
            if set(grades) != set(pool):
                raise ValueError("Judge every pooled document, and only those documents")
            if any(type(grade) is not int or grade not in (0, 1, 2) for grade in grades.values()):
                raise ValueError("Every grade must be 0, 1, or 2")
            state = {**self.state,
                     "judgments": {**self.state["judgments"], qid: grades},
                     "reviews": {**self.state["reviews"], qid: {"reviewer": reviewer.strip(), "reviewed_at": now(), "method": "human-confirmed-ui"}}}
            write_json(self.state_path, state)
            self.state = state
            return self.summary()

    def freeze(self, engine):
        with self.lock:
            if self.state["status"] == "frozen":
                return self.summary()
            if any(q["id"] not in self.state["reviews"] for q in self.state["queries"]):
                raise ValueError("Every question needs a complete human-confirmed review before freezing")
            identity = engine.identity()
            if any(self.state.get(key) != identity[key] for key in ("index_id", "corpus_sha256", "lexicon_sha256", "retrieval_signature")):
                raise ValueError("Review inputs no longer match the active index and lexicon")
            self.state["status"] = "frozen"
            self.state["frozen_at"] = now()
            self.state["dataset_sha256"] = content_hash({key: self.state[key] for key in ("queries", "judgments", "reviews", "corpus_sha256", "lexicon_sha256", "retrieval_signature")})
            write_json(self.state_path, self.state)
            return self.summary()

    def export(self):
        with self.lock:
            return json.loads(json.dumps(self.state))

    def new_version(self):
        with self.lock:
            queries = self._load_queries()
            version = self.state["version"]
            write_json(self.directory / f"starter-v{version}-{content_hash(self.state)[:10]}.json", self.state)
            state = {**self.state, "version": version + 1, "status": "draft", "pools": {}, "judgments": {},
                     "reviews": {}, "queries": queries, "origin": self._origin(queries), "index_id": None,
                     "corpus_sha256": None, "lexicon_sha256": None, "retrieval_signature": None, "created_at": now()}
            state.pop("dataset_sha256", None)
            state.pop("frozen_at", None)
            write_json(self.state_path, state)
            self.state = state
            return self.summary()

    @staticmethod
    def _origin(queries):
        origins = sorted({question["origin"] for question in queries})
        return " · ".join(origins)
