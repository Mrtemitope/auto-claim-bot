"""Async JSON client for the scoring model."""

from __future__ import annotations

import asyncio
import json
import re

import httpx
from loguru import logger

from .. import config


class ModelError(Exception):
    pass


class ModelUnavailable(Exception):
    """Configuration or billing problem: stop the whole run."""


def parse_json(text: str) -> dict:
    body = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    body = re.sub(r"^```\w*\s*|\s*```$", "", body)
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end < start:
        raise ModelError("reply contained no JSON object")
    try:
        data = json.loads(body[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ModelError(f"reply was invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ModelError("reply was not a JSON object")
    return data


class ScoringModel:
    def __init__(self, model: str | None = None):
        self.key = config.XAI_API_KEY.strip()
        if not self.key:
            raise ModelUnavailable("XAI_API_KEY is not set")
        self.model = model or config.XAI_MODEL.strip() or "grok-4.3"
        self.effort = config.SCORING_REASONING_EFFORT.strip()
        self.client = httpx.AsyncClient(timeout=300)
        self.gate = asyncio.Semaphore(max(1, config.SCORING_CONCURRENCY))
        self.json_mode = True

    async def close(self) -> None:
        await self.client.aclose()

    async def ask(self, system: str, user: str) -> dict:
        last = ""
        for attempt in range(5):
            body = {
                "model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "max_tokens": config.SCORING_MAX_TOKENS,
            }
            if self.json_mode:
                body["response_format"] = {"type": "json_object"}
            if self.effort:
                body["reasoning_effort"] = self.effort
            try:
                async with self.gate:
                    r = await self.client.post(
                        "https://api.x.ai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {self.key}"}, json=body,
                    )
            except httpx.HTTPError as exc:
                last = f"request failed: {exc}"
            else:
                if r.status_code == 200:
                    choice = (r.json().get("choices") or [{}])[0]
                    if choice.get("finish_reason") == "length":
                        raise ModelError("reply was cut off at the token limit")
                    return parse_json((choice.get("message") or {}).get("content") or "")
                last = f"xAI {r.status_code}: {r.text[:300]}"
                if r.status_code == 400 and self.effort and "reasoning" in r.text.lower():
                    logger.warning(f"{self.model} rejected reasoning_effort={self.effort}; continuing without it")
                    self.effort = ""
                    continue
                if r.status_code in (400, 422) and "response_format" in body and "response_format" in r.text:
                    self.json_mode = False
                    continue
                if r.status_code in (401, 402, 403, 404):
                    raise ModelUnavailable(last)
                if r.status_code != 429 and r.status_code < 500:
                    raise ModelError(last)
            await asyncio.sleep(min(60, 3 * 2 ** attempt))
        raise ModelUnavailable(last)
