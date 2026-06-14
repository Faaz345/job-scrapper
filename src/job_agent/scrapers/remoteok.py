"""
RemoteOK scraper — fetches jobs from the public JSON API.

Endpoint: https://remoteok.com/api
Auth:     None required
Method:   Single GET returns all listings; we filter client-side.
"""

import logging
import re
import time
from difflib import get_close_matches

import httpx

from job_agent.models import JobListing
from job_agent.matching import meaningful_query_tokens, normalize_role_text, title_matches_role
from job_agent.scrapers.base import BaseScraper, ScraperError
from job_agent import config

logger = logging.getLogger(__name__)

_MOJIBAKE_MARKERS = (
    "Ã",
    "Â",
    "â",
    "Ù",
    "Ø",
    "\x80",
    "\x81",
    "\x82",
    "\x83",
    "\x84",
    "\x85",
    "\x86",
    "\x87",
    "\x88",
    "\x89",
    "\x8a",
    "\x8b",
    "\x8c",
    "\x8d",
    "\x8e",
    "\x8f",
    "\x90",
    "\x91",
    "\x92",
    "\x93",
    "\x94",
    "\x95",
    "\x96",
    "\x97",
    "\x98",
    "\x99",
    "\x9a",
    "\x9b",
    "\x9c",
    "\x9d",
    "\x9e",
    "\x9f",
)

# RemoteOK API base
_API_URL = "https://remoteok.com/api"
_BACKEND_API_URL = "https://remoteok.com/remote-backend-jobs.json"
_BASE_URL = "https://remoteok.com"

_CATEGORY_FEEDS: dict[str, tuple[str, ...]] = {
    "customer support": ("customer-support", "support"),
    "support": ("support", "customer-support"),
    "executive": ("exec",),
    "exec": ("exec",),
    "marketing": ("marketing",),
    "ops": ("ops", "operations"),
    "operations": ("operations", "ops"),
    "education": ("education", "teaching", "training"),
    "teaching": ("teaching", "education"),
    "training": ("training", "education"),
    "senior": ("senior",),
    "engineer": ("engineer", "engineering", "software"),
    "engineering": ("engineering", "engineer", "software"),
    "finance": ("finance", "financial", "accounting"),
    "financial": ("financial", "finance"),
    "non tech": ("non-tech",),
    "medical": ("medical", "healthcare", "biotech"),
    "healthcare": ("healthcare", "medical"),
    "sales": ("sales",),
    "full time": ("full-time",),
    "developer": ("engineer", "software"),
    "dev": ("dev", "engineer", "software"),
    "technical": ("technical",),
    "design": ("design", "designer"),
    "designer": ("designer", "design"),
    "sys admin": ("sys-admin", "admin"),
    "admin": ("admin", "sys-admin"),
    "recruiter": ("recruiter",),
    "hr": ("hr", "recruiter"),
    "excel": ("excel",),
    "content writing": ("content-writing", "content", "copywriting", "writer"),
    "content": ("content", "content-writing"),
    "writer": ("writer", "content-writing"),
    "copywriting": ("copywriting", "content-writing"),
    "video": ("video",),
    "manager": ("manager",),
    "virtual assistant": ("virtual-assistant", "assistant"),
    "assistant": ("assistant", "virtual-assistant"),
    "analyst": ("analyst", "analytics"),
    "analytics": ("analytics", "analyst"),
    "travel": ("travel",),
    "work from home": ("work-from-home",),
    "wfh": ("work-from-home",),
    "testing": ("testing", "quality-assurance"),
    "quality assurance": ("quality-assurance", "testing"),
    "qa": ("quality-assurance", "testing"),
    "ai": ("ai", "machine-learning"),
    "machine learning": ("machine-learning", "ai"),
    "ml": ("machine-learning", "ai"),
    "microsoft": ("microsoft",),
    "part time": ("part-time",),
    "legal": ("legal",),
    "consulting": ("consulting",),
    "cloud": ("cloud", "aws", "salesforce"),
    "coordinator": ("coordinator",),
    "golang": ("golang",),
    "go": ("golang",),
    "infosec": ("infosec", "security"),
    "security": ("security", "infosec"),
    "backend": ("backend",),
    "saas": ("saas",),
    "mobile": ("mobile",),
    "strategy": ("strategy",),
    "stats": ("stats", "math", "data-science"),
    "junior": ("junior",),
    "speech": ("speech",),
    "data entry": ("data-entry",),
    "lead": ("lead",),
    "telecommuting": ("telecommuting", "work-from-home"),
    "accounting": ("accounting", "finance"),
    "data science": ("data-science", "data", "analytics", "machine-learning"),
    "data scientist": ("data-science", "machine-learning", "data"),
    "data": ("data", "data-science", "analytics"),
    "other": ("other",),
    "python": ("python",),
    "game developer": ("game-developer",),
    "software": ("software", "engineer"),
    "social media": ("social-media", "content", "marketing"),
    "devops": ("devops", "sys-admin"),
    "api": ("api",),
    "seo": ("seo", "marketing"),
    "front": ("front-end",),
    "frontend": ("front-end",),
    "front end": ("front-end",),
    "react": ("react", "front-end", "javascript"),
    "biotech": ("biotech", "medical"),
    "payroll": ("payroll", "accounting", "hr"),
    "fullstack": ("full-stack", "software"),
    "full stack": ("full-stack", "software"),
    "ecommerce": ("ecommerce",),
    "product": ("product", "product-manager"),
    "product manager": ("product-manager", "product"),
    "business developer": ("bus-developer", "sales"),
    "bus developer": ("bus-developer", "sales"),
    "crypto": ("crypto",),
    "javascript": ("javascript",),
    "director": ("director",),
    "embedded": ("embedded",),
    "ads": ("ads", "marketing"),
    "architecture": ("architecture",),
    "operational": ("operational", "operations"),
    "robotics": ("robotics",),
    "salesforce": ("salesforce", "cloud"),
    "aws": ("aws", "cloud"),
    "supervisor": ("supervisor",),
    "math": ("math", "stats"),
    "data annotation": ("data-annotation", "data-entry"),
    "kubernetes": ("kubernetes", "devops"),
    "typescript": ("typescript", "javascript"),
    "photoshop": ("photoshop", "design"),
    "internship": ("internship", "junior"),
    "web developer": ("web-developer", "front-end", "software"),
}

