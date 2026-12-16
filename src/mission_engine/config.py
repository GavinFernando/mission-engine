"""Mission configuration: the single contract between the prose mission and the engine.

A mission is *data*, not code. Competitor intelligence and product intelligence are two
JSON files that validate against this same model and run through the same pipeline.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

FieldType = Literal["string", "number", "integer", "list", "date", "url"]


class FieldSpec(BaseModel):
    name: str
    type: FieldType = "string"
    description: str = ""
    required: bool = False


class Scope(BaseModel):
    """What counts as 'in scope' - not the whole internet."""

    languages: list[str] = Field(default_factory=lambda: ["en"])
    regions: list[str] = Field(default_factory=list)
    search_region: str | None = None  # e.g. "de-de"
    allowed_domains: list[str] = Field(default_factory=list)  # empty = any
    blocked_domains: list[str] = Field(
        default_factory=lambda: ["linkedin.com", "facebook.com", "instagram.com", "x.com", "twitter.com"]
    )


class Discovery(BaseModel):
    search_queries: list[str] = Field(default_factory=list)
    seed_urls: list[str] = Field(default_factory=list)
    results_per_query: int = 5


class Relevance(BaseModel):
    criteria: str = ""  # natural language; injected into the extraction prompt


class Matching(BaseModel):
    """How to find 'the same entity' across pages (duplicates, name variants)."""

    name_field: str
    url_field: str | None = None  # if set, the website's domain is the strongest identity key
    fuzzy_threshold: int = 88


class Limits(BaseModel):
    max_pages: int = 15
    max_llm_calls: int = 40
    max_chars_per_page: int = 12000
    request_delay_seconds: float = 1.0


class MissionConfig(BaseModel):
    name: str
    mission: str  # the prose mission
    entity_type: str  # e.g. "company", "product"
    scope: Scope = Field(default_factory=Scope)
    discovery: Discovery = Field(default_factory=Discovery)
    relevance: Relevance = Field(default_factory=Relevance)
    result_schema: list[FieldSpec]
    matching: Matching
    limits: Limits = Field(default_factory=Limits)

    @model_validator(mode="after")
    def _check_refs(self) -> "MissionConfig":
        names = {f.name for f in self.result_schema}
        if self.matching.name_field not in names:
            raise ValueError(f"matching.name_field '{self.matching.name_field}' is not in result_schema")
        if self.matching.url_field and self.matching.url_field not in names:
            raise ValueError(f"matching.url_field '{self.matching.url_field}' is not in result_schema")
        if len(names) != len(self.result_schema):
            raise ValueError("result_schema has duplicate field names")
        return self

    def field(self, name: str) -> FieldSpec:
        return next(f for f in self.result_schema if f.name == name)


def load_config(path: str | Path) -> MissionConfig:
    return MissionConfig.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))
