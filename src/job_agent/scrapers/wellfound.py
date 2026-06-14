"""
Wellfound scraper using Firecrawl-rendered markdown.

This module does not make any network calls until `scrape` is invoked. A
Firecrawl API key must be provided through FIRECRAWL_API_KEY or directly in
tests through a mocked client.
"""

from __future__ import annotations

import html
import logging
import re
import time
import warnings
from typing import Any

from job_agent import config
from job_agent.matching import title_matches_role
from job_agent.models import JobListing
from job_agent.query_parser import slugify
from job_agent.scrapers.base import BaseScraper, ScraperError

logger = logging.getLogger(__name__)

_BASE_URL = "https://wellfound.com"
_EMPTY_PAGE_TOLERANCE = 2
_WELLFOUND_JOBS_PER_PAGE_ESTIMATE = 10

_QUERY_VARIANTS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        ("frontend", "front end", "react"),
        (
            "Frontend Engineer",
            "Frontend Developer",
            "Front End Engineer",
            "React Developer",
            "Angular Developer",
            "Vue Developer",
            "UI Engineer",
            "Web Developer",
            "JavaScript Developer",
            "TypeScript Developer",
        ),
    ),
    (
        ("backend", "back end", "api"),
        ("Backend Engineer", "Backend Developer", "Software Engineer Backend", "API Engineer"),
    ),
    (
        ("fullstack", "full stack"),
        ("Full Stack Engineer", "Full Stack Developer", "Software Engineer Full Stack"),
    ),
    (
        ("software", "engineer", "developer", "sde"),
        ("Software Engineer", "Software Developer", "Full Stack Engineer", "Backend Engineer", "Frontend Engineer"),
    ),
    (
        ("data scientist", "data science", "machine learning", "ml", "ai"),
        ("Data Scientist", "Machine Learning Engineer", "AI Engineer", "Applied Scientist"),
    ),
    (
        ("data analyst", "analytics", "analyst"),
        ("Data Analyst", "Business Analyst", "Analytics Engineer"),
    ),
    (
        ("product manager", "product owner", "pm"),
        ("Product Manager", "Product Owner", "Technical Product Manager", "Associate Product Manager"),
    ),
    (
        ("operations", "ops", "operational"),
        ("Operations Executive", "Operations Manager", "Operations Analyst", "Business Operations"),
    ),
    (
        ("marketing", "seo", "social media", "ads"),
        ("Marketing Manager", "Digital Marketing", "SEO Specialist", "Social Media Manager"),
    ),
    (
        ("sales", "business developer", "bus developer"),
        ("Sales Executive", "Business Development", "Account Executive"),
    ),
)