_TECH_SKILL_SLUGS = {
    "ai",
    "api",
    "aws",
    "backend",
    "cloud",
    "data",
    "data-science",
    "devops",
    "embedded",
    "front-end",
    "full-stack",
    "golang",
    "infosec",
    "javascript",
    "kubernetes",
    "machine-learning",
    "python",
    "react",
    "robotics",
    "saas",
    "security",
    "software",
    "typescript",
    "web-developer",
}

_TITLE_REQUIRED_CATEGORY_SLUGS = {
    "backend",
    "front-end",
    "full-stack",
    "product-manager",
    "web-developer",
}

_TECH_ROLE_TERMS = (
    "architect",
    "backend",
    "data",
    "developer",
    "devops",
    "engineer",
    "engineering",
    "frontend",
    "full stack",
    "fullstack",
    "machine learning",
    "programmer",
    "scientist",
    "software",
    "technical",
    "web",
)

_DEVELOPER_TITLE_TERMS = (
    "architect",
    "developer",
    "devops",
    "engineer",
    "engineering",
    "programmer",
    "software",
)

_DEVELOPER_QUERY_TERMS = {
    "developer",
    "dev",
    "engineer",
    "engineering",
    "programmer",
    "sde",
    "software",
}

_LOCATION_ALIASES: dict[str, tuple[str, ...]] = {
    "worldwide": ("worldwide", "remote", "anywhere", "global"),
    "remote": ("remote", "worldwide", "anywhere", "global"),
    "work from home": ("remote", "work from home", "telecommuting"),
    "asia": ("asia", "india", "singapore", "japan", "thailand", "indonesia", "philippines", "vietnam", "china", "hong kong", "taiwan", "malaysia"),
    "europe": ("europe", "united kingdom", "germany", "netherlands", "france", "portugal", "spain", "poland", "sweden", "ukraine", "czechia"),
    "north america": ("north america", "united states", "canada", "usa", "us"),
    "latin america": ("latin america", "brazil", "mexico", "argentina", "chile", "colombia", "peru"),
    "middle east": ("middle east", "united arab emirates", "uae", "israel", "saudi arabia", "qatar", "kuwait"),
    "africa": ("africa", "south africa", "nigeria", "kenya", "egypt", "ghana"),
    "oceania": ("oceania", "australia", "new zealand"),
    "india": ("india", "mumbai", "bengaluru", "bangalore", "delhi", "ncr", "noida", "gurugram", "gurgaon", "hyderabad", "pune", "chennai", "kolkata", "ahmedabad"),
    "united states": ("united states", "usa", "us", "u.s.", "america"),
    "usa": ("united states", "usa", "us", "u.s.", "america"),
    "canada": ("canada",),
    "united kingdom": ("united kingdom", "uk", "england", "scotland", "wales", "northern ireland"),
    "uk": ("united kingdom", "uk", "england", "scotland", "wales"),
    "australia": ("australia",),
    "new zealand": ("new zealand",),
    "singapore": ("singapore",),
    "germany": ("germany",),
    "netherlands": ("netherlands",),
    "france": ("france",),
    "portugal": ("portugal",),
    "brazil": ("brazil",),
    "uae": ("united arab emirates", "uae", "dubai", "abu dhabi"),
    "united arab emirates": ("united arab emirates", "uae", "dubai", "abu dhabi"),
}
_BACKEND_TITLE_TERMS = [
    "backend",
    "back end",
    "software engineer",
    "software developer",
    "software development engineer",
    "platform engineer",
    "platform engineering",
    "infrastructure",
    "full stack",
    "fullstack",
    "python developer",
    "golang developer",
    "go developer",
    ".net developer",
    "java developer",
    "api engineer",
    "cloud engineer",
    "tooling engineer",
]
_BACKEND_EXCLUDE_TERMS = [
    "frontend",
    "front end",
    "mobile",
    "data engineer",
    "machine learning",
    "ai engineer",
]


