"""Name normalisation for mandi (market) entity resolution.

``normalize_market_name`` produces a comparison key: lowercase, punctuation removed, and
boilerplate tokens dropped (APMC, mandi, market yard, F&V ...). The stop-token list is meant
to grow as real data is profiled (docs/data_profile.md).

``market_id`` produces the durable canonical id. dbt's fallback id for markets that the ER step
has not seen yet uses the same formula (macro ``market_id`` in dbt/mandi/macros/helpers.sql),
so the two always agree.
"""

from __future__ import annotations

import re
import unicodedata

# Multi-word phrases first (removed before tokenising).
STOP_PHRASES = [
    "market yard",
    "sub yard",
    "sub market yard",
    "main market yard",
    "grain market",
    "vegetable market",
    "fruit market",
    "fruits and vegetables",
    "f and v",
    "f&v",
    "agricultural produce market committee",
    "krishi upaj mandi",
    "krishi utpanna bazar samiti",
    # Tamil Nadu farmers' markets: "Athur(Uzhavar Sandhai )". The shared suffix made unrelated
    # towns look alike (Athur vs Mettur scored 91), so it is compared as a qualifier instead.
    "uzhavar sandhai",
]

# Yard-type qualifiers. Two names that differ only in these are usually different yards in the
# same town (Sendhwa APMC vs Sendhwa(F&V) APMC), so such pairs go to human review instead of
# being merged automatically.
_QUALIFIERS = {
    "fruit_veg": re.compile(r"\bf\s*(?:&|and)\s*v\b|\bfruits?\b|\bvegetables?\b|\bveg\b"),
    "grain": re.compile(r"\bgrain\b|\banaj\b"),
    "uzhavar_sandhai": re.compile(r"\buzhavar\s+sandhai\b"),
    # a sub yard is a separate site of the same APMC: "Vankaner" vs "Vankaner(Sub yard)"
    "sub_yard": re.compile(r"\bsub[\s-]*(?:market\s+)?yard\b"),
}
# Numbering tokens ("Mannargudi I" vs "Mannargudi II", "Sector 21" vs "Sector 26").
_NUMERALS = re.compile(r"^(?:[0-9]+|i|ii|iii|iv|v|vi|vii|viii|ix|x)$")
STOP_TOKENS = {
    "apmc",
    "mandi",
    "market",
    "yard",
    "samiti",
    "committee",
    "fv",
    "veg",
    "grain",
    "new",  # "New Grain Market" style prefixes; revisit if it causes false merges
}

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def _ascii_lower(text: str) -> str:
    """Strip accents (like DuckDB ``strip_accents``) and lowercase. Other non-ASCII stays and
    is later turned into separators, matching the SQL ``market_id`` macro."""
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def normalize_market_name(name: str | None) -> str:
    if not name:
        return ""
    text = " ".join(_ascii_lower(name).replace("&", " and ").split()).replace("f and v", " ")
    text = text.replace("(", " ").replace(")", " ")
    for phrase in STOP_PHRASES:
        text = text.replace(phrase, " ")
    tokens = [t for t in _NON_ALNUM.split(text) if t and t not in STOP_TOKENS]
    return " ".join(tokens)


def market_qualifiers(name: str | None) -> frozenset[str]:
    """Yard-type qualifiers present in a raw name (fruit_veg, grain, uzhavar_sandhai, sub_yard)."""
    text = " ".join(_ascii_lower(name or "").replace("(", " ").replace(")", " ").split())
    return frozenset(q for q, pattern in _QUALIFIERS.items() if pattern.search(text))


def numeral_tokens(name: str | None) -> frozenset[str]:
    """Numbering tokens left after normalisation ("i", "ii", "21" ...)."""
    return frozenset(t for t in normalize_market_name(name).split() if _NUMERALS.match(t))


def slug(text: str | None) -> str:
    return _NON_ALNUM.sub("-", _ascii_lower(text or "").strip()).strip("-")


def market_id(state: str | None, district: str | None, market: str | None) -> str:
    """Durable id: ``<state>__<district>__<market>`` slugs (raw text, not normalised)."""
    return "__".join(slug(x) for x in (state, district, " ".join((market or "").split())))


def display_name(name: str) -> str:
    """Tidy display name for a canonical market: collapse spaces, title-case words."""
    return " ".join(w if w.isupper() and len(w) <= 4 else w.title() for w in name.split())


def has_boilerplate(name: str | None) -> bool:
    """True if normalisation removes anything beyond punctuation (APMC, F&V, market yard ...)."""
    plain = " ".join(t for t in _NON_ALNUM.split(_ascii_lower(name or "")) if t)
    return plain != normalize_market_name(name)
