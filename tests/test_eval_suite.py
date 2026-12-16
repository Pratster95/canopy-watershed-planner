"""Runs the offline golden-dataset regression evaluation harness inside pytest."""

from __future__ import annotations

from evals.run_eval import run_golden_eval


def test_golden_dataset_passes_threshold() -> None:
    results, score, threshold = run_golden_eval()
    failures = [f"{r.case_id}: {r.detail}" for r in results if not r.passed]
    assert score >= threshold, f"Golden eval {score:.1%} < {threshold:.1%}. Failures: {failures}"
