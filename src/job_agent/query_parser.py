"""
Natural language query parsing for Job Agent.

The parser intentionally uses deterministic rules instead of an LLM so CLI
usage stays offline, predictable, and testable.
"""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class ParsedQuery:
    """Structured search fields extracted from a user query."""

    original: str
    job_title: str
    location: str | None = None

    @property
    def search_label(self) -> str:
        """Human-friendly label for filenames and logs."""
        if self.location:
            return f"{self.job_title} in {self.location}"
        return self.job_title


_PREFIX_RE = re.compile(
    r"^(?:find|show|search|fetch|get|list|look\s+for|looking\s+for)\s+",
    re.IGNORECASE,
)
_ROLE_WORD_RE = re.compile(
    r"\b(?:jobs?|roles?|openings?|vacancies|positions?)\b",
    re.IGNORECASE,
)
_LOCATION_RE = re.compile(
    r"\b(?:in|at|near)\s+([a-zA-Z][a-zA-Z\s,./-]*)$",
    re.IGNORECASE,
)
_REMOTE_RE = re.compile(r"\b(?:remote|work\s+from\s+home|wfh)\b", re.IGNORECASE)

_COMMON_FIXES = {
    "prodcut": "product",
    "manger": "manager",
}

_ACRONYMS = {
    "pm": "Product Manager",
    "sde": "Software Development Engineer",
    "qa": "QA Engineer",
    "ui ux": "UI UX Designer",
    "ui/ux": "UI UX Designer",
}

_TITLE_REPLACEMENTS = {
    "Ai": "AI",
    "Ml": "ML",
    "Qa": "QA",
    "Ui": "UI",
    "Ux": "UX",
    "Sde": "SDE",
    "Api": "API",
    "Ios": "iOS",
    "Ceo": "CEO",
    "Cto": "CTO",
    "Cfo": "CFO",
    "Hr": "HR",
    "It": "IT",
    "Sql": "SQL",
    "Devops": "DevOps",
}


def parse_query(query: str) -> ParsedQuery:
    """Parse a freeform job query into role title and optional location.

    Examples:
        "Find product manager roles in Mumbai" -> Product Manager, Mumbai
        "Backend developer jobs in Bangalore" -> Backend Developer, Bangalore
        "Data Scientist remote" -> Data Scientist, Remote
        "PM roles in mumbai" -> Product Manager, Mumbai
    """
    original = query
    text = _clean_spaces(query)
    if not text:
        return ParsedQuery(original=original, job_title="")

    text = _apply_common_fixes(text)
    text = _PREFIX_RE.sub("", text).strip()

    location: str | None = None

    remote_match = _REMOTE_RE.search(text)
    if remote_match:
        location = "Remote"
        text = _REMOTE_RE.sub("", text).strip()

    location_match = _LOCATION_RE.search(text)
    if location_match:
        location = _format_location(location_match.group(1))
        text = text[: location_match.start()].strip()

    text = _ROLE_WORD_RE.sub("", text)
    text = re.sub(r"\b(?:for|as|a|an)\b", " ", text, flags=re.IGNORECASE)
    job_title = _format_job_title(text)

    return ParsedQuery(
        original=original,
        job_title=job_title,
        location=location,
    )


def slugify(value: str) -> str:
    """Convert a query part into a URL-safe slug."""
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _clean_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _apply_common_fixes(value: str) -> str:
    result = value
    for wrong, right in _COMMON_FIXES.items():
        result = re.sub(rf"\b{wrong}\b", right, result, flags=re.IGNORECASE)
    return result


def _format_location(value: str) -> str:
    value = _clean_spaces(value.strip(" ,./-"))
    if value.lower() == "remote":
        return "Remote"
    return value.title()


def _format_job_title(value: str) -> str:
    value = _clean_spaces(value.strip(" ,./-"))
    lower = value.lower()
    if lower in _ACRONYMS:
        return _ACRONYMS[lower]

    title = value.title()
    for old, new in _TITLE_REPLACEMENTS.items():
        title = re.sub(rf"\b{old}\b", new, title)
    title = title.replace(".Net", ".NET")
    return title
