"""Verbatim functions from PRIS-CV/VGIF-SCORE @ 86a76525eeb2087097f4dd829edff114e69456ce (Apache-2.0, Copyright 2026 VGIF-Score Authors).

Source: code/evaluation/evaluate_video_qa_accuracy.py, lines 495-506 (normalize_answer), 647-685
(build_dependency_rounds) and 927-1057 (extract_dependency_ids, evaluate_dependency_expression,
evaluate_predictions). Copied without modification except for this header and the imports below (upstream imports
re, lru_cache and Any at module level). Kept only so the upstream tests run against the original logic;
UNFLAT uses the adapted, three-valued version in core/temporal_dependency.py. License: LICENSE-VGIF-Score.txt.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any


def normalize_answer(value: str | None) -> str:
    if not value:
        return "UNKNOWN"

    cleaned = value.strip().lower()
    cleaned = re.sub(r"[^a-z]", "", cleaned)
    if cleaned in {"yes", "y", "true"}:
        return "Yes"
    if cleaned in {"no", "n", "false"}:
        return "No"
    return "UNKNOWN"



def build_dependency_rounds(qa_pairs: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    qa_by_id = {
        qa["id"]: qa
        for qa in qa_pairs
        if isinstance(qa.get("id"), str)
    }
    visiting: set[str] = set()
    cache: dict[str, int] = {}

    def compute_level(qa_id: str) -> int:
        if qa_id in cache:
            return cache[qa_id]
        if qa_id in visiting:
            raise ValueError(f"Dependency cycle detected at {qa_id}")

        qa = qa_by_id.get(qa_id)
        if qa is None:
            return 0

        visiting.add(qa_id)
        dependency_ids = extract_dependency_ids(qa.get("dependency"))
        if not dependency_ids:
            level = 0
        else:
            level = max(compute_level(dep_id) for dep_id in dependency_ids) + 1
        visiting.remove(qa_id)
        cache[qa_id] = level
        return level

    grouped: dict[int, list[dict[str, Any]]] = {}
    for qa in qa_pairs:
        qa_id = qa.get("id")
        if not isinstance(qa_id, str):
            continue
        level = compute_level(qa_id)
        grouped.setdefault(level, []).append(qa)

    return [grouped[level] for level in sorted(grouped)]



def extract_dependency_ids(dependency: str | None) -> list[str]:
    if not dependency or dependency == "None":
        return []
    return re.findall(r"q\d+", dependency)


def evaluate_dependency_expression(
    dependency: str | None,
    is_question_correct: Any,
) -> tuple[bool, list[str]]:
    if not dependency or dependency == "None":
        return True, []

    tokens = re.findall(r"q\d+|AND|OR|\(|\)", dependency, flags=re.IGNORECASE)
    normalized_tokens = [token.upper() if token.upper() in {"AND", "OR", "(", ")"} else token for token in tokens]
    position = 0

    def parse_or() -> bool:
        nonlocal position
        value = parse_and()
        while position < len(normalized_tokens) and normalized_tokens[position] == "OR":
            position += 1
            rhs = parse_and()
            value = value or rhs
        return value

    def parse_and() -> bool:
        nonlocal position
        value = parse_primary()
        while position < len(normalized_tokens) and normalized_tokens[position] == "AND":
            position += 1
            rhs = parse_primary()
            value = value and rhs
        return value

    def parse_primary() -> bool:
        nonlocal position
        if position >= len(normalized_tokens):
            raise ValueError(f"依赖表达式不完整：{dependency}")

        token = normalized_tokens[position]
        if token == "(":
            position += 1
            value = parse_or()
            if position >= len(normalized_tokens) or normalized_tokens[position] != ")":
                raise ValueError(f"依赖表达式括号不匹配：{dependency}")
            position += 1
            return value
        if re.fullmatch(r"q\d+", token, flags=re.IGNORECASE):
            position += 1
            return bool(is_question_correct(token))
        raise ValueError(f"无法解析 dependency token: {token}")

    passed = parse_or()
    if position != len(normalized_tokens):
        raise ValueError(f"依赖表达式存在多余 token：{dependency}")

    failed_ids = [
        question_id
        for question_id in extract_dependency_ids(dependency)
        if not is_question_correct(question_id)
    ]
    return passed, failed_ids


def evaluate_predictions(
    qa_pairs: list[dict[str, Any]],
    model_answers: dict[str, dict[str, str]],
) -> tuple[list[dict[str, Any]], int, int, int]:
    evaluated: list[dict[str, Any]] = []
    qa_by_id: dict[str, dict[str, Any]] = {}

    for qa in qa_pairs:
        qa_id = qa.get("id")
        if not isinstance(qa_id, str):
            continue

        predicted = model_answers.get(qa_id, {})
        predicted_answer = predicted.get("answer", "UNKNOWN")
        expected_answer = normalize_answer(qa.get("expected_answer"))
        answer_match = predicted_answer == expected_answer

        row = {
            "id": qa_id,
            "question": qa.get("question"),
            "type": qa.get("type"),
            "dependency": qa.get("dependency"),
            "dependency_ids": extract_dependency_ids(qa.get("dependency")),
            "expected_answer": expected_answer,
            "predicted_answer": predicted_answer,
            "answer_match": answer_match,
            "dependency_passed": True,
            "dependency_failed_ids": [],
            "correct": False,
            "reason": predicted.get("reason", ""),
        }
        evaluated.append(row)
        qa_by_id[qa_id] = row

    @lru_cache(maxsize=None)
    def is_question_correct(question_id: str) -> bool:
        if question_id in visiting:
            raise ValueError(f"QA dependency cycle detected at {question_id}")
        row = qa_by_id.get(question_id)
        if row is None:
            return False

        visiting.add(question_id)
        try:
            dependency_passed, failed_ids = evaluate_dependency_expression(
                row["dependency"],
                is_question_correct,
            )
            row["dependency_passed"] = dependency_passed
            row["dependency_failed_ids"] = failed_ids
            row["correct"] = bool(row["answer_match"] and dependency_passed)
            return row["correct"]
        finally:
            visiting.remove(question_id)

    visiting: set[str] = set()
    for qa_id in qa_by_id:
        is_question_correct(qa_id)

    raw_correct_count = sum(1 for row in evaluated if row["answer_match"])
    correct_count = sum(1 for row in evaluated if row["correct"])
    dependency_blocked_count = sum(
        1 for row in evaluated if row["answer_match"] and not row["dependency_passed"]
    )
    return evaluated, raw_correct_count, correct_count, dependency_blocked_count

