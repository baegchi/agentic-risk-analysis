"""LLM provider abstraction: OpenAI / Gemini / deterministic mock.

Mock mode (default) makes the whole pipeline + tests run without API keys.
Select via env: LLM_MODE=mock|live, LLM_PROVIDER=openai|gemini|mock.
"""
from __future__ import annotations

import os
from typing import Any


def llm_config() -> dict[str, str]:
    mode = os.getenv("LLM_MODE", "mock").strip().lower()
    provider = os.getenv("LLM_PROVIDER", "mock").strip().lower()
    has_openai = bool(os.getenv("OPENAI_API_KEY", "").strip())
    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip())
    if mode != "live" or provider == "mock" or (not has_openai and not has_gemini):
        return {"mode": "mock", "provider": "mock", "model": "mock-deterministic-v1"}
    if provider not in ("openai", "gemini"):
        provider = "openai" if has_openai else "gemini"
    model = os.getenv("LLM_MODEL", "").strip() or (
        "gpt-4o-mini" if provider == "openai" else "gemini-3.5-flash-lite"
    )
    return {"mode": "live", "provider": provider, "model": model}


def generate_structured_json(prompt: str) -> dict[str, Any] | None:
    """Try a live LLM call; return None on any failure so callers fall back to mock."""
    cfg = llm_config()
    if cfg["mode"] != "live":
        return None
    try:
        if cfg["provider"] == "openai":
            from openai import OpenAI

            client = OpenAI()
            resp = client.chat.completions.create(
                model=cfg["model"],
                messages=[
                    {"role": "system",
                     "content": "You are a bank risk analyst. Return ONLY valid JSON matching the requested schema. Copy numbers exactly."},
                    {"role": "user", "content": prompt},
                ],
                response_format={"type": "json_object"},
                temperature=0,
            )
            import json as _json

            return _json.loads(resp.choices[0].message.content or "{}")
        elif cfg["provider"] == "gemini":
            from google import genai as _genai

            client = _genai.Client(
                api_key=os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
            )
            resp = client.models.generate_content(
                model=cfg["model"],
                contents=prompt + "\n\nReturn ONLY valid JSON. Copy numbers exactly, no rounding changes.",
                config={"temperature": 0},
            )
            import json as _json
            import re as _re

            m = _re.search(r"\{.*\}", resp.text or "", _re.DOTALL)
            return _json.loads(m.group(0)) if m else None
    except Exception:  # noqa: BLE001 - any live-LLM failure returns None -> mock
        return None
    return None
