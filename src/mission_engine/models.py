from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SearchHit:
    url: str
    title: str = ""
    snippet: str = ""


@dataclass
class Page:
    url: str
    title: str
    text: str
