"""Recompute metrics from exported TREC run/qrels files without the server or JVM."""
import argparse
import json
from pathlib import Path
from evaluation.metrics import aggregate, score_query


def reproduce(directory: Path):
    report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    dataset = json.loads((directory / "dataset.json").read_text(encoding="utf-8"))
    qrels = {}
    for line in (directory / "qrels.txt").read_text(encoding="utf-8").splitlines():
        qid, _, doc, grade = line.split()
        qrels.setdefault(qid, {})[doc] = int(grade)
    questions = [q for q in dataset["queries"] if report["split"] == "all" or q["split"] == report["split"]]
    output = {}
    for method in ("bm25", "expanded"):
        runs = {}
        for line in (directory / f"{method}.run").read_text(encoding="utf-8").splitlines():
            qid, _, doc, rank, score, _ = line.split()
            runs.setdefault(qid, []).append((int(rank), doc))
        scores = [score_query([doc for _, doc in sorted(runs.get(q["id"], []))], qrels.get(q["id"], {}), report["cutoff"]) for q in questions]
        output[method] = aggregate(scores)
        for metric in ("mrr", "ndcg"):
            if abs(output[method][metric] - report["methods"][method][metric]) > 1e-12:
                raise ValueError(f"Exported {method} {metric} does not match recomputed value")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path, help="Directory containing an extracted evaluation export")
    args = parser.parse_args()
    print(json.dumps(reproduce(args.directory), indent=2))
