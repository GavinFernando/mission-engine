"""Step 1 - CONFIGURE: turn a prose mission into a validated MissionConfig."""
from __future__ import annotations

import json

from .config import MissionConfig
from .llm import LLM

SYSTEM = """You configure a web research engine. Convert the user's mission into a JSON configuration.
Rules:
- Output ONE JSON object that matches the provided JSON Schema exactly. No commentary.
- result_schema: the fields the user wants collected. Mark a field required only if the mission clearly needs it.
- discovery.search_queries: 4-8 concrete web search queries (use the target language/region when relevant).
- scope: set languages, regions, and search_region (e.g. "de-de") from the mission. Keep default blocked_domains.
- matching.name_field must be a field in result_schema; set url_field if entities have a website.
- relevance.criteria: one or two sentences saying what is in and out of scope.
- Do not invent facts about the world; configure the search, do not answer the mission."""


def configure_mission(prose: str, llm: LLM) -> MissionConfig:
    schema = json.dumps(MissionConfig.model_json_schema(), indent=1)
    user = f"JSON Schema:\n{schema}\n\nMission (prose):\n{prose.strip()}\n\nReturn the configuration JSON."
    return llm.complete_json(SYSTEM, user, validate=MissionConfig.model_validate)
