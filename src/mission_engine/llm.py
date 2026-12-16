"""One thin LLM wrapper. Switch provider with LLM_PROVIDER in .env - no code changes.

All providers are asked for JSON and the result is validated by the caller (Pydantic),
with one automatic retry that feeds the error back to the model.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Callable

DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-5-5",
    "azure": "",  # must be your deployment name
}


class LLM:
    def __init__(self, provider: str | None = None, model: str | None = None):
        self.provider = (provider or os.getenv("LLM_PROVIDER", "openai")).lower()
        if self.provider not in DEFAULT_MODELS:
            raise ValueError(f"Unknown LLM_PROVIDER '{self.provider}' (use openai | azure | anthropic)")
        self.model = model or os.getenv("LLM_MODEL") or DEFAULT_MODELS[self.provider]
        if not self.model:
            raise ValueError("Set LLM_MODEL (for azure this is your deployment name)")
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self._client: Any = None

    # -- bookkeeping ---------------------------------------------------------
    def stats(self) -> dict:
        return {"llm_calls": self.calls, "input_tokens": self.input_tokens, "output_tokens": self.output_tokens}

    # -- providers -----------------------------------------------------------
    def _get_client(self):
        if self._client is not None:
            return self._client
        if self.provider == "openai":
            from openai import OpenAI

            self._client = OpenAI()
        elif self.provider == "azure":
            from openai import AzureOpenAI

            self._client = AzureOpenAI(
                azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
                api_key=os.environ["AZURE_OPENAI_API_KEY"],
                api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
            )
        else:
            import anthropic

            self._client = anthropic.Anthropic()
        return self._client

    def complete(self, system: str, user: str) -> str:
        client = self._get_client()
        self.calls += 1
        if self.provider in ("openai", "azure"):
            resp = client.chat.completions.create(
                model=self.model,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            )
            if resp.usage:
                self.input_tokens += resp.usage.prompt_tokens
                self.output_tokens += resp.usage.completion_tokens
            return resp.choices[0].message.content or ""
        resp = client.messages.create(
            model=self.model,
            max_tokens=4096,
            temperature=0,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        self.input_tokens += resp.usage.input_tokens
        self.output_tokens += resp.usage.output_tokens
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")

    def complete_json(
        self, system: str, user: str, validate: Callable[[dict], Any] | None = None, retries: int = 1
    ) -> Any:
        """Ask for JSON; parse and (optionally) validate; retry once, telling the model what was wrong."""
        prompt = user
        last_err: Exception | None = None
        for _ in range(retries + 1):
            raw = self.complete(system, prompt)
            try:
                data = parse_json(raw)
                return validate(data) if validate else data
            except Exception as e:  # noqa: BLE001 - we feed any parse/validation error back
                last_err = e
                prompt = f"{user}\n\nYour previous answer was invalid: {e}\nReturn ONLY corrected JSON."
        raise ValueError(f"LLM did not return valid JSON: {last_err}")


def parse_json(text: str) -> dict:
    """Tolerant JSON parse: strips code fences and surrounding prose."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object found")
    return json.loads(text[start : end + 1])
