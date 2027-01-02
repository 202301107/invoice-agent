"""Compares names and item descriptions that are written differently.

There is no list of known aliases, because real invoices do not come with one. The method is
general: compare word by word in any order, and accept abbreviations and small spelling mistakes.
"""

import re
from collections import Counter
from collections.abc import Sequence
from difflib import SequenceMatcher

CLEAR_SCORE = 70  # out of 100. The best candidate needs at least this,
CLEAR_LEAD = 15  # and must be this far ahead of the next one.

UNITS = set("mm cm m km in inch ft sqmm sqm ml l ltr g gm kg w kw v a amp x".split())
COMPANY_WORDS = set("private pvt limited ltd llp company co and".split())


def word_score(a: str, b: str) -> float:
    """1 for the same word, a little less for an abbreviation or a spelling mistake, else 0."""
    if a == b:
        return 1.0
    short, long = sorted((a, b), key=len)
    if short[0] == long[0]:
        rest = iter(long)
        if len(short) >= 2 and all(letter in rest for letter in short):
            return 0.9  # its letters appear in the same order: "hlmt" for "helmet"
        if len(short) == 2:
            return 0.5  # too short to tell, such as "Cu" for "copper"
    ratio = SequenceMatcher(None, a, b).ratio()
    return ratio if ratio >= 0.75 else 0.0


def words_score(a: list[str], b: list[str]) -> int:
    """How well two lists of words agree, from 0 to 100, in any order."""
    if not a or not b:
        return 0
    # Pair the most similar words first, and use each word once.
    pairs = sorted(
        ((word_score(x, y), i, j) for i, x in enumerate(a) for j, y in enumerate(b)), reverse=True
    )
    used_a, used_b, total = set(), set(), 0.0
    for score, i, j in pairs:
        if score and i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            total += score
    result = 2 * total / (len(a) + len(b))
    if len(used_a) < len(a) and len(used_b) < len(b):
        result /= 2  # each has a word the other lacks: a blue pen is not a black pen
    return round(100 * result)


def item_score(a: str, b: str) -> int:
    """Compare two item descriptions. Different sizes are always different items."""
    sizes_a, sizes_b = (Counter(float(n) for n in re.findall(r"\d+(?:\.\d+)?", t)) for t in (a, b))
    if sizes_a != sizes_b:
        return 0
    words_a, words_b = (
        [word for word in re.findall(r"[a-z]+", text.lower()) if word not in UNITS]
        for text in (a, b)
    )
    return words_score(words_a, words_b)


def name_score(a: str, b: str) -> int:
    """Compare two company names, without words such as "Private Limited"."""
    words_a, words_b = (
        [word for word in re.findall(r"[a-z]+", text.lower()) if word not in COMPANY_WORDS]
        for text in (a, b)
    )
    return words_score(words_a, words_b)


def clear_winner(scores: Sequence[int]) -> int | None:
    """The position of the best score, or None if it is low or another one is close to it."""
    if not scores:
        return None
    ranked = sorted(scores, reverse=True)
    second = ranked[1] if len(ranked) > 1 else 0
    if ranked[0] < CLEAR_SCORE or ranked[0] - second < CLEAR_LEAD:
        return None
    return scores.index(ranked[0])


def match_kind(a: str, b: str, score: int) -> str:
    """Say "exact" only when the text is the same apart from capitals and spaces.

    A high score is not enough: "Cap screw 6mm" scores 95 against "Clamp screw 6mm".
    """
    if "".join(a.lower().split()) == "".join(b.lower().split()):
        return "exact"
    return "similar" if score >= CLEAR_SCORE else "different"


def compare_numbers(a: str, b: str) -> str:
    """Say how two invoice numbers differ."""
    if a == b:
        return "identical"
    a, b = (re.sub(r"[^a-z0-9]", "", number.lower()) for number in (a, b))
    if a == b:
        return "same apart from spaces, punctuation or capitals"
    short, long = sorted((a, b), key=len)
    if len(long) - len(short) == 1 and any(
        long[:i] + long[i + 1 :] == short for i in range(len(long))
    ):
        return "one extra character"
    return "different"
