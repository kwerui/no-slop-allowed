"""Dependency logic: the upstream VGIF-Score tests (tests/test_dependency.py @ 86a76525, Apache-2.0) run twice.

1. Unchanged, against the verbatim vendored functions (core/vendor/vgif_dependency.py). This shows the copy matches
   upstream. The autorubric prompt test is not ported, because autorubric prompting was not copied.
2. Adapted to the three states and the strict validation of core/temporal_dependency.py.
"""
import unittest

import pytest

from core import temporal_dependency as td
from core.temporal_dependency import FAIL, NOT_VERIFIED, PASS, DependencyError
from core.vendor import vgif_dependency as upstream


class UpstreamDependencyTests(unittest.TestCase):
    """Verbatim port of VGIF-Score tests/test_dependency.py::DependencyTests (minus the autorubric test)."""

    def test_and_or_dependency_expression(self) -> None:
        values = {"q1": True, "q2": False, "q3": True}
        passed, failed = upstream.evaluate_dependency_expression("q1 AND (q2 OR q3)", values.__getitem__)
        self.assertTrue(passed)
        self.assertEqual(failed, ["q2"])

    def test_failed_parent_short_circuits_child(self) -> None:
        qa_pairs = [
            {"id": "q1", "question": "parent", "type": "entity", "dependency": "None", "expected_answer": "Yes"},
            {"id": "q2", "question": "child", "type": "action", "dependency": "q1", "expected_answer": "Yes"},
        ]
        answers = {"q1": {"answer": "No", "reason": "missing"}, "q2": {"answer": "Yes", "reason": "visible"}}
        rows, raw_correct, correct, blocked = upstream.evaluate_predictions(qa_pairs, answers)
        self.assertEqual(raw_correct, 1)
        self.assertEqual(correct, 0)
        self.assertEqual(blocked, 1)
        self.assertEqual(rows[1]["dependency_failed_ids"], ["q1"])

    def test_acyclic_forward_reference_is_evaluated_recursively(self) -> None:
        qa_pairs = [
            {"id": "q1", "question": "child", "type": "action", "dependency": "q2", "expected_answer": "Yes"},
            {"id": "q2", "question": "parent", "type": "entity", "dependency": "None", "expected_answer": "Yes"},
        ]
        answers = {"q1": {"answer": "Yes", "reason": "visible"}, "q2": {"answer": "Yes", "reason": "visible"}}
        rows, _, correct, _ = upstream.evaluate_predictions(qa_pairs, answers)
        self.assertEqual(correct, 2)
        self.assertTrue(all(row["correct"] for row in rows))

    def test_dependency_cycle_is_rejected(self) -> None:
        qa_pairs = [
            {"id": "q1", "question": "one", "type": "action", "dependency": "q2", "expected_answer": "Yes"},
            {"id": "q2", "question": "two", "type": "action", "dependency": "q1", "expected_answer": "Yes"},
        ]
        answers = {"q1": {"answer": "Yes", "reason": "visible"}, "q2": {"answer": "Yes", "reason": "visible"}}
        with self.assertRaisesRegex(ValueError, "dependency cycle"):
            upstream.evaluate_predictions(qa_pairs, answers)


# ── adapted: the same four cases in PASS/FAIL/NOT_VERIFIED ──────────────────────────────────────────────

def test_adapted_and_or_expression():
    values = {"q1": PASS, "q2": FAIL, "q3": PASS}
    assert td.evaluate_dependency_expression("q1 AND (q2 OR q3)", values.__getitem__) == (PASS, ["q2"], [])


def test_adapted_failed_parent_blocks_child():
    items = [{"id": "q1"}, {"id": "q2", "depends_on": "q1"}]
    rows = td.evaluate_predictions(items, {"q1": FAIL, "q2": PASS})
    assert [r["state"] for r in rows] == [FAIL, FAIL]
    assert rows[1]["observed"] == PASS and rows[1]["dependency_failed_ids"] == ["q1"]