class RemoteOKScraper(BaseScraper):
    """Scraper for RemoteOK using their public JSON API."""

    SOURCE = "remoteok"

    def scrape(
        self,
        job_title: str,
        location: str | None = None,
        limit: int | None = None,
    ) -> list[JobListing]:
        """Fetch all RemoteOK listings and filter by job_title.

        Args:
            job_title: Role to search for (e.g. "Backend Developer").

        Returns:
            List of JobListing objects whose position matches the title.

        Raises:
            ScraperError: On unrecoverable HTTP or parsing failures.
        """
        feed_urls, category_slugs = self._feed_urls_for_query(job_title)
        if feed_urls:
            raw_jobs = self._dedupe_jobs(self._fetch_many(feed_urls))
            if not raw_jobs:
                raw_jobs = self._fetch_api(_API_URL)
            if self._is_backend_query(job_title):
                filtered = self._filter_backend_jobs(raw_jobs)
            else:
                filtered = self._filter_jobs(raw_jobs, job_title, category_slugs)
            if not filtered:
                general_jobs = self._fetch_api(_API_URL)
                filtered = self._filter_jobs(general_jobs, job_title, category_slugs)
                raw_jobs = self._dedupe_jobs([*raw_jobs, *general_jobs])
        else:
            raw_jobs = self._dedupe_jobs(self._fetch_api(_API_URL))
            filtered = self._filter_jobs(raw_jobs, job_title, category_slugs)

        filtered = self._filter_by_location(filtered, location)
        if (
            limit is not None
            and len(filtered) < limit
            and self._should_fill_from_category(job_title, category_slugs)
        ):
            category_jobs = self._filter_by_location(raw_jobs, location)
            filtered = self._merge_category_backfill(filtered, category_jobs, limit)

        if limit is not None:
            filtered = filtered[:limit]
        listings = self._map_to_listings(filtered)

        logger.info(
            f"RemoteOK: found {len(listings)} jobs matching '{job_title}' "
            f"(out of {len(raw_jobs)} total)"
        )
        return listings

    # ── Private helpers ────────────────────────────────────────────

    def _fetch_api(self, url: str = _API_URL) -> list[dict]:
        """Call the RemoteOK API with retries and exponential backoff.

        Returns:
            A list of raw job dicts from the API (first element is
            a metadata/legal notice object and is skipped).
        """
        last_error: Exception | None = None

        for attempt in range(1, config.RETRY_ATTEMPTS + 1):
            try:
                response = httpx.get(
                    url,
                    headers={
                        "User-Agent": config.DEFAULT_USER_AGENT,
                        "Accept": "application/json",
                    },
                    timeout=config.REQUEST_TIMEOUT,
                    follow_redirects=True,
                )
                response.raise_for_status()

                data = response.json()

                # The API returns a JSON array. The first element is a
                # legal/metadata object (no "position" key) — skip it.
                if isinstance(data, list):
                    jobs = self._jobs_from_sequence(data)
                    if not jobs:
                        logger.debug(f"RemoteOK feed {url} returned 0 job entries")
                    return jobs

                if isinstance(data, dict):
                    jobs = self._jobs_from_dict(data)
                    if jobs:
                        return jobs

                logger.warning(f"RemoteOK API returned unexpected response from {url}")
                return []

            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                last_error = exc

                if status == 429 or status >= 500:
                    wait = config.RETRY_BACKOFF ** attempt
                    logger.warning(
                        f"RemoteOK API returned {status}, "
                        f"retrying in {wait:.1f}s (attempt {attempt}/{config.RETRY_ATTEMPTS})"
                    )
                    time.sleep(wait)
                    continue
                else:
                    # 4xx (other than 429) — don't retry
                    raise ScraperError(self.SOURCE, f"HTTP {status}: {exc}") from exc

            except (httpx.RequestError, ValueError) as exc:
                last_error = exc
                wait = config.RETRY_BACKOFF ** attempt
                logger.warning(
                    f"RemoteOK request failed: {exc}, "
                    f"retrying in {wait:.1f}s (attempt {attempt}/{config.RETRY_ATTEMPTS})"
                )
                time.sleep(wait)

        raise ScraperError(
            self.SOURCE,
            f"Failed after {config.RETRY_ATTEMPTS} attempts: {last_error}",
        )

    def _fetch_many(self, urls: list[str]) -> list[dict]:
        """Fetch and merge several RemoteOK JSON feeds."""
        merged: list[dict] = []
        seen: set[str] = set()

        for url in urls:
            try:
                feed_jobs = self._fetch_api(url)
            except ScraperError as exc:
                logger.warning("RemoteOK feed skipped: %s", exc)
                continue

            for job in feed_jobs:
                key = str(job.get("id") or job.get("slug") or job.get("url") or "")
                if not key:
                    key = f"{job.get('position', '')}|{job.get('company', '')}"
                if key in seen:
                    continue
                seen.add(key)
                merged.append(job)

        return merged

    def _feed_urls_for_query(self, job_title: str) -> tuple[list[str], set[str]]:
        """Return RemoteOK category feeds and resolved category slugs."""
        category_slugs = self._category_slugs_for_query(job_title)
        feeds = [f"remote-{slug}-jobs.json" for slug in category_slugs]

        if not feeds:
            slug = "-".join(normalize_role_text(job_title).split())
            if slug:
                feeds.append(f"remote-{slug}-jobs.json")

        urls: list[str] = []
        seen: set[str] = set()
        for path in feeds:
            url = f"{_BASE_URL}/{path}"
            if url not in seen:
                seen.add(url)
                urls.append(url)

        return urls, set(category_slugs)

    def _category_slugs_for_query(self, job_title: str) -> list[str]:
        """Resolve user wording and close misspellings to RemoteOK feed slugs."""
        query_norm = normalize_role_text(job_title)
        if not query_norm:
            return []

        matched_aliases: set[str] = set()
        alias_keys = list(_CATEGORY_FEEDS)

        for alias in alias_keys:
            if self._alias_in_query(alias, query_norm):
                matched_aliases.add(alias)

        for token in meaningful_query_tokens(query_norm):
            if token in _CATEGORY_FEEDS:
                matched_aliases.add(token)
                continue
            close = get_close_matches(token, alias_keys, n=1, cutoff=0.86)
            if close:
                matched_aliases.add(close[0])

        slugs: list[str] = []
        seen: set[str] = set()
        for alias in sorted(matched_aliases, key=len, reverse=True):
            for slug in _CATEGORY_FEEDS[alias]:
                if slug in seen:
                    continue
                seen.add(slug)
                slugs.append(slug)

        return slugs

    @staticmethod
    def _alias_in_query(alias: str, query_norm: str) -> bool:
        if " " in alias:
            return f" {alias} " in f" {query_norm} "
        return alias in set(query_norm.split())

    def _should_fill_from_category(self, job_title: str, category_slugs: set[str]) -> bool:
        """Whether to backfill from RemoteOK's category page ordering.

        For category-style queries, users expect the RemoteOK category page,
        even when some rows have broader titles. Role-specific searches still
        get strict matching unless they include a RemoteOK title-category slug.
        """
        if not category_slugs:
            return False

        query_tokens = set(meaningful_query_tokens(job_title))
        title_category_slugs = category_slugs & _TITLE_REQUIRED_CATEGORY_SLUGS
        if title_category_slugs:
            return True

        broad_allowed = {
            "admin",
            "analyst",
            "assistant",
            "consulting",
            "customer",
            "design",
            "designer",
            "education",
            "excel",
            "finance",
            "hr",
            "legal",
            "manager",
            "marketing",
            "medical",
            "operations",
            "ops",
            "recruiter",
            "sales",
            "support",
            "testing",
            "travel",
        }
        return bool(query_tokens & broad_allowed)

    def _merge_category_backfill(
        self,
        strict_jobs: list[dict],
        category_jobs: list[dict],
        limit: int,
    ) -> list[dict]:
        """Append category feed rows after strict matches until limit."""
        merged = self._dedupe_jobs(strict_jobs)
        seen = {
            self._raw_job_key(job)
            for job in merged
        }

        for job in category_jobs:
            if len(merged) >= limit:
                break
            key = self._raw_job_key(job)
            if key in seen:
                continue
            seen.add(key)
            merged.append(job)

        if len(merged) > len(strict_jobs):
            logger.info(
                "RemoteOK: category backfill added %s jobs",
                len(merged) - len(strict_jobs),
            )

        return merged

    def _filter_jobs(
        self,
        jobs: list[dict],
        job_title: str,
        category_slugs: set[str] | None = None,
    ) -> list[dict]:
        """Filter jobs by role match.

        The shared matcher understands common equivalents such as
        engineer/developer and frontend/front end while avoiding loose matches
        from noisy feed tags.
        """
        category_slugs = category_slugs or set()
        return [
            job for job in jobs
            if (
                title_matches_role(str(job.get("position") or ""), job_title)
                or self._matches_category_context(job, category_slugs, job_title)
            )
        ]

    def _matches_category_context(
        self,
        job: dict,
        category_slugs: set[str],
        job_title: str,
    ) -> bool:
        """Use exact RemoteOK tags only when the title looks compatible."""
        if not category_slugs:
            return False

        title = str(job.get("position") or "")
        title_norm = normalize_role_text(title)
        job_tags = {self._tag_slug(str(tag)) for tag in (job.get("tags") or [])}

        if "front-end" in category_slugs and "frontend" in title_norm:
            return True
        if "backend" in category_slugs and "backend" in title_norm:
            return True
        if "full-stack" in category_slugs and "fullstack" in title_norm:
            return True
        if "product-manager" in category_slugs and "product" in title_norm and "manager" in title_norm:
            return True
        if "web-developer" in category_slugs and "web" in title_norm and (
            "developer" in title_norm or "engineer" in title_norm
        ):
            return True

        if category_slugs & _TITLE_REQUIRED_CATEGORY_SLUGS:
            return False

        skill_slugs = category_slugs - _TITLE_REQUIRED_CATEGORY_SLUGS

        matching_skill_tags = skill_slugs & _TECH_SKILL_SLUGS & job_tags
        if matching_skill_tags and self._has_developer_intent(job_title):
            return any(term in title_norm for term in _DEVELOPER_TITLE_TERMS)
        if matching_skill_tags and any(term in title_norm for term in _TECH_ROLE_TERMS):
            return True

        return False

    @staticmethod
    def _has_developer_intent(job_title: str) -> bool:
        return bool(set(meaningful_query_tokens(job_title)) & _DEVELOPER_QUERY_TERMS)

    @staticmethod
    def _tag_slug(value: str) -> str:
        normalized = normalize_role_text(value).replace(" ", "-")
        aliases = {
            "frontend": "front-end",
            "fullstack": "full-stack",
            "quality-assurance": "quality-assurance",
        }
        return aliases.get(normalized, normalized)

    @staticmethod
    def _filter_by_location(jobs: list[dict], location: str | None) -> list[dict]:
        """Apply an optional RemoteOK location filter.

        RemoteOK is a remote-first platform. For city searches, keep jobs that
        explicitly match the city plus listings open to remote/worldwide
        applicants.
        """
        if not location:
            return jobs

        location_terms = RemoteOKScraper._location_terms(location)
        remote_terms = ("remote", "worldwide", "anywhere", "global")
        return [
            job for job in jobs
            if RemoteOKScraper._location_matches(job.get("location"), location_terms, remote_terms)
        ]

    @staticmethod
    def _location_matches(
        raw_location: str | None,
        location_terms: set[str],
        remote_terms: tuple[str, ...],
    ) -> bool:
        raw = (raw_location or "").strip()
        if not raw:
            return True

        normalized = normalize_role_text(raw)
        if not normalized:
            return False

        return (
            any(term in normalized for term in location_terms)
            or any(term in normalized for term in remote_terms)
        )

    @staticmethod
    def _location_terms(location: str) -> set[str]:
        location_norm = normalize_role_text(location)
        terms = {location_norm} if location_norm else set()

        for alias, alias_terms in _LOCATION_ALIASES.items():
            normalized_alias_terms = {normalize_role_text(term) for term in alias_terms}
            if location_norm == alias or location_norm in normalized_alias_terms:
                terms.update(normalized_alias_terms)
                terms.add(normalize_role_text(alias))

        if terms & {normalize_role_text(term) for term in _LOCATION_ALIASES["india"]}:
            terms.update({"india", "asia"})
        if terms & {"united states", "usa", "us", "america"}:
            terms.update({"united states", "usa", "us", "north america"})
        if terms & {"canada"}:
            terms.update({"canada", "north america"})

        return {term for term in terms if term}

    @staticmethod
    def _jobs_from_sequence(items: list) -> list[dict]:
        """Extract job dictionaries from a RemoteOK list response."""
        return [
            item for item in items
            if isinstance(item, dict) and "position" in item
        ]

    def _jobs_from_dict(self, data: dict) -> list[dict]:
        """Extract jobs from common dict response shapes."""
        for key in ("jobs", "data", "results"):
            value = data.get(key)
            if isinstance(value, list):
                jobs = self._jobs_from_sequence(value)
                if jobs:
                    return jobs
            if isinstance(value, dict):
                jobs = self._jobs_from_dict(value)
                if jobs:
                    return jobs

        return self._jobs_from_sequence(list(data.values()))

    @staticmethod
    def _dedupe_jobs(jobs: list[dict]) -> list[dict]:
        """Deduplicate raw RemoteOK jobs before applying limits."""
        deduped: list[dict] = []
        seen: set[str] = set()

        for job in jobs:
            key = RemoteOKScraper._raw_job_key(job)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(job)

        return deduped

    @staticmethod
    def _raw_job_key(job: dict) -> str:
        key = str(job.get("id") or job.get("url") or job.get("slug") or "").strip()
        if key:
            return key
        return "|".join([
            str(job.get("position") or "").strip().lower(),
            str(job.get("company") or "").strip().lower(),
        ])

    @staticmethod
    def _is_backend_query(job_title: str) -> bool:
        """RemoteOK exposes backend jobs through a tag feed."""
        return "backend" in normalize_role_text(job_title)

    def _filter_backend_jobs(self, jobs: list[dict]) -> list[dict]:
        """Filter RemoteOK's noisy backend tag feed to role-title matches."""
        matched = []
        for job in jobs:
            position = job.get("position", "").lower()
            include = any(term in position for term in _BACKEND_TITLE_TERMS)
            exclude = any(term in position for term in _BACKEND_EXCLUDE_TERMS) and not any(
                term in position
                for term in ("backend", "back end", "full stack", "fullstack")
            )

            if include and not exclude:
                matched.append(job)

        return matched

    def _map_to_listings(self, jobs: list[dict]) -> list[JobListing]:
        """Convert raw API dicts to normalised JobListing objects."""
        listings = []

        for job in jobs:
            try:
                listing = JobListing(
                    title=self._clean_text(job.get("position", "")),
                    company=self._clean_text(job.get("company", "")),
                    location=self._clean_text(job.get("location", "Remote")) or "Remote",
                    salary=self._extract_salary(job),
                    description=self._clean_description(job),
                    skills=self._clean_tags(job.get("tags") or []),
                    company_logo_url=self._clean_text(
                        job.get("company_logo")
                        or job.get("logo")
                        or job.get("logo_url")
                        or ""
                    ),
                    url=self._build_job_url(job),
                    source=self.SOURCE,
                    date_posted=self._clean_text(job.get("date", "")),
                )
                listings.append(listing)

            except Exception as exc:
                logger.debug(f"Skipping malformed RemoteOK entry: {exc}")
                continue

        return listings

    @staticmethod
    def _clean_tags(tags: object) -> str:
        if not isinstance(tags, list):
            return ""
        cleaned = [
            RemoteOKScraper._clean_text(tag)
            for tag in tags
            if RemoteOKScraper._clean_text(tag)
        ]
        return ", ".join(cleaned[:8])

    @staticmethod
    def _clean_description(job: dict) -> str:
        raw = str(
            job.get("description")
            or job.get("description_html")
            or job.get("text")
            or ""
        )
        text = re.sub(r"<[^>]+>", " ", raw)
        text = re.sub(r"\s+", " ", text).strip()
        return RemoteOKScraper._clean_text(text[:700])

    @staticmethod
    def _clean_text(value: object) -> str:
        """Strip text and repair common RemoteOK mojibake."""
        text = str(value or "").strip()
        if not text or not any(marker in text for marker in _MOJIBAKE_MARKERS):
            return text

        try:
            repaired = text.encode("latin1").decode("utf-8").strip()
        except (UnicodeEncodeError, UnicodeDecodeError):
            return text

        if RemoteOKScraper._mojibake_score(repaired) < RemoteOKScraper._mojibake_score(text):
            return repaired
        return text

    @staticmethod
    def _mojibake_score(text: str) -> int:
        return sum(text.count(marker) for marker in _MOJIBAKE_MARKERS)

    @staticmethod
    def _build_job_url(job: dict) -> str:
        """Return the canonical RemoteOK job URL.

        RemoteOK API exposes a slug plus canonical URLs under /remote-jobs/.
        Links built as /{slug} currently resolve to RemoteOK's 404 page.
        """
        for key in ("url", "apply_url"):
            value = str(job.get(key) or "").strip()
            if value.startswith("http"):
                return value.replace("https://remoteOK.com", _BASE_URL)
            if value.startswith("/"):
                return f"{_BASE_URL}{value}"

        slug = str(job.get("slug") or "").strip().lstrip("/")
        if slug:
            if slug.startswith("remote-jobs/"):
                return f"{_BASE_URL}/{slug}"
            return f"{_BASE_URL}/remote-jobs/{slug}"

        return _BASE_URL

    @staticmethod
    def _extract_salary(job: dict) -> str:
        """Build a salary string from the API's min/max fields."""
        salary_min = job.get("salary_min")
        salary_max = job.get("salary_max")

        if salary_min and salary_max:
            return f"${salary_min:,} – ${salary_max:,}"
        elif salary_min:
            return f"${salary_min:,}+"
        elif salary_max:
            return f"Up to ${salary_max:,}"
        return ""
