"""FastAPI server for the Job Agent web app."""

from __future__ import annotations

from collections import Counter
import json
import random
import re
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from job_agent import config
from job_agent.ai_parser import AIParserError, parse_query_with_ai
from job_agent.csv_writer import write_csv
from job_agent.memory_store import UserMemory, get_memory_store
from job_agent.models import JobListing
from job_agent.orchestrator import Orchestrator
from job_agent.query_parser import ParsedQuery, parse_query


app = FastAPI(title="RoleRadar API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

memory_store = get_memory_store()


class MemoryPayload(BaseModel):
    email: str = ""
    display_name: str = ""
    target_roles: list[str] = Field(default_factory=list)
    preferred_locations: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    qualifications: list[str] = Field(default_factory=list)
    hobbies: list[str] = Field(default_factory=list)
    work_style: str = ""
    career_goals: str = ""
    notes: str = ""


class SearchPayload(BaseModel):
    query: str = ""
    user_id: str = "guest"
    limit: int = Field(default=100, ge=1, le=5000)
    sources: list[str] = Field(default_factory=lambda: ["naukri", "remoteok", "wellfound"])
    use_ai: bool = True
    save_csv: bool = True


class ChatPayload(BaseModel):
    user_id: str = "guest"
    message: str


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "ai": bool(config.DEEPSEEK_API_KEY),
        "sources": sorted(config.VALID_SOURCES),
    }


@app.get("/api/memory/{user_id}")
def get_memory(user_id: str) -> dict[str, Any]:
    memory = memory_store.get(user_id)
    if memory is None:
        memory = UserMemory(user_id=user_id, email=user_id if "@" in user_id else "")
    return memory.to_dict()


@app.put("/api/memory/{user_id}")
def save_memory(user_id: str, payload: MemoryPayload) -> dict[str, Any]:
    memory = UserMemory.from_dict({"user_id": user_id, **payload.model_dump()})
    return memory_store.save(memory).to_dict()


@app.post("/api/search")
def search_jobs(payload: SearchPayload) -> dict[str, Any]:
    memory = memory_store.get(payload.user_id)
    query = _query_from_payload(payload.query, memory)
    intent = _classify_intent(query)
    if intent["intent"] == "unsupported":
        return _unsupported_search_response(query, payload, intent["reply"])

    parseable_query = _normalise_search_prompt(query)
    parsed, ai_meta = _parse_query(parseable_query, payload.use_ai)
    parsed = _apply_memory_defaults(parsed, memory)
    sources = _normalise_sources(payload.sources)
    if not sources:
        raise HTTPException(status_code=400, detail="At least one valid source is required.")

    config.NAUKRI_HEADLESS = True
    scrapers = _build_scrapers(sources)
    if not scrapers:
        raise HTTPException(status_code=400, detail="No scrapers are available.")

    orchestrator = Orchestrator(scrapers)
    jobs = orchestrator.run(parsed.job_title, location=parsed.location, limit=payload.limit)
    ranked = _rank_jobs(jobs, memory, parsed)
    csv_path = ""
    if payload.save_csv and jobs:
        csv_path = str(write_csv(jobs, parsed.search_label))

    return {
        "query": query,
        "parsed": {
            "job_title": parsed.job_title,
            "location": parsed.location,
            "search_label": parsed.search_label,
        },
        "ai": ai_meta,
        "intent": intent,
        "requested_limit": payload.limit,
        "fetched_jobs": orchestrator.last_fetched_count,
        "saved_jobs": len(jobs),
        "source_counts": orchestrator.last_source_counts,
        "source_limits": orchestrator.last_source_limits,
        "csv_path": csv_path,
        "jobs": ranked,
        "career": _career_guidance(memory, parsed, ranked),
    }


