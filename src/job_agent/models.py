"""
Data models for Job Agent.

Defines the canonical JobListing dataclass that all scrapers
must produce. Fields align with the CSV schema in docs/context.md.
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone


@dataclass
class JobListing:
    """A single normalised job listing.

    Every scraper maps platform-specific fields into this structure
    before handing results to the orchestrator.

    Attributes:
        title:       Job title as listed on the platform.
        company:     Company / organisation name.
        location:    Job location or "Remote".
        salary:      Salary / compensation info; empty string if unavailable.
        description: Short job description or card summary; empty if unavailable.
        skills:      Comma-separated skills/tags; empty if unavailable.
        company_logo_url: Company logo URL when the source exposes one.
        url:         Direct link to the job posting.
        source:      Platform identifier — "naukri", "remoteok", or "wellfound".
        date_posted: ISO-format date when the job was posted; empty if unavailable.
        scraped_at:  ISO-format UTC timestamp when the agent collected this listing.
    """

    title: str
    company: str
    location: str
    url: str
    source: str
    salary: str = ""
    description: str = ""
    skills: str = ""
    company_logo_url: str = ""
    date_posted: str = ""
    scraped_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    # ── helpers ────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        """Return an ordered dict suitable for CSV writing."""
        return asdict(self)

    @property
    def dedup_key(self) -> tuple:
        """Key used for deduplication: (title_lower, company_lower, url)."""
        return (self.title.lower(), self.company.lower(), self.url)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, JobListing):
            return NotImplemented
        return self.dedup_key == other.dedup_key

    def __hash__(self) -> int:
        return hash(self.dedup_key)

    def __repr__(self) -> str:
        return (
            f"JobListing(title={self.title!r}, company={self.company!r}, "
            f"source={self.source!r})"
        )
