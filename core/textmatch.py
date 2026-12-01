"""Exact matching of critical on-screen text: currency, numbers, percentages, URLs, word order (QUA-004,
CORE-032..034, TXT-001).

Critical facts are matched with their currency (symbol or ISO code), digits, percent signs, URL hosts and
the association between a quantity and the word it belongs to ("buy 2 get 1" != "buy 1 get 2").
Only case, Unicode compatibility forms (NFKC), surrounding whitespace and typographic punctuation variants
are normalised. Words are Unicode-aware: Cyrillic, accented and CJK text is compared, not stripped.
"""
from __future__ import annotations

import re
import unicodedata

CURRENCY = "$£€¥₹₽₩₺₴₦₱฿"
CODES = ("usd", "eur", "gbp", "jpy", "cny", "rmb", "inr", "rub", "krw", "try", "uah", "ngn", "php", "thb", "chf",
         "cad", "aud", "nzd", "sek", "nok", "dkk", "pln", "brl", "mxn", "zar", "sgd", "hkd", "aed")
# Unambiguous symbol <-> ISO code equivalences (CORE-034). "¥" (JPY or CNY) only equals itself.
SYMBOL_CODE = {"$": "USD", "£": "GBP", "€": "EUR", "₹": "INR", "₽": "RUB", "₩": "KRW", "₺": "TRY", "₴": "UAH",
               "₦": "NGN", "₱": "PHP", "฿": "THB"}
_TYPO = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " ", " ": " "}
_URL = re.compile(r"\b((?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s]*)?)", re.I)
_AMOUNT = r"(\d[\d,.\s]*\d|\d)"
_CODE_RX = "|".join(CODES)
_MONEY = re.compile(rf"([{re.escape(CURRENCY)}])\s?{_AMOUNT}(\s?[km]\b)?"
                    rf"|{_AMOUNT}\s?({_CODE_RX})\b"
                    rf"|\b({_CODE_RX})\s?{_AMOUNT}")
_NUM = re.compile(r"\d+(?:[.,]\d+)*(?:\s?%)?")
_WORD = re.compile(r"\w+", re.UNICODE)
_PAIR_TOKEN = re.compile(r"\d+(?:\.\d+)?%?|\w+", re.UNICODE)


def canon(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    for a, b in _TYPO.items():
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip().lower()


def tokens(s: str) -> set[str]:
    """Unicode word tokens (TXT-001)."""
    return {t for t in _WORD.findall(_group(canon(s))) if t.strip("_") and not t.isdigit()}


def _fold(w: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", w) if unicodedata.category(c) != "Mn")


def _digits(n: str) -> str:
    return re.sub(r"[,\s]", "", n)


def money(s: str) -> list[tuple[str, str]]:
    """[(currency, amount)]: currency as a symbol or upper-case ISO code, amount without separators."""
    out = []
    for m in _MONEY.finditer(canon(s)):
        if m.group(1):
            out.append((m.group(1), _digits(m.group(2)) + (m.group(3) or "").strip()))
        elif m.group(4):
            out.append((m.group(5).upper(), _digits(m.group(4))))
        else:
            out.append((m.group(6).upper(), _digits(m.group(7))))
    return out


def same_currency(a: str, b: str) -> bool:
    return a == b or SYMBOL_CODE.get(a, a) == SYMBOL_CODE.get(b, b)


def urls(s: str) -> list[str]:
    out = []
    for m in _URL.finditer(canon(s)):
        u = re.sub(r"^https?://", "", m.group(1)).rstrip("/.,")
        out.append(re.sub(r"^www\.", "", u))
    return out


def _group(text: str) -> str:
    """Join space/comma thousands groups ("1 990", "4,000") into one number before tokenising."""
    return re.sub(r"(?<=\d)[ ,](?=\d{3}\b)", "", text)


def numbers(s: str) -> list[str]:
    """Numbers with an attached percent sign kept: "50%" != "50" (CORE-033)."""
    return [_digits(n) for n in _NUM.findall(_group(canon(s)))]


def associations(s: str) -> list[tuple[str, str]]:
    """(preceding word, number) pairs, so the quantity stays bound to its word (CORE-032)."""
    text = _group(canon(s))
    text = re.sub(r"(\d)\s+%", r"\1%", text)
    out, prev = [], ""
    for t in _PAIR_TOKEN.findall(text):
        if t[0].isdigit():
            out.append((prev, t))
        else:
            prev = t
    return out


def critical_parts(s: str) -> dict:
    return {"money": money(s), "urls": urls(s), "numbers": numbers(s), "words": sorted(tokens(s)),
            "pairs": associations(s)}


def match(expected: str, observed: str) -> tuple[bool, list[str]]:
    """Does `observed` contain `expected` with every critical element intact? Returns (ok, defects).

    Money must match currency (symbol, or its unambiguous ISO code) and amount; URLs host+path; every
    number must appear with its percent sign; every (word, number) association must be preserved; every
    expected word must appear. Extra observed text is allowed (unexpected text is checked elsewhere)."""
    e, o = critical_parts(expected), critical_parts(observed)
    defects = []
    for cur, amt in e["money"]:
        if any(a == amt and same_currency(cur, c) for c, a in o["money"]):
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
        elif n.endswith("%") and n[:-1] in obs_nums:
            obs_nums.remove(n[:-1])
            defects.append(f"percent missing: expected {n}, observed {n[:-1]}")
        else:
            defects.append(f"number missing: {n}")
    obs_pairs = list(o["pairs"])
    for pair in e["pairs"]:
        if pair in obs_pairs:
            obs_pairs.remove(pair)
        elif pair[0] and any(p[1] == pair[1] or p[0] == pair[0] for p in o["pairs"]):
            # the number appears with another word, or the word with another number (a frame that simply
            # lacks the value is reported as "number missing", not as a changed association)
            defects.append(f"quantity association changed: expected '{pair[0]} {pair[1]}'")
    # words: diacritics are folded (OCR often drops accents); letters themselves must match
    missing = {w for w in e["words"] if _fold(w) not in {_fold(x) for x in o["words"]}}
    if missing:
        defects.append(f"words missing: {sorted(missing)}")
    return not defects, defects