@app.post("/api/chat")
def chat(payload: ChatPayload) -> dict[str, Any]:
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message is required.")

    memory = memory_store.get(payload.user_id)
    inferred = _infer_memory_from_message(message, memory, payload.user_id)
    if inferred:
        memory = memory_store.save(inferred)

    if _is_greeting(message):
        return {
            "reply": _random_greeting(memory),
            "intent": {"intent": "greeting"},
            "memory": memory.to_dict() if memory else None,
        }

    intent = _classify_intent(message)
    if intent["intent"] == "unsupported":
        return {
            "reply": intent["reply"],
            "intent": intent,
            "memory": memory.to_dict() if memory else None,
        }

    suggested_query = _suggested_job_query(message, memory, intent)
    if config.DEEPSEEK_API_KEY:
        try:
            return {
                "reply": _call_career_chat(message, memory, suggested_query),
                "intent": intent,
                "suggested_query": suggested_query,
                "memory": memory.to_dict() if memory else None,
            }
        except (httpx.HTTPError, KeyError, IndexError, TypeError):
            pass

    return {
        "reply": _fallback_chat(message, memory),
        "intent": intent,
        "suggested_query": suggested_query,
        "memory": memory.to_dict() if memory else None,
    }


def _query_from_payload(query: str, memory: UserMemory | None) -> str:
    text = query.strip()
    if text:
        return text

    if memory:
        role = memory.target_roles[0] if memory.target_roles else ""
        location = memory.preferred_locations[0] if memory.preferred_locations else ""
        if role and location:
            return f"{role} in {location}"
        if role:
            return role

    raise HTTPException(status_code=400, detail="Enter a query or save a target role in memory.")


def _unsupported_search_response(
    query: str,
    payload: SearchPayload,
    reply: str,
) -> dict[str, Any]:
    return {
        "query": query,
        "unsupported": True,
        "message": reply,
        "parsed": {
            "job_title": "",
            "location": None,
            "search_label": "Unsupported request",
        },
        "ai": {"enabled": bool(config.DEEPSEEK_API_KEY), "fallback": "intent_gate"},
        "intent": {"intent": "unsupported", "reply": reply},
        "requested_limit": payload.limit,
        "fetched_jobs": 0,
        "saved_jobs": 0,
        "source_counts": {},
        "source_limits": {},
        "csv_path": "",
        "jobs": [],
        "career": None,
    }


def _classify_intent(message: str) -> dict[str, str]:
    if config.DEEPSEEK_API_KEY:
        try:
            return _classify_intent_with_ai(message)
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError):
            pass
    return _classify_intent_locally(message)


