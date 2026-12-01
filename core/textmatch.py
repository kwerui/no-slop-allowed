"""Exact matching of critical on-screen text: currency, numbers, URLs, brand words (fixes QUA-004).

textcheck.norm() strips symbols, so "$4,000" and "£4,000" compare equal. Critical facts must be matched
with their currency symbols, digits and URL hosts intact. Only case, surrounding whitespace and typographic
punctuation variants are normalised.
"""
from __future__ import annotations

import re
import unicodedata

CURRENCY = "$£€¥₹₽₩₺₴₦₱฿"
_TYPO = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " ", " ": " "}
_URL = re.compile(r"\b((?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s]*)?)", re.I)
_MONEY = re.compile(rf"([{re.escape(CURRENCY)}])\s?(\d[\d,.\s]*\d|\d)(\s?[kKmM]\b)?|"
                    rf"(\d[\d,.\s]*\d|\d)\s?(USD|EUR|GBP|JPY|INR|RUB|usd|eur|gbp)\b")
_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_WORD = re.compile(r"[a-z0-9]+")


def canon(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    for a, b in _TYPO.items():
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip().lower()


def tokens(s: str) -> set[str]:
    return set(_WORD.findall(canon(s)))


def _digits(n: str) -> str:
    return re.sub(r"[,\s]", "", n)


def money(s: str) -> list[tuple[str, str]]:
    """[(currency, amount)] with currency as a symbol or ISO code, amount without thousands separators."""
    out = []
    for m in _MONEY.finditer(canon(s)):
        if m.group(1):
            out.append((m.group(1), _digits(m.group(2)) + (m.group(3) or "").strip().lower()))
        else:
            out.append((m.group(5).upper(), _digits(m.group(4))))
    return out


def urls(s: str) -> list[str]:
    out = []
    for m in _URL.finditer(canon(s)):
        u = re.sub(r"^https?://", "", m.group(1)).rstrip("/.,")
        out.append(re.sub(r"^www\.", "", u))
    return out


def numbers(s: str) -> list[str]:
    return [_digits(n) for n in _NUM.findall(canon(s))]


def critical_parts(s: str) -> dict:
    return {"money": money(s), "urls": urls(s), "numbers": numbers(s), "words": sorted(tokens(s))}


def match(expected: str, observed: str) -> tuple[bool, list[str]]:
    """Does `observed` contain `expected` with every critical element intact? Returns (ok, defects).

    Money must match currency and amount; URLs must match host+path; every number must appear; every
    expected word must appear. Extra observed text is allowed (it is checked elsewhere)."""
    e, o = critical_parts(expected), critical_parts(observed)
    defects = []
    for cur, amt in e["money"]:
        if (cur, amt) in o["money"]:
            continue
        same_amt = [c for c, a in o["money"] if a == amt]
        defects.append(f"currency mismatch: expected {cur}{amt}, observed {same_amt[0]}{amt}" if same_amt
                       else f"amount missing: expected {cur}{amt}")
    for u in e["urls"]:
        if u not in o["urls"]:
            defects.append(f"url mismatch: expected {u}, observed {o['urls'] or 'none'}")
    obs_nums = list(o["numbers"])
    for n in e["numbers"]:
        if n in obs_nums:
            obs_nums.remove(n)
        else:
            defects.append(f"number missing: {n}")
    missing = set(e["words"]) - set(o["words"])
    if missing:
        defects.append(f"words missing: {sorted(missing)}")
    return not defects, defects