class WellfoundScraper(BaseScraper):
    """Scraper for Wellfound startup jobs via Firecrawl."""

    SOURCE = "wellfound"

    def __init__(self, api_key: str | None = None, client: Any | None = None) -> None:
        super().__init__()
        self.api_key = api_key if api_key is not None else config.FIRECRAWL_API_KEY
        self._client = client

    def scrape(
        self,
        job_title: str,
        location: str | None = None,
        limit: int | None = None,
    ) -> list[JobListing]:
        """Extract Wellfound jobs for the requested role and optional location."""
        client = self._get_client()
        url = self._build_search_url(job_title, location)

        response = self._scrape_url(client, url)
        data = self._to_dict(response)
        markdown = data.get("markdown") or ""
        jobs = self._parse_response_jobs(response)
        jobs = self._filter_jobs(jobs, job_title, location)

        page_count = self._extract_page_count(markdown)
        max_pages = self._max_pages_to_try(page_count, limit)
        if limit is not None and len(jobs) < limit and max_pages > 1:
            jobs = self._collect_paginated_jobs(
                client=client,
                base_url=url,
                first_page_jobs=jobs,
                max_pages=max_pages,
                job_title=job_title,
                location=location,
                limit=limit,
            )

        if limit is not None and len(jobs) < limit:
            jobs = self._collect_variant_jobs(
                client=client,
                existing_jobs=jobs,
                job_title=job_title,
                location=location,
                limit=limit,
            )

        if limit is not None:
            jobs = jobs[:limit]
        listings = self._map_to_listings(jobs)
        logger.info(
            "Wellfound: found %s jobs for '%s'%s",
            len(listings),
            job_title,
            f" in {location}" if location else "",
        )
        return listings

    def _scrape_url(self, client: Any, url: str) -> Any:
        attempts = max(1, config.RETRY_ATTEMPTS)
        last_exc: Exception | None = None

        for attempt in range(1, attempts + 1):
            try:
                return client.scrape_url(
                    url,
                    formats=["markdown", "links"],
                    wait_for=5000,
                    timeout=60000,
                    proxy="auto",
                )
            except Exception as exc:
                last_exc = exc
                if attempt >= attempts:
                    break
                delay = config.RETRY_BACKOFF ** attempt
                logger.warning(
                    "Wellfound: Firecrawl attempt %s/%s failed for %s: %s",
                    attempt,
                    attempts,
                    url,
                    exc,
                )
                time.sleep(delay)

        raise ScraperError(self.SOURCE, f"Firecrawl request failed: {last_exc}") from last_exc

    def _collect_paginated_jobs(
        self,
        client: Any,
        base_url: str,
        first_page_jobs: list[dict],
        max_pages: int,
        job_title: str,
        location: str | None,
        limit: int,
    ) -> list[dict]:
        jobs = self._dedupe_jobs(first_page_jobs)
        empty_pages = 0

        for page in range(2, max_pages + 1):
            if len(jobs) >= limit:
                break

            page_url = self._with_page(base_url, page)
            try:
                response = self._scrape_url(client, page_url)
            except ScraperError as exc:
                logger.warning("Wellfound: page %s scrape skipped: %s", page, exc)
                continue

            page_jobs = self._parse_response_jobs(response)
            page_jobs = self._filter_jobs(page_jobs, job_title, location)
            combined = self._dedupe_jobs([*jobs, *page_jobs])
            if len(combined) == len(jobs):
                empty_pages += 1
                if empty_pages >= _EMPTY_PAGE_TOLERANCE:
                    logger.info("Wellfound: no new jobs on page %s, stopping", page)
                    break
                logger.info("Wellfound: no new jobs on page %s, checking next page", page)
                continue
            empty_pages = 0
            jobs = combined

        return jobs

    def _collect_variant_jobs(
        self,
        client: Any,
        existing_jobs: list[dict],
        job_title: str,
        location: str | None,
        limit: int,
    ) -> list[dict]:
        jobs = self._dedupe_jobs(existing_jobs)
        seen_urls = {self._build_search_url(job_title, location)}

        for variant in self._query_variants(job_title):
            if len(jobs) >= limit:
                break

            variant_url = self._build_search_url(variant, location)
            if variant_url in seen_urls:
                continue
            seen_urls.add(variant_url)

            try:
                response = self._scrape_url(client, variant_url)
            except ScraperError as exc:
                logger.warning("Wellfound: variant '%s' skipped: %s", variant, exc)
                continue

            data = self._to_dict(response)
            page_jobs = self._parse_response_jobs(response)
            page_jobs = self._filter_jobs(page_jobs, job_title, location)
            max_pages = self._max_pages_to_try(
                self._extract_page_count(data.get("markdown") or ""),
                limit - len(jobs),
            )

            if len(page_jobs) < limit - len(jobs) and max_pages > 1:
                page_jobs = self._collect_paginated_jobs(
                    client=client,
                    base_url=variant_url,
                    first_page_jobs=page_jobs,
                    max_pages=max_pages,
                    job_title=job_title,
                    location=location,
                    limit=limit - len(jobs),
                )

            combined = self._dedupe_jobs([*jobs, *page_jobs])
            if len(combined) > len(jobs):
                logger.info(
                    "Wellfound: variant '%s' added %s jobs",
                    variant,
                    len(combined) - len(jobs),
                )
            jobs = combined

        return jobs

    @staticmethod
    def _query_variants(job_title: str) -> list[str]:
        normalized = re.sub(r"\s+", " ", job_title.lower()).strip()
        variants: list[str] = []

        for triggers, candidates in _QUERY_VARIANTS:
            if any(trigger in normalized for trigger in triggers):
                variants.extend(candidates)

        if not variants:
            words = [word for word in re.findall(r"[a-z0-9]+", normalized) if len(word) > 2]
            if len(words) > 1:
                variants.extend([" ".join(words), words[0]])

        deduped: list[str] = []
        seen: set[str] = {normalized}
        for variant in variants:
            key = variant.lower()
            if key in seen:
                continue
            seen.add(key)
            deduped.append(variant)

        return deduped

    def _parse_response_jobs(self, response: Any) -> list[dict]:
        data = self._to_dict(response)
        jobs = self._parse_markdown_jobs(data.get("markdown") or "")
        if jobs:
            return jobs
        return self._extract_jobs(response)

    @staticmethod
    def _extract_page_count(markdown: str) -> int:
        match = re.search(r"\bPage\s+\d+\s+of\s+(\d+)\b", markdown, re.IGNORECASE)
        if not match:
            return 1
        return max(1, int(match.group(1)))

    @staticmethod
    def _max_pages_to_try(page_count: int, limit: int | None) -> int:
        """Return how many Wellfound pages to try for this scrape."""
        if limit is None:
            return page_count

        estimated_pages = max(1, -(-limit // _WELLFOUND_JOBS_PER_PAGE_ESTIMATE))
        if page_count > 1:
            return max(page_count, estimated_pages)
        return max(config.MAX_PAGES, estimated_pages)

    @staticmethod
    def _with_page(url: str, page: int) -> str:
        separator = "&" if "?" in url else "?"
        return f"{url}{separator}page={page}"

    @staticmethod
    def _dedupe_jobs(jobs: list[dict]) -> list[dict]:
        deduped: list[dict] = []
        seen: set[str] = set()

        for job in jobs:
            key = str(job.get("url") or "").strip()
            if not key:
                key = "|".join([
                    str(job.get("title") or "").strip().lower(),
                    str(job.get("company") or "").strip().lower(),
                ])
            if key in seen:
                continue
            seen.add(key)
            deduped.append(job)

        return deduped

    @staticmethod
    def _filter_jobs(
        jobs: list[dict],
        job_title: str,
        location: str | None = None,
    ) -> list[dict]:
        """Keep extracted rows aligned with the requested role."""
        return [
            job for job in jobs
            if title_matches_role(str(job.get("title") or ""), job_title)
        ]

    def _get_client(self):
        """Return a Firecrawl client, creating it lazily."""
        if self._client is not None:
            return self._client

        if not self.api_key:
            raise ScraperError(
                self.SOURCE,
                "FIRECRAWL_API_KEY is required for Wellfound. Add it to .env "
                "before running --sources wellfound.",
            )

        try:
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "ignore",
                    message='Field name "json".*',
                    category=UserWarning,
                )
                from firecrawl import V1FirecrawlApp
        except ImportError as exc:
            raise ScraperError(
                self.SOURCE,
                "firecrawl-py is not installed. Run `pip install -r requirements.txt`.",
            ) from exc

        self._client = V1FirecrawlApp(api_key=self.api_key)
        return self._client

    @staticmethod
    def _build_search_url(job_title: str, location: str | None = None) -> str:
        """Build a Wellfound role search URL."""
        url = f"{_BASE_URL}/role/l/{slugify(job_title)}"
        if location:
            url += f"/{slugify(location)}"
        return url

    def _parse_markdown_jobs(self, markdown: str) -> list[dict]:
        """Parse job cards from Firecrawl-rendered Wellfound markdown."""
        if not markdown:
            return []

        lines = [line.strip() for line in markdown.splitlines()]
        jobs: list[dict] = []
        company = ""
        index = 0

        while index < len(lines):
            line = lines[index]

            company_match = re.match(
                r"^\[\*\*(?P<company>.+?)\*\*\]\(https://wellfound\.com/company/[^)]*\)$",
                line,
            )
            if company_match:
                company = html.unescape(company_match.group("company")).strip()
                index += 1
                continue

            job_match = re.match(
                r"^\[(?P<title>[^\]]+)\]\((?P<url>https://wellfound\.com/jobs/[^)]*)\)",
                line,
            )
            if not job_match:
                index += 1
                continue

            title = html.unescape(job_match.group("title")).strip()
            url = job_match.group("url").strip()
            detail_lines: list[str] = []
            cursor = index + 1

            while cursor < len(lines):
                next_line = lines[cursor]
                if re.match(r"^\[\*\*.+?\*\*\]\(https://wellfound\.com/company/", next_line):
                    break
                if re.match(r"^\[[^\]]+\]\(https://wellfound\.com/jobs/", next_line):
                    break
                if next_line:
                    detail_lines.append(html.unescape(next_line))
                cursor += 1

            jobs.append({
                "title": title,
                "company": company,
                "location": self._extract_location(detail_lines),
                "salary": self._extract_salary_from_lines(detail_lines),
                "description": self._extract_description_from_lines(detail_lines),
                "url": url,
                "date_posted": self._extract_date_from_lines(detail_lines),
            })
            index = cursor

        return jobs

    @staticmethod
    def _extract_salary_from_lines(lines: list[str]) -> str:
        for line in lines:
            if WellfoundScraper._has_currency(line):
                return line.strip()
        return ""

    @staticmethod
    def _extract_date_from_lines(lines: list[str]) -> str:
        date_re = re.compile(
            r"^(?:today|yesterday|\d+\s*(?:day|days|week|weeks|month|months|year|years)\s+ago)$",
            re.IGNORECASE,
        )
        for line in lines:
            cleaned = line.replace("Save", "").replace("Apply", "").strip()
            if date_re.match(cleaned):
                return cleaned
        return ""

    @staticmethod
    def _extract_description_from_lines(lines: list[str]) -> str:
        cleaned: list[str] = []
        for line in lines:
            text = line.replace("Save", "").replace("Apply", "").strip()
            if not text:
                continue
            if WellfoundScraper._has_currency(text):
                continue
            if re.search(r"^(?:today|yesterday|\d+\s*(?:day|week|month|year)s?\s+ago)", text, re.IGNORECASE):
                continue
            cleaned.append(text)
        return " / ".join(cleaned[:4])

    @staticmethod
    def _extract_location(lines: list[str]) -> str:
        skip_re = re.compile(
            r"(full-time|contract|internship|founder|years?\s+of\s+exp|save|apply)",
            re.IGNORECASE,
        )
        date_re = re.compile(
            r"^(?:today|yesterday|\d+\s*(?:day|days|week|weeks|month|months|year|years)\s+ago)",
            re.IGNORECASE,
        )

        for line in lines:
            cleaned = line.strip()
            if not cleaned:
                continue
            if WellfoundScraper._has_currency(cleaned):
                continue
            if skip_re.search(cleaned) or date_re.search(cleaned):
                continue
            return cleaned
        return ""

    @staticmethod
    def _has_currency(text: str) -> bool:
        lowered = text.lower()
        return (
            "$" in text
            or "\u20b9" in text
            or "\u20ac" in text
            or "\u00a3" in text
            or "rs " in lowered
            or "inr" in lowered
        )

    def _extract_jobs(self, response: Any) -> list[dict]:
        """Pull the `jobs` array out of common Firecrawl response shapes."""
        data = self._to_dict(response)

        candidates: list[Any] = [
            data,
            data.get("extract") if isinstance(data, dict) else None,
            data.get("json") if isinstance(data, dict) else None,
            data.get("data") if isinstance(data, dict) else None,
        ]

        if isinstance(data.get("data"), dict):
            nested = data["data"]
            candidates.extend([
                nested.get("extract"),
                nested.get("json"),
                nested,
            ])

        for candidate in candidates:
            if isinstance(candidate, dict) and isinstance(candidate.get("jobs"), list):
                return [job for job in candidate["jobs"] if isinstance(job, dict)]
            if isinstance(candidate, list):
                return [job for job in candidate if isinstance(job, dict)]

        return []

    @staticmethod
    def _to_dict(response: Any) -> dict:
        if isinstance(response, dict):
            return response
        if hasattr(response, "model_dump"):
            return response.model_dump()
        if hasattr(response, "dict"):
            return response.dict()
        if hasattr(response, "__dict__"):
            return dict(vars(response))
        return {}

    def _map_to_listings(self, jobs: list[dict]) -> list[JobListing]:
        listings: list[JobListing] = []

        for job in jobs:
            title = str(job.get("title") or "").strip()
            company = str(job.get("company") or "").strip()
            url = self._normalise_url(str(
                job.get("url")
                or job.get("job_url")
                or job.get("link")
                or ""
            ).strip())

            if not title or not company or not url:
                continue

            listings.append(JobListing(
                title=title,
                company=company,
                location=str(job.get("location") or "").strip() or "Remote",
                salary=str(job.get("salary") or "").strip(),
                description=str(
                    job.get("description")
                    or job.get("summary")
                    or job.get("details")
                    or ""
                ).strip(),
                skills=str(job.get("skills") or job.get("tags") or "").strip(),
                company_logo_url=str(
                    job.get("company_logo_url")
                    or job.get("company_logo")
                    or job.get("logo")
                    or ""
                ).strip(),
                url=url,
                source=self.SOURCE,
                date_posted=str(
                    job.get("date_posted")
                    or job.get("posted_at")
                    or job.get("date")
                    or ""
                ).strip(),
            ))

        return listings

    @staticmethod
    def _normalise_url(url: str) -> str:
        if not url:
            return ""
        if url.startswith("http"):
            return url
        if url.startswith("/"):
            return f"{_BASE_URL}{url}"
        return f"{_BASE_URL}/{url.lstrip('/')}"