def _classify_intent_with_ai(message: str) -> dict[str, str]:
    payload = {
        "model": config.DEEPSEEK_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Classify a user message for RoleRadar, a job search and career guidance web app. "
                    "Return only JSON. Allowed intent values: job_search, career_advice, profile_update, greeting, unsupported. "
                    "Use unsupported for requests to build/code/design websites/apps, write unrelated code, entertainment, school homework, "
                    "general facts, or anything not about jobs, careers, resumes, interviews, salary, skills, hiring, or user career memory. "
                    "For unsupported, write a short helpful reply that says RoleRadar is focused on job search/career support and suggests using "
                    "a coding assistant/IDE, a specialist service, or hiring the right professional for that task."
                ),
            },
            {"role": "user", "content": message},
        ],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    response = httpx.post(
        config.DEEPSEEK_BASE_URL.rstrip("/") + "/chat/completions",
        headers={
            "Authorization": f"Bearer {config.DEEPSEEK_API_KEY}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=config.REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    data = json.loads(content)
    intent = str(data.get("intent") or "unsupported").strip().lower()
    if intent not in {"job_search", "career_advice", "profile_update", "greeting", "unsupported"}:
        intent = "unsupported"
    reply = str(data.get("reply") or "").strip()
    if intent == "unsupported" and not reply:
        reply = _unsupported_reply()
    return {"intent": intent, "reply": reply}


def _classify_intent_locally(message: str) -> dict[str, str]:
    lowered = message.lower().strip()
    if _is_greeting(lowered):
        return {"intent": "greeting", "reply": ""}

    job_terms = {
        "job", "jobs", "role", "roles", "opening", "openings", "hiring", "career",
        "careers", "internship", "intern", "salary", "resume", "cv", "interview",
        "naukri", "remoteok", "wellfound", "work", "remote", "company", "companies",
        "qualification", "skills",
    }
    role_terms = {
        "engineer", "developer", "designer", "manager", "analyst", "scientist",
        "frontend", "backend", "fullstack", "react", "python", "java", "data",
        "sales", "marketing", "finance", "operations", "hr", "it", "support",
        "product", "qa", "devops",
    }
    unsupported_terms = {
        "code", "coding", "build", "create", "make", "design", "website", "web app",
        "app", "script", "debug", "bug", "homework", "essay", "recipe", "movie",
    }

    words = set(_tokenize(lowered))
    has_job_context = bool(words & job_terms or words & role_terms)
    has_unsupported_context = any(term in lowered for term in unsupported_terms)

    if has_unsupported_context and not has_job_context:
        return {"intent": "unsupported", "reply": _unsupported_reply()}
    if any(marker in lowered for marker in ["my name is", "my skills", "i know", "i have experience"]):
        return {"intent": "profile_update", "reply": ""}
    if has_job_context:
        return {"intent": "job_search", "reply": ""}
    return {"intent": "unsupported", "reply": _unsupported_reply()}


def _unsupported_reply() -> str:
    return (
        "RoleRadar is focused on job search, career guidance, resumes, interviews, and hiring research. "
        "I cannot build or debug that project here. For coding or website work, use a coding assistant/IDE, "
        "a web development service, or hire a developer. If you want jobs related to that work, I can search "
        "frontend, full-stack, or web developer roles."
    )


def _parse_query(query: str, use_ai: bool) -> tuple[ParsedQuery, dict[str, Any]]:
    if use_ai and config.DEEPSEEK_API_KEY:
        try:
            intent = parse_query_with_ai(query)
            return intent.parsed_query, {
                "enabled": True,
                "confidence": intent.confidence,
                "expanded_terms": intent.expanded_terms,
                "remote": intent.remote,
            }
        except AIParserError as exc:
            return parse_query(query), {
                "enabled": False,
                "error": str(exc),
                "fallback": "deterministic",
            }

    return parse_query(query), {
        "enabled": False,
        "fallback": "deterministic",
    }


def _normalise_search_prompt(query: str) -> str:
    text = query.strip()
    patterns = (
        r"^i\s*(?:am|'m)?\s*(?:searching|looking)\s+for\s+(?:an?\s+)?",
        r"^i\s+want\s+(?:to\s+)?(?:find|get|search\s+for|apply\s+for)\s+(?:an?\s+)?",
        r"^find\s+me\s+(?:an?\s+)?",
        r"^show\s+me\s+(?:an?\s+)?",
    )
    for pattern in patterns:
        text = re.sub(pattern, "", text, flags=re.IGNORECASE).strip()
    return text or query


def _apply_memory_defaults(parsed: ParsedQuery, memory: UserMemory | None) -> ParsedQuery:
    if parsed.location or not memory or not memory.preferred_locations:
        return parsed
    return ParsedQuery(
        original=parsed.original,
        job_title=parsed.job_title,
        location=memory.preferred_locations[0],
    )


def _build_scrapers(sources: list[str]) -> list:
    scrapers = []

    if "remoteok" in sources:
        from job_agent.scrapers.remoteok import RemoteOKScraper

        scrapers.append(RemoteOKScraper())

    if "naukri" in sources:
        from job_agent.scrapers.naukri import NaukriScraper

        scrapers.append(NaukriScraper())

    if "wellfound" in sources:
        from job_agent.scrapers.wellfound import WellfoundScraper

        scrapers.append(WellfoundScraper())

    return scrapers


def _normalise_sources(sources: list[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for source in sources:
        key = source.strip().lower()
        if key not in config.VALID_SOURCES or key in seen:
            continue
        seen.add(key)
        ordered.append(key)
    return ordered


def _rank_jobs(
    jobs: list[JobListing],
    memory: UserMemory | None,
    parsed: ParsedQuery,
) -> list[dict[str, Any]]:
    ranked: list[dict[str, Any]] = []
    memory_terms = _memory_terms(memory)
    role_terms = _tokenize(parsed.job_title)
    location_terms = _tokenize(parsed.location or "")

    for job in jobs:
        haystack = " ".join([
            job.title,
            job.company,
            job.location,
            job.salary,
            job.description,
            job.skills,
            job.source,
        ]).lower()
        score = 50
        reasons: list[str] = []

        role_hits = [term for term in role_terms if term in haystack]
        if role_hits:
            score += min(25, len(role_hits) * 8)
            reasons.append(f"Role match: {', '.join(role_hits[:3])}")

        memory_hits = [term for term in memory_terms if term in haystack]
        if memory_hits:
            score += min(20, len(memory_hits) * 5)
            reasons.append(f"Profile match: {', '.join(memory_hits[:3])}")

        if location_terms and any(term in job.location.lower() for term in location_terms):
            score += 10
            reasons.append("Preferred location")

        if "remote" in job.location.lower():
            score += 4
            reasons.append("Remote option")

        row = job.to_dict()
        row["match_score"] = min(score, 99)
        row["match_reasons"] = reasons[:3] or ["Relevant title"]
        row["company_logo_url"] = job.company_logo_url or _company_logo_url(job.company)
        row["detail"] = {
            "posted": job.date_posted or "Not listed by source",
            "location": job.location or "Remote",
            "salary": job.salary or "Not listed by source",
            "skills": job.skills or "Not listed by source",
            "description": job.description or _fallback_job_description(job),
            "qualification": _qualification_hint(memory),
            "source": job.source,
        }
        ranked.append(row)

    return sorted(ranked, key=lambda item: item["match_score"], reverse=True)


def _career_guidance(
    memory: UserMemory | None,
    parsed: ParsedQuery,
    jobs: list[dict[str, Any]],
) -> dict[str, Any]:
    source_counts = Counter(job["source"] for job in jobs)
    title_words = Counter(
        word
        for job in jobs[:80]
        for word in _tokenize(str(job.get("title", "")))
        if word not in {"engineer", "developer", "senior", "frontend", "front", "end"}
    )

    suggestions: list[str] = []
    if title_words:
        top_terms = ", ".join(word for word, _ in title_words.most_common(4))
        suggestions.append(f"Strengthen visible proof around {top_terms}.")
    if memory and memory.skills:
        suggestions.append(f"Lead applications with {', '.join(memory.skills[:3])}.")
    if parsed.location:
        suggestions.append(f"Keep one search track for {parsed.location} and one for remote roles.")
    if source_counts:
        best_source = source_counts.most_common(1)[0][0]
        suggestions.append(f"Prioritize {best_source} first for this search because it produced the most matches.")

    return {
        "headline": _career_headline(memory, parsed),
        "suggestions": suggestions[:4],
        "top_sources": dict(source_counts),
    }


def _career_headline(memory: UserMemory | None, parsed: ParsedQuery) -> str:
    name = memory.display_name if memory and memory.display_name else "Your profile"
    location = f" in {parsed.location}" if parsed.location else ""
    return f"{name} is aligned for {parsed.job_title}{location}"


def _memory_terms(memory: UserMemory | None) -> list[str]:
    if memory is None:
        return []
    raw_terms = [
        *memory.target_roles,
        *memory.skills,
        *memory.qualifications,
        *memory.hobbies,
        memory.work_style,
        memory.career_goals,
        memory.notes,
    ]
    terms: list[str] = []
    seen: set[str] = set()
    for value in raw_terms:
        for token in _tokenize(value):
            if len(token) < 3 or token in seen:
                continue
            seen.add(token)
            terms.append(token)
    return terms


def _company_logo_url(company: str) -> str:
    domain_match = re.search(
        r"\b([a-z0-9-]+\.(?:com|org|io|ai|co|in|net|dev))\b",
        company.lower(),
    )
    if domain_match:
        return f"https://www.google.com/s2/favicons?domain={domain_match.group(1)}&sz=64"

    return ""


def _qualification_hint(memory: UserMemory | None) -> str:
    if memory and memory.qualifications:
        return ", ".join(memory.qualifications[:2])
    return "Not listed by source"


def _fallback_job_description(job: JobListing) -> str:
    title = job.title or "This role"
    company = f" at {job.company}" if job.company else ""
    location = f" Location listed by the source: {job.location}." if job.location else ""
    salary = f" Salary listed by the source: {job.salary}." if job.salary else ""
    skills = f" Skills or tags: {job.skills}." if job.skills else ""
    source = f" Source: {job.source}." if job.source else ""
    return (
        f"{title}{company} is available from the scraped listing card."
        f"{location}{salary}{skills}{source}"
        " Open the original listing for the complete responsibilities and requirements."
    )


def _is_greeting(message: str) -> bool:
    return message.lower().strip(" .,!") in {
        "hi",
        "hello",
        "hey",
        "hii",
        "good morning",
        "good evening",
    }


def _random_greeting(memory: UserMemory | None) -> str:
    name = memory.display_name if memory and memory.display_name else "there"
    options = [
        f"Hi {name}, what type of jobs are you searching for today?",
        f"Hey {name}, tell me the role, location, and any salary or remote preference you care about.",
        f"Hi {name}. I can search roles, compare matches with your profile, and suggest a stronger career path. What should we look for?",
    ]
    return random.choice(options)


def _call_career_chat(message: str, memory: UserMemory | None, suggested_query: str) -> str:
    profile = memory.to_dict() if memory else {}
    payload = {
        "model": config.DEEPSEEK_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are RoleRadar, a natural career and job-search assistant. "
                    "Speak like a sharp hiring advisor, not a generic chatbot. "
                    "Help the user find roles, improve positioning, and decide next actions. "
                    "Prioritize the latest user message over saved memory when they differ. "
                    "Use saved memory only as supporting context for location, skills, and preferences. "
                    "Be concise, practical, and warm. Ask one useful follow-up when needed."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"User memory: {profile}\n"
                    f"Interpreted job-search query: {suggested_query or 'none'}\n\n"
                    f"Latest message: {message}"
                ),
            },
        ],
        "temperature": 0.6,
    }
    headers = {
        "Authorization": f"Bearer {config.DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
    }
    response = httpx.post(
        config.DEEPSEEK_BASE_URL.rstrip("/") + "/chat/completions",
        headers=headers,
        json=payload,
        timeout=config.REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"].strip()


def _fallback_chat(message: str, memory: UserMemory | None) -> str:
    intent = _classify_intent_locally(message)
    if intent["intent"] == "unsupported":
        return intent["reply"]

    role = memory.target_roles[0] if memory and memory.target_roles else "your next role"
    location = memory.preferred_locations[0] if memory and memory.preferred_locations else "your preferred location"
    if intent["intent"] == "job_search":
        suggested = _suggested_job_query(message, memory, intent)
        return f"That sounds like a job search. I can run: {suggested}. Adjust the location or limit if you want."
    if "salary" in message.lower():
        return f"For {role} in {location}, I would search with salary filters on and compare the highest-match jobs first."
    if "remote" in message.lower():
        return f"Good direction. I can keep a remote track and a {location} track so you do not miss strong matches."
    return f"I can help with that. Tell me the role, location, experience level, and whether remote or salary matters most."


def _infer_memory_from_message(
    message: str,
    memory: UserMemory | None,
    user_id: str,
) -> UserMemory | None:
    lowered = message.lower()
    if not any(marker in lowered for marker in ["my name is", "i am", "i'm", "i know", "my skills"]):
        return None

    base = memory or UserMemory(user_id=user_id)
    if "my name is" in lowered:
        name = re.split(r"my name is", message, flags=re.IGNORECASE, maxsplit=1)[1]
        base.display_name = name.split(".")[0].split(",")[0].strip()[:80]

    skills_match = re.search(r"(?:my skills are|i know)\s+(.+)", message, flags=re.IGNORECASE)
    if skills_match:
        skills = [
            item.strip()
            for item in re.split(r",| and ", skills_match.group(1))
            if item.strip()
        ]
        if skills:
            merged = list(dict.fromkeys([*base.skills, *skills]))
            base.skills = merged[:16]

    return base


def _suggested_job_query(
    message: str,
    memory: UserMemory | None,
    intent: dict[str, str],
) -> str:
    if intent.get("intent") not in {"job_search", "career_advice"}:
        return ""

    parsed = parse_query(_normalise_search_prompt(message))
    role = parsed.job_title
    if not role or role.lower() in {"i", "i am", "i want", "i searching"}:
        role = memory.target_roles[0] if memory and memory.target_roles else "IT"

    location = parsed.location
    if not location and memory and memory.preferred_locations:
        location = memory.preferred_locations[0]

    return f"{role} in {location}" if location else role


def _tokenize(text: str) -> list[str]:
    return [
        token.lower()
        for token in "".join(
            char if char.isalnum() or char in {"+", "#"} else " "
            for char in text
        ).split()
        if token
    ]
