"""Step 3a - EXTRACT: LLM turns page text into records that follow the mission's result schema.

Every field value must come with a verbatim evidence quote. No quote -> no value.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .config import FieldSpec, MissionConfig
from .llm import LLM
from .models import Page

SYSTEM = """You extract structured research data from ONE web page.
Rules:
- Only use information explicitly stated in the page text. Never guess or use outside knowledge.
- For every field give "value" and "evidence": a VERBATIM quote (max 200 chars) copied from the page that supports the value.
- If a field is not stated, set "value" to null and "evidence" to "".
- Return one record per distinct {entity_type} that the page gives real information about and that is relevant to the mission.
- If the page is not relevant, return {{"records": []}}.
- Output ONLY JSON: {{"records": [{{"fields": {{"<field_name>": {{"value": ..., "evidence": "..."}}}}}}]}}
- Types: string, number (plain number, no units), integer, list (JSON array of strings), date (ISO if possible), url."""


@dataclass
class RawRecord:
    source_url: str
    fields: dict[str, dict[str, Any]]  # name -> {"value":..., "evidence":..., "verified": bool}
    page_text: str = field(default="", repr=False)


def _schema_text(config: MissionConfig) -> str:
    lines = []
    for f in config.result_schema:
        req = "required" if f.required else "optional"
        lines.append(f'- {f.name} ({f.type}, {req}): {f.description}')
    return "\n".join(lines)


def build_prompt(config: MissionConfig, page: Page) -> tuple[str, str]:
    system = SYSTEM.format(entity_type=config.entity_type)
    text = page.text[: config.limits.max_chars_per_page]
    user = (
        f"Mission: {config.mission}\n"
        f"Relevance: {config.relevance.criteria}\n"
        f"Entity type: {config.entity_type}\n\n"
        f"Fields to extract:\n{_schema_text(config)}\n\n"
        f"Page URL: {page.url}\nPage title: {page.title}\n\n--- PAGE TEXT ---\n{text}\n--- END ---"
    )
    return system, user


_num = re.compile(r"-?\d[\d.,]*")


def coerce(value: Any, spec: FieldSpec) -> Any:
    if value is None or value == "":
        return None
    try:
        if spec.type in ("number", "integer"):
            if isinstance(value, (int, float)):
                n = float(value)
            else:
                s = _num.search(str(value))
                if not s:
                    return None
                raw = s.group(0)
                # "1.234,5" (de) vs "1,234.5" (en)
                if raw.count(",") and raw.count("."):
                    raw = raw.replace(".", "").replace(",", ".") if raw.rfind(",") > raw.rfind(".") else raw.replace(",", "")
                elif raw.count(",") == 1 and len(raw.split(",")[1]) != 3:
                    raw = raw.replace(",", ".")  # "45,2" -> 45.2
                elif raw.count(".") > 1 or (spec.type == "integer" and raw.count(".") == 1 and len(raw.split(".")[1]) == 3):
                    raw = raw.replace(".", "").replace(",", "")  # "1.200" / "1.200.000" -> thousands
                else:
                    raw = raw.replace(",", "")
                n = float(raw)
            return int(round(n)) if spec.type == "integer" else n
        if spec.type == "list":
            return [str(v).strip() for v in value] if isinstance(value, list) else [str(value).strip()]
        return str(value).strip()
    except (ValueError, TypeError):
        return None


def extract_records(config: MissionConfig, page: Page, llm: LLM) -> list[RawRecord]:
    system, user = build_prompt(config, page)
    data = llm.complete_json(system, user)
    out: list[RawRecord] = []
    for rec in data.get("records", []) or []:
        fields: dict[str, dict[str, Any]] = {}
        for spec in config.result_schema:
            cell = (rec.get("fields") or {}).get(spec.name) or {}
            value = coerce(cell.get("value") if isinstance(cell, dict) else cell, spec)
            evidence = (cell.get("evidence") or "") if isinstance(cell, dict) else ""
            fields[spec.name] = {"value": value, "evidence": evidence.strip(), "verified": False}
        out.append(RawRecord(source_url=page.url, fields=fields, page_text=page.text))
    return out
