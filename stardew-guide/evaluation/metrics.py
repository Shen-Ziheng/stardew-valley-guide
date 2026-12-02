"""Auditable MRR@k and graded nDCG@k, with explicit unjudged treatment."""
import math


def score_query(ranking: list[str], judgments: dict[str, int], k: int = 10) -> dict:
    if k < 1:
        raise ValueError("k must be positive")
    if len(ranking) != len(set(ranking)):
        raise ValueError("A ranking must not contain duplicate document IDs")
    if any(type(grade) is not int or grade not in (0, 1, 2) for grade in judgments.values()):
        raise ValueError("Relevance grades must be 0, 1, or 2")
    top = ranking[:k]
    rr = next((1 / rank for rank, doc in enumerate(top, 1) if judgments.get(doc, 0) >= 1), 0.0)
    dcg = sum((2 ** judgments.get(doc, 0) - 1) / math.log2(rank + 1)
              for rank, doc in enumerate(top, 1))
    ideal = sorted(judgments.values(), reverse=True)[:k]
    idcg = sum((2 ** rel - 1) / math.log2(rank + 1) for rank, rel in enumerate(ideal, 1))
    return {
        "mrr": rr, "ndcg": dcg / idcg if idcg else 0.0,
        "judged_at_k": sum(doc in judgments for doc in top),
        "retrieved_at_k": len(top), "has_relevant": any(rel > 0 for rel in judgments.values()),
    }


def aggregate(rows: list[dict]) -> dict:
    count = len(rows)
    return {
        "query_count": count,
        "mrr": sum(row["mrr"] for row in rows) / count if count else None,
        "ndcg": sum(row["ndcg"] for row in rows) / count if count else None,
        "no_relevant_queries": sum(not row["has_relevant"] for row in rows),
        "judged_at_k": sum(row["judged_at_k"] for row in rows),
        "retrieved_at_k": sum(row["retrieved_at_k"] for row in rows),
    }
