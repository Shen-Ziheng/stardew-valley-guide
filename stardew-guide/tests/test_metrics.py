import math

import pytest

from evaluation.metrics import aggregate, score_query


def test_graded_ndcg_and_reciprocal_rank():
    result = score_query(["miss", "partial", "direct"], {"partial": 1, "direct": 2}, 3)
    expected = (1 / math.log2(3) + 3 / math.log2(4)) / (3 + 1 / math.log2(3))
    assert result["mrr"] == 0.5
    assert result["ndcg"] == pytest.approx(expected)
    assert result["judged_at_k"] == 2
    assert result["retrieved_at_k"] == 3


def test_cutoff_and_no_positive_queries_are_retained():
    assert score_query(["miss", "answer"], {"answer": 2}, 1)["mrr"] == 0
    empty = score_query([], {})
    positive = score_query(["answer"], {"answer": 2})
    summary = aggregate([empty, positive])
    assert summary["query_count"] == 2
    assert summary["no_relevant_queries"] == 1
    assert summary["mrr"] == 0.5
    assert summary["ndcg"] == 0.5
    assert aggregate([])["mrr"] is None


def test_invalid_metric_inputs_are_rejected():
    with pytest.raises(ValueError):
        score_query(["same", "same"], {"same": 2})
    with pytest.raises(ValueError):
        score_query([], {"a": True})
    with pytest.raises(ValueError):
        score_query([], {"a": 3})