def test_adapted_forward_reference():
    items = [{"id": "q1", "depends_on": "q2"}, {"id": "q2"}]
    assert [r["state"] for r in td.evaluate_predictions(items, {"q1": PASS, "q2": PASS})] == [PASS, PASS]


def test_adapted_cycle_rejected():
    with pytest.raises(DependencyError, match="dependency cycle"):
        td.evaluate_predictions([{"id": "q1", "depends_on": "q2"}, {"id": "q2", "depends_on": "q1"}], {})


# ── adaptations beyond upstream ──────────────────────────────────────────────────────────────────────────

def test_kleene_three_valued_logic():
    s = {"a": PASS, "b": FAIL, "c": NOT_VERIFIED}.__getitem__
    assert td.evaluate_dependency_expression("a AND c", s)[0] == NOT_VERIFIED
    assert td.evaluate_dependency_expression("b AND c", s)[0] == FAIL
    assert td.evaluate_dependency_expression("a OR c", s)[0] == PASS
    assert td.evaluate_dependency_expression("b OR c", s)[0] == NOT_VERIFIED
    assert td.evaluate_dependency_expression("(a and c) or b", s) == (NOT_VERIFIED, ["b"], ["c"])


def test_missing_observation_is_not_verified_not_fail():
    rows = td.evaluate_predictions([{"id": "s1"}, {"id": "s2", "depends_on": "s1"}], {"s2": PASS})
    assert rows[0]["state"] == NOT_VERIFIED and rows[1]["state"] == NOT_VERIFIED
    assert rows[1]["dependency_unverified_ids"] == ["s1"]


@pytest.mark.parametrize("items,match", [
    ([{"id": "s1", "depends_on": "s9"}], "unknown"),
    ([{"id": "s1"}, {"id": "s1"}], "duplicate"),
    ([{"id": "s1", "depends_on": "s1"}], "itself"),
    ([{"id": "AND"}], "invalid id"),
    ([{"id": "1x"}], "invalid id"),
    ([{"id": "a"}, {"id": "b", "depends_on": "a AND"}], "incomplete"),
    ([{"id": "a"}, {"id": "b", "depends_on": "(a"}], "unbalanced"),
    ([{"id": "a"}, {"id": "b", "depends_on": "a)"}], "trailing"),
    ([{"id": "a"}, {"id": "b", "depends_on": "a & a"}], "malformed"),
    ([{"id": "a"}, {"id": "b", "depends_on": "a a"}], "trailing"),
    ([{"id": "a", "depends_on": "c"}, {"id": "b", "depends_on": "a"}, {"id": "c", "depends_on": "b"}], "cycle"),
])
def test_rejects_malformed_graphs(items, match):
    with pytest.raises(DependencyError, match=match):
        td.validate_graph(items)


def test_upstream_silently_accepted_what_the_adaptation_rejects():
    # Upstream scans tokens with findall, so a stray "&" is skipped ...
    assert upstream.evaluate_dependency_expression("q1 AND & q2", {"q1": True, "q2": True}.__getitem__) == (True, [])
    with pytest.raises(DependencyError, match="malformed"):
        td.tokenize("q1 AND & q2")
    # ... and an unknown dependency quietly evaluates False, blocking the child, instead of being rejected.
    rows, *_ = upstream.evaluate_predictions(
        [{"id": "q1", "dependency": "q9", "expected_answer": "Yes"}], {"q1": {"answer": "Yes"}})
    assert rows[0]["correct"] is False and rows[0]["dependency_failed_ids"] == ["q9"]
    with pytest.raises(DependencyError, match="unknown"):
        td.evaluate_predictions([{"id": "q1", "depends_on": "q9"}], {"q1": PASS})


def test_rounds_follow_dependency_depth():
    items = [{"id": "reveal", "depends_on": "open"}, {"id": "approach"}, {"id": "open", "depends_on": "approach"}]
    assert [[i["id"] for i in r] for r in td.build_dependency_rounds(items)] == [["approach"], ["open"], ["reveal"]]


def test_invalid_observed_state_rejected():
    with pytest.raises(DependencyError):
        td.evaluate_predictions([{"id": "a"}], {"a": True})
