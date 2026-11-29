"""Evaluation metrics, written out explicitly so they are easy to explain in a viva.

* Top-k accuracy: fraction of incidents whose true root cause is among the
  model's first k suggestions. Top-1 = "was the first guess right?".
* Mean Reciprocal Rank (MRR): average of 1/rank of the true root cause.
  Rank 1 -> 1.0, rank 2 -> 0.5, rank 3 -> 0.33 ... It rewards ranking the true
  cause near the top even when the first guess is wrong.
* Precision / recall / F1 for anomaly detection:
    precision = flagged samples that were truly anomalous / all flagged samples
    recall    = truly anomalous samples that were flagged / all truly anomalous samples
    F1        = harmonic mean of precision and recall
"""
from __future__ import annotations

from collections.abc import Sequence


def rank_of(true_item: str, ranking: Sequence[str]) -> int | None:
    try:
        return list(ranking).index(true_item) + 1
    except ValueError:
        return None


def topk_accuracy(ranks: Sequence[int | None], k: int) -> float:
    if not ranks:
        return 0.0
    return sum(1 for r in ranks if r is not None and r <= k) / len(ranks)


def mean_reciprocal_rank(ranks: Sequence[int | None]) -> float:
    if not ranks:
        return 0.0
    return sum(1.0 / r for r in ranks if r) / len(ranks)


def random_ranking_expectation(n_candidates: int) -> dict[str, float]:
    """Expected metrics of a uniformly random ranking (computed analytically, no sampling noise)."""
    n = n_candidates
    return {
        "top1": 1 / n,
        "top3": min(3, n) / n,
        "mrr": sum(1 / k for k in range(1, n + 1)) / n,
    }


def precision_recall_f1(tp: int, fp: int, fn: int) -> dict[str, float]:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}
