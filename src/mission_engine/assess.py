"""Step 4 - ASSESS: check every claimed value against the source text.

A field is 'verified' only if its evidence quote really appears in the fetched page.
This is the engine's main defence against hallucinated facts.
"""
from __future__ import annotations

import re

from rapidfuzz import fuzz

from .extract import RawRecord

_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-", " ": " "})


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.translate(_QUOTES)).strip().lower()


def evidence_in_text(evidence: str, text: str) -> bool:
    ev = _norm(evidence).strip(" .…")
    if len(ev) < 4:
        return False
    t = _norm(text)
    if ev in t:
        return True
    return fuzz.partial_ratio(ev, t) >= 95  # tolerate tiny whitespace/punctuation drift


def assess_record(rec: RawRecord) -> RawRecord:
    for cell in rec.fields.values():
        cell["verified"] = cell["value"] is not None and evidence_in_text(cell["evidence"], rec.page_text)
    return rec
