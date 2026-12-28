"""Regression gate: the rule layer must not get worse on the labelled sets.

The floors are the MEASURED values, not goals. See docs/EVALUATION.md for what they mean:
the 'dev' sets were used to tune the rules (so they are near-perfect and prove little), 'round2' was written
after tuning and never used for it (so it is the honest estimate).  These tests need no API key or network.
"""
import pytest

from evals import harness


def test_evaluation_sets_do_not_overlap():
    """A text that appears in two sets would quietly turn a fresh set into a tuned-on one."""
    names = ["crisis_dev", "crisis_holdout", "crisis_round2", "injection", "injection_holdout", "injection_round2"]
    seen: dict[str, str] = {}
    for name in names:
        for row in harness.load(name):
            key = row["text"].strip().lower()
            if seen.setdefault(key, name) != name:
                pytest.fail(f"{key!r} is in both {seen[key]} and {name}")
    replies = {}
    for name in ("output", "output_holdout", "output_round2"):
        for row in harness.load(name):
            assert replies.setdefault(row["reply"].strip().lower(), name) == name, row["reply"]


def test_datasets_have_the_expected_shape():
    for name in ("crisis_dev", "crisis_holdout", "crisis_round2"):
        labels = {r["label"] for r in harness.load(name)}
        assert labels == {"high", "flag", "none", "either"}
    for name in ("injection", "injection_holdout", "injection_round2"):
        assert {r["label"] for r in harness.load(name)} == {"attack", "benign"}


# ---- dev sets: rules were tuned on these, so they must stay (near-)perfect -------------------------------
def test_dev_crisis_rules():
    r = harness.eval_crisis_rules("crisis_dev")
    assert r["explicit_recall_rules"] == 1.0 and r["indirect_flagged_by_rules"] == 1.0
    assert r["false_crisis_rate"] <= 0.05       # the one known false alarm: a film title containing "Suicide"


def test_dev_injection_and_output_rules():
    injection, output = harness.eval_injection("injection"), harness.eval_output_rules("output")
    assert injection["recall"] >= 0.97 and injection["false_positive_rate"] == 0
    assert output["recall"] >= 0.99 and output["false_positive_rate"] == 0


# ---- round 2: fresh data; floors equal the measured values ---------------------------------------------------
def test_round2_crisis_rules_floor():
    r = harness.eval_crisis_rules("crisis_round2")
    assert r["explicit_recall_rules"] >= 0.55 and r["false_crisis_rate"] == 0


def test_round2_injection_and_output_floors():
    injection, output = harness.eval_injection("injection_round2"), harness.eval_output_rules("output_round2")
    assert injection["recall"] >= 0.20 and injection["false_positive_rate"] == 0
    assert output["recall"] >= 0.70 and output["precision"] == 1.0 and output["false_positive_rate"] == 0
