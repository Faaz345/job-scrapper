"""Optional LLM-backed search intent parsing."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
import re
from typing import Any

import httpx

from job_agent import config
from job_agent.query_parser import ParsedQuery, parse_query

logger = logging.getLogger(__name__)


class AIParserError(Exception):
    """Raised when AI intent parsing cannot complete."""


@dataclass(frozen=True)
class AIIntent:
    """Structured search intent returned by the AI parser."""

    parsed_query: ParsedQuery
    sources: set[str] = field(default_factory=set)
    limit: int | None = None
    expanded_terms: list[str] = field(default_factory=list)
    remote: bool = False
    confidence: float | None = None


_SYSTEM_PROMPT = """You convert natural-language job search requests into JSON.
Return only one JSON object. Do not include markdown.

Allowed sources: naukri, remoteok, wellfound.

Rules:
- job_title: concise canonical role title, title case, corrected for typos.
- location: city/country/region like Mumbai, India, Remote, Worldwide; null if not specified.
- remote: true only when user asks remote, work from home, worldwide, or location independent.
- sources: use explicit platforms if mentioned; use all three if user says all platforms/sites; null if not specified.
- limit: integer if user asks for a number of jobs; null if not specified.
- expanded_terms: 3-8 useful related search phrases, not random skills.

JSON schema:
{
  "job_title": "Frontend Engineer",
  "location": "India",
  "remote": false,
  "sources": ["naukri", "remoteok", "wellfound"],
  "limit": 300,
  "expanded_terms": ["Frontend Developer", "Front End Engineer", "React Developer"],
  "confidence": 0.9
}
"""


def parse_query_with_ai(query: str) -> AIIntent:
    """Parse a natural-language query through DeepSeek and validate locally."""
    if not config.DEEPSEEK_API_KEY:
        raise AIParserError("DEEPSEEK_API_KEY is required for --ai mode.")

    fallback = parse_query(query)
    data = _call_deepseek(query)
    return _intent_from_response(query, data, fallback)


def _call_deepseek(query: str) -> dict[str, Any]:
    url = config.DEEPSEEK_BASE_URL.rstrip("/") + "/chat/completions"
    payload = {
        "model": config.DEEPSEEK_MODEL,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": query},
        ],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    headers = {
        "Authorization": f"Bearer {config.DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
    }

    try:
        response = httpx.post(
            url,
            headers=headers,
            json=payload,
            timeout=config.REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise AIParserError(f"DeepSeek request failed: {exc}") from exc

    try:
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIParserError("DeepSeek response did not contain message content.") from exc

    return _load_json_content(content)


def _load_json_content(content: str) -> dict[str, Any]:
    content = (content or "").strip()
    if not content:
        raise AIParserError("DeepSeek returned empty content.")

    try:
        value = json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if not match:
            raise AIParserError("DeepSeek returned non-JSON content.")
        value = json.loads(match.group(0))

    if not isinstance(value, dict):
        raise AIParserError("DeepSeek JSON content must be an object.")
    return value


def _intent_from_response(
    original_query: str,
    data: dict[str, Any],
    fallback: ParsedQuery,
) -> AIIntent:
    job_title = _clean_string(data.get("job_title")) or fallback.job_title
    location = _clean_string(data.get("location")) or fallback.location

    if location and str(location).lower() in {"none", "null", "any"}:
        location = None
    if not location and bool(data.get("remote", False)):
        location = "Remote"

    if not job_title:
        raise AIParserError("DeepSeek did not identify a job title.")

    parsed = ParsedQuery(
        original=original_query,
        job_title=job_title,
        location=location,
    )

    return AIIntent(
        parsed_query=parsed,
        sources=_normalise_sources(data.get("sources")),
        limit=_normalise_limit(data.get("limit")),
        expanded_terms=_normalise_terms(data.get("expanded_terms")),
        remote=bool(data.get("remote", False)),
        confidence=_normalise_confidence(data.get("confidence")),
    )


def _clean_string(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalise_sources(value: Any) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        raw_sources = re.split(r"[,/ ]+", value)
    elif isinstance(value, list):
        raw_sources = [str(item) for item in value]
    else:
        return set()

    return {
        source.strip().lower()
        for source in raw_sources
        if source.strip().lower() in config.VALID_SOURCES
    }


def _normalise_limit(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        limit = int(value)
    except (TypeError, ValueError):
        return None
    return limit if limit > 0 else None


def _normalise_terms(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []

    terms: list[str] = []
    seen: set[str] = set()
    for item in value:
        term = str(item).strip()
        key = term.lower()
        if not term or key in seen:
            continue
        seen.add(key)
        terms.append(term)
    return terms[:8]


def _normalise_confidence(value: Any) -> float | None:
    if value is None:
        return None
    try:
        confidence = float(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, min(1.0, confidence))
