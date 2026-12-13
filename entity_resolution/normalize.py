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
]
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
    text = _ascii_lower(name).replace("&", " and ").replace("f and v", " ")
    text = text.replace("(", " ").replace(")", " ")
    for phrase in STOP_PHRASES:
        text = text.replace(phrase, " ")
    tokens = [t for t in _NON_ALNUM.split(text) if t and t not in STOP_TOKENS]
    return " ".join(tokens)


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
