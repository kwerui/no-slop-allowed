"""Event-dependency logic adapted from VGIF-Score (PRIS-CV/VGIF-SCORE @ 86a76525, Apache-2.0).

The upstream functions are vendored verbatim in core/vendor/vgif_dependency.py:
build_dependency_rounds, extract_dependency_ids, evaluate_dependency_expression and evaluate_predictions. That
file also holds the attribution and the license. This module is UNFLAT's adaptation. Changes from upstream:

* **States.** Results use three Core states, PASS, FAIL and NOT_VERIFIED, instead of booleans. AND and OR follow
  Kleene logic:
  - FAIL AND anything = FAIL
  - PASS OR anything = PASS
  - every other undecided case stays NOT_VERIFIED.
  A missing observation is NOT_VERIFIED. Upstream reads it as a wrong answer.
* **Rejected input.** Everything below raises DependencyError. Upstream silently ignored or dropped these cases:
  - unknown dependency IDs (upstream evaluated them as False)
  - duplicate IDs (upstream kept the last one)
  - malformed expressions. The tokenizer accepts only IDs, AND, OR and parentheses, so stray characters fail
    (upstream used findall and skipped them)
  - dependency cycles, which upstream rejected only during evaluation
  - an item that depends on itself
* **IDs.** Any ``[A-Za-z][A-Za-z0-9_-]*`` other than the reserved words AND and OR, not only ``q\\d+``. Stage IDs
  such as ``s1`` or ``open_clasp`` are allowed.
* **Not copied:** aggregate scoring, answer normalisation and provider clients.

A dependency that passes says only that the required events were observed. It does not say they happened in the
right order. Chronological order is checked separately, from observed timestamps (core/temporal_events.py).
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

PASS, FAIL, NOT_VERIFIED = "PASS", "FAIL", "NOT_VERIFIED"
STATES = (PASS, FAIL, NOT_VERIFIED)
ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_TOKEN = re.compile(r"\s*(?:(\()|(\))|([A-Za-z][A-Za-z0-9_-]*))")
RESERVED = {"AND", "OR", "NONE"}


class DependencyError(ValueError):
    """Malformed dependency expression or graph (unknown/duplicate IDs, cycles, syntax)."""


def _and(a: str, b: str) -> str:
    return FAIL if FAIL in (a, b) else PASS if a == b == PASS else NOT_VERIFIED


def _or(a: str, b: str) -> str:
    return PASS if PASS in (a, b) else FAIL if a == b == FAIL else NOT_VERIFIED


def valid_id(value) -> bool:
    return isinstance(value, str) and bool(ID_RE.fullmatch(value)) and value.upper() not in RESERVED


def _empty(expr) -> bool:
    return expr is None or (isinstance(expr, str) and expr.strip() in ("", "None"))


def tokenize(expr: str) -> list[str]:
    """Strict tokenizer: every character must belong to a token or be whitespace."""
    if not isinstance(expr, str):
        raise DependencyError(f"dependency must be a string, got {type(expr).__name__}")
    tokens, pos, text = [], 0, expr.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise DependencyError(f"malformed dependency expression {expr!r} at offset {pos}")
        word = m.group(3)
        tokens.append("(" if m.group(1) else ")" if m.group(2) else
                      word.upper() if word.upper() in ("AND", "OR") else word)
        pos = m.end()
    return tokens


@dataclass(frozen=True)
class _Ref:
    id: str


@dataclass(frozen=True)
class _Op:
    op: str
    left: object
    right: object


def parse(expr: str):
    """Recursive-descent parse (OR < AND < primary), as upstream; returns an AST or None for an empty expression."""
    if _empty(expr):
        return None
    tokens, pos = tokenize(expr), 0
    if not tokens:
        return None

    def primary():
        nonlocal pos
        if pos >= len(tokens):
            raise DependencyError(f"incomplete dependency expression: {expr!r}")
        tok = tokens[pos]
        if tok == "(":
            pos += 1
            node = disjunction()
            if pos >= len(tokens) or tokens[pos] != ")":
                raise DependencyError(f"unbalanced parentheses in dependency expression: {expr!r}")
            pos += 1
            return node
        if tok in (")", "AND", "OR") or not valid_id(tok):
            raise DependencyError(f"unexpected token {tok!r} in dependency expression: {expr!r}")
        pos += 1
        return _Ref(tok)

    def conjunction():
        nonlocal pos
        node = primary()
        while pos < len(tokens) and tokens[pos] == "AND":
            pos += 1
            node = _Op("AND", node, primary())
        return node

    def disjunction():
        nonlocal pos
        node = conjunction()
        while pos < len(tokens) and tokens[pos] == "OR":
            pos += 1
            node = _Op("OR", node, conjunction())
        return node

    tree = disjunction()
    if pos != len(tokens):
        raise DependencyError(f"trailing tokens in dependency expression: {expr!r}")
    return tree


def extract_dependency_ids(expr) -> list[str]:
    """IDs referenced by an expression, first-occurrence order (validated, unlike upstream's regex scan)."""
    out: list[str] = []

    def walk(node):
        if isinstance(node, _Ref):
            if node.id not in out:
                out.append(node.id)
        elif isinstance(node, _Op):
            walk(node.left)
            walk(node.right)
    walk(parse(expr))
    return out


def evaluate_dependency_expression(expr, state_of: Callable[[str], str]) -> tuple[str, list[str], list[str]]:
    """Three-valued evaluation. Returns (state, failed_ids, unverified_ids) over the referenced IDs."""
    tree = parse(expr)
    if tree is None:
        return PASS, [], []

    def ev(node) -> str:
        if isinstance(node, _Ref):
            state = state_of(node.id)
            if state not in STATES:
                raise DependencyError(f"state for {node.id!r} must be one of {STATES}, got {state!r}")
            return state
        a, b = ev(node.left), ev(node.right)
        return _and(a, b) if node.op == "AND" else _or(a, b)

    state = ev(tree)
    ids = extract_dependency_ids(expr)
    return state, [i for i in ids if state_of(i) == FAIL], [i for i in ids if state_of(i) == NOT_VERIFIED]


def validate_graph(items: Iterable[Mapping], *, id_key: str = "id", dep_key: str = "depends_on") -> dict[str, list[str]]:
    """Reject duplicate/invalid IDs, malformed expressions, unknown references, self-reference and cycles.

    Returns {id: [dependency ids]} in input order."""
    items = list(items)
    deps: dict[str, list[str]] = {}
    for item in items:
        iid = item.get(id_key)
        if not valid_id(iid):
            raise DependencyError(f"invalid id {iid!r}")
        if iid in deps:
            raise DependencyError(f"duplicate id {iid!r}")
        deps[iid] = extract_dependency_ids(item.get(dep_key))
    for iid, refs in deps.items():
        unknown = [r for r in refs if r not in deps]
        if unknown:
            raise DependencyError(f"{iid!r} depends on unknown id(s) {unknown}")
        if iid in refs:
            raise DependencyError(f"{iid!r} depends on itself (dependency cycle)")
    _levels(deps)
    return deps


def _levels(deps: Mapping[str, list[str]]) -> dict[str, int]:
    visiting: set[str] = set()
    cache: dict[str, int] = {}

    def level(iid: str) -> int:
        if iid in cache:
            return cache[iid]
        if iid in visiting:
            raise DependencyError(f"dependency cycle detected at {iid!r}")
        visiting.add(iid)
        value = max((level(d) for d in deps[iid]), default=-1) + 1
        visiting.discard(iid)
        cache[iid] = value
        return value

    for iid in deps:
        level(iid)
    return cache


def build_dependency_rounds(items: Iterable[Mapping], *, id_key: str = "id", dep_key: str = "depends_on") -> list[list[Mapping]]:
    """Group items by dependency depth (upstream build_dependency_rounds), after strict validation."""
    items = list(items)
    levels = _levels(validate_graph(items, id_key=id_key, dep_key=dep_key))
    grouped: dict[int, list[Mapping]] = {}
    for item in items:
        grouped.setdefault(levels[item[id_key]], []).append(item)
    return [grouped[k] for k in sorted(grouped)]


def evaluate_predictions(items: Iterable[Mapping], observed: Mapping[str, str], *, id_key: str = "id",
                         dep_key: str = "depends_on") -> list[dict]:
    """Per-item effective state = own observation AND dependency state (upstream: answer_match AND dependency_passed).

    `observed` maps id -> PASS/FAIL/NOT_VERIFIED; a missing id is NOT_VERIFIED. Rows mirror upstream:
    observed (raw), dependency_state, dependency_failed_ids, dependency_unverified_ids, state (effective)."""
    items = list(items)
    validate_graph(items, id_key=id_key, dep_key=dep_key)
    for iid, state in observed.items():
        if state not in STATES:
            raise DependencyError(f"observed state for {iid!r} must be one of {STATES}, got {state!r}")
    rows = {item[id_key]: {"id": item[id_key], "dependency": item.get(dep_key) or "",
                           "dependency_ids": extract_dependency_ids(item.get(dep_key)),
                           "observed": observed.get(item[id_key], NOT_VERIFIED)} for item in items}
    done: dict[str, str] = {}

    def effective(iid: str) -> str:
        if iid in done:
            return done[iid]
        row = rows[iid]
        dep_state, failed, unverified = evaluate_dependency_expression(row["dependency"], effective)
        row.update(dependency_state=dep_state, dependency_failed_ids=failed, dependency_unverified_ids=unverified,
                   state=_and(row["observed"], dep_state))
        done[iid] = row["state"]
        return row["state"]

    for iid in rows:
        effective(iid)
    return [rows[item[id_key]] for item in items]
