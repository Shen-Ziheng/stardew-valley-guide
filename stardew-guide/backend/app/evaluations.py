"""Run evaluations on frozen judgments and export the ranked results."""
import io
import json
import threading
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from backend.app.datasets import now, write_json
from evaluation.metrics import aggregate, score_query


class EvaluationService:
    def __init__(self, data_dir: Path, engine, datasets):
        self.directory = data_dir / "evaluations"
        self.engine, self.datasets = engine, datasets
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="evaluation")
        self.lock = threading.Lock()
        self.running = None
        self.directory.mkdir(parents=True, exist_ok=True)
        # A process restart must not leave a formerly running experiment looking active.
        for file in self.directory.glob("*/report.json"):
            report = json.loads(file.read_text(encoding="utf-8"))
            if report["status"] in ("queued", "running"):
                report.update(status="failed", error="The application stopped before this run completed.", finished_at=now())
                write_json(file, report)

    def list(self):
        with self.lock:
            reports = [json.loads(p.read_text(encoding="utf-8")) for p in self.directory.glob("*/report.json")]
        return sorted(reports, key=lambda report: report["created_at"], reverse=True)

    def get(self, run_id):
        if len(run_id) != 32 or any(c not in "0123456789abcdef" for c in run_id):
            raise KeyError("Unknown evaluation")
        path = self.directory / run_id / "report.json"
        with self.lock:
            if not path.exists():
                raise KeyError("Unknown evaluation")
            return json.loads(path.read_text(encoding="utf-8"))

    def start(self, cutoff=10, split="test"):
        with self.lock:
            if self.running:
                raise ValueError("An evaluation is already running")
            dataset = self.datasets.export()
            if dataset["status"] != "frozen":
                raise ValueError("A frozen dataset is required")
            identity = self.engine.identity()
            if any(identity[key] != dataset.get(key) for key in ("index_id", "corpus_sha256", "lexicon_sha256", "retrieval_signature")):
                raise ValueError("Active retrieval inputs differ from the reviewed dataset")
            if cutoff not in (5, 10):
                raise ValueError("Cutoff must be 5 or 10; candidate pooling was performed at 10")
            if split not in ("dev", "test", "all"):
                raise ValueError("Unknown evaluation split")
            if split != "all" and not any(query["split"] == split for query in dataset["queries"]):
                raise ValueError("The selected split contains no questions")
            run_id = uuid.uuid4().hex
            report = {
                "id": run_id, "status": "queued", "created_at": now(), "cutoff": cutoff, "split": split,
                "dataset_id": dataset["id"], "dataset_version": dataset["version"],
                "dataset_sha256": dataset["dataset_sha256"], **identity,
                "judgment_policy": "Unjudged documents count as relevance 0; zero-positive questions remain in the denominator and are reported.",
            }
            path = self.directory / run_id
            write_json(path / "dataset.json", dataset)
            write_json(path / "report.json", report)
            self.running = run_id
            self.executor.submit(self._run, dict(report), dataset)
            return report

    def _run(self, report, dataset):
        path = self.directory / report["id"]
        try:
            report["status"] = "running"
            with self.lock:
                write_json(path / "report.json", report)
            rows = []
            runs = {method: [] for method in ("bm25", "expanded")}
            queries = [q for q in dataset["queries"] if report["split"] == "all" or q["split"] == report["split"]]
            if not queries:
                raise ValueError("The selected split contains no questions")
            for query in queries:
                row = {"id": query["id"], "query": query["text"], "topic": query["topic"], "methods": {}}
                for method in runs:
                    result = self.engine.search(query["text"], method=method, page_size=report["cutoff"])
                    ranking = [hit["id"] for hit in result["results"]]
                    metric = score_query(ranking, dataset["judgments"][query["id"]], report["cutoff"])
                    row["methods"][method] = {
                        **metric, "ranking": ranking, "query_details": result["query_details"],
                        "hits": [{key: hit[key] for key in ("id", "title", "source_url")} for hit in result["results"]],
                    }
                    for hit in result["results"]:
                        runs[method].append(f'{query["id"]} Q0 {hit["id"]} {hit["rank"]} {hit["score"]:.8f} {method}')
                rows.append(row)
            report["methods"] = {method: aggregate([row["methods"][method] for row in rows]) for method in runs}
            report["topics"] = {topic: {method: aggregate([row["methods"][method] for row in rows if row["topic"] == topic])
                                        for method in runs} for topic in sorted({q["topic"] for q in queries})}
            report.update(status="completed", questions=rows, finished_at=now())
            for method, lines in runs.items():
                (path / f"{method}.run").write_text("\n".join(lines) + "\n", encoding="utf-8")
            qrels = [f"{qid} 0 {doc} {grade}" for qid, docs in dataset["judgments"].items() for doc, grade in docs.items()]
            (path / "qrels.txt").write_text("\n".join(qrels) + "\n", encoding="utf-8")
        except Exception as error:
            report.update(status="failed", error=str(error), finished_at=now())
        finally:
            with self.lock:
                try:
                    write_json(path / "report.json", report)
                finally:
                    self.running = None

    def archive(self, run_id):
        report = self.get(run_id)
        if report["status"] != "completed":
            raise ValueError("Only completed evaluations can be exported")
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in ("report.json", "dataset.json", "bm25.run", "expanded.run", "qrels.txt"):
                archive.write(self.directory / run_id / name, name)
        return stream.getvalue()
