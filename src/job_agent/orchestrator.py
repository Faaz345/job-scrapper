"""
Orchestrator for Job Agent.

Runs all (or selected) scrapers, collects results, deduplicates,
and returns a merged list of JobListing objects.
"""

import logging
from job_agent.models import JobListing
from job_agent.scrapers.base import BaseScraper, ScraperError

logger = logging.getLogger(__name__)


class Orchestrator:
    """Runs scrapers, merges results, and deduplicates."""

    def __init__(self, scrapers: list[BaseScraper]) -> None:
        self.scrapers = scrapers
        self.last_source_counts: dict[str, int] = {}
        self.last_source_limits: dict[str, int | None] = {}
        self.last_fetched_count: int = 0
        self.last_saved_count: int = 0

    def run(
        self,
        job_title: str,
        location: str | None = None,
        limit: int | None = None,
    ) -> list[JobListing]:
        """Execute all scrapers and return merged, deduplicated results.

        When a limit is provided it is divided as evenly as possible across
        all requested scrapers. For example, 300 jobs across 3 platforms gives
        each scraper a limit of 100. Any remainder is assigned one-by-one to
        earlier scrapers in the configured order. If some sources return less
        than their share, sources that filled their share are asked for the
        remaining shortfall.

        Args:
            job_title: The role to search for.
            location: Optional city/region filter.
            limit: Optional maximum unique jobs to return.

        Returns:
            Deduplicated list of JobListing objects from all scrapers.
        """
        source_jobs: dict[str, list[JobListing]] = {}
        self.last_source_counts = {}
        self.last_source_limits = {}
        self.last_fetched_count = 0
        self.last_saved_count = 0

        source_limits = self._allocate_limits(limit)
        self.last_source_limits = source_limits.copy()

        if limit is not None:
            allocation = ", ".join(
                f"{source}={source_limit}"
                for source, source_limit in source_limits.items()
            )
            logger.info(
                f"Limit {limit} jobs divided across {len(self.scrapers)} "
                f"sources: {allocation}"
            )

        for scraper in self.scrapers:
            source = scraper.SOURCE
            source_limit = source_limits.get(source)
            if source_limit == 0:
                logger.info(f"[{source}] Skipping because allocated limit is 0")
                self.last_source_counts[source] = 0
                source_jobs[source] = []
                continue

            jobs = self._scrape_source(
                scraper=scraper,
                job_title=job_title,
                location=location,
                source_limit=source_limit,
            )
            source_jobs[source] = jobs
            self.last_source_counts[source] = len(jobs)

        unique_jobs = self._deduplicate(self._flatten_source_jobs(source_jobs))

        if limit is not None and len(unique_jobs) < limit:
            unique_jobs = self._refill_shortfall(
                source_jobs=source_jobs,
                source_limits=source_limits,
                job_title=job_title,
                location=location,
                limit=limit,
                current_unique_jobs=unique_jobs,
            )

        all_jobs = self._flatten_source_jobs(source_jobs)
        self.last_fetched_count = len(all_jobs)

        # Deduplicate
        before = len(all_jobs)
        unique_jobs = self._deduplicate(all_jobs)
        dupes = before - len(unique_jobs)

        if dupes > 0:
            logger.info(f"Removed {dupes} duplicate listings")

        # Apply total limit after dedup
        if limit is not None:
            unique_jobs = unique_jobs[:limit]

        self.last_saved_count = len(unique_jobs)
        logger.info(f"Total unique jobs: {len(unique_jobs)}")
        return unique_jobs

    def _scrape_source(
        self,
        scraper: BaseScraper,
        job_title: str,
        location: str | None,
        source_limit: int | None,
        *,
        refill: bool = False,
    ) -> list[JobListing]:
        """Run a scraper and convert failures into an empty source result."""
        source = scraper.SOURCE

        try:
            location_suffix = f" in {location}" if location else ""
            limit_suffix = f" (limit: {source_limit})" if source_limit is not None else ""
            action = "Refilling" if refill else "Starting scrape"
            logger.info(
                f"[{source}] {action} for "
                f"'{job_title}{location_suffix}'{limit_suffix}..."
            )

            jobs = scraper.scrape(
                job_title,
                location=location,
                limit=source_limit,
            )
            logger.info(f"[{source}] Found {len(jobs)} jobs")
            return jobs

        except ScraperError as exc:
            logger.error(f"[{source}] Scraper error: {exc}")

        except Exception as exc:
            logger.error(f"[{source}] Unexpected error: {exc}")

        return []

    def _refill_shortfall(
        self,
        source_jobs: dict[str, list[JobListing]],
        source_limits: dict[str, int | None],
        job_title: str,
        location: str | None,
        limit: int,
        current_unique_jobs: list[JobListing],
    ) -> list[JobListing]:
        """Ask sources that filled their allocation to cover missing jobs."""
        eligible = self._refill_eligible_sources(source_jobs, source_limits)

        if not eligible:
            logger.info(
                "No source filled its allocation, so shortfall refill is not possible"
            )
            return current_unique_jobs

        unique_jobs = current_unique_jobs

        while len(unique_jobs) < limit and eligible:
            shortfall = limit - len(unique_jobs)
            allocation = self._allocate_shortfall(shortfall, eligible)
            logger.info(
                "Refilling shortfall of %s jobs using: %s",
                shortfall,
                ", ".join(f"{scraper.SOURCE}+{extra}" for scraper, extra in allocation),
            )

            progressed = False

            for scraper, extra in allocation:
                source = scraper.SOURCE
                current_source_limit = source_limits.get(source) or len(source_jobs[source])
                next_source_limit = current_source_limit + extra
                previous_unique_count = len(unique_jobs)

                jobs = self._scrape_source(
                    scraper=scraper,
                    job_title=job_title,
                    location=location,
                    source_limit=next_source_limit,
                    refill=True,
                )
                source_jobs[source] = jobs
                source_limits[source] = next_source_limit
                self.last_source_limits[source] = next_source_limit
                self.last_source_counts[source] = len(jobs)

                unique_jobs = self._deduplicate(self._flatten_source_jobs(source_jobs))
                if len(unique_jobs) > previous_unique_count:
                    progressed = True

            eligible = self._refill_eligible_sources(source_jobs, source_limits)

            if not progressed:
                logger.info("Shortfall refill stopped because no new unique jobs were added")
                break

        return unique_jobs

    def _refill_eligible_sources(
        self,
        source_jobs: dict[str, list[JobListing]],
        source_limits: dict[str, int | None],
    ) -> list[BaseScraper]:
        """Return sources that reached their current limit and may have more."""
        eligible: list[BaseScraper] = []

        for scraper in self.scrapers:
            source = scraper.SOURCE
            source_limit = source_limits.get(source)
            if source_limit is None or source_limit <= 0:
                continue
            if len(source_jobs.get(source, [])) >= source_limit:
                eligible.append(scraper)

        return eligible

    @staticmethod
    def _allocate_shortfall(
        shortfall: int,
        eligible: list[BaseScraper],
    ) -> list[tuple[BaseScraper, int]]:
        """Divide a missing job count over sources that can still fill."""
        count = len(eligible)
        if count == 0:
            return []

        base, remainder = divmod(shortfall, count)
        return [
            (scraper, base + (1 if index < remainder else 0))
            for index, scraper in enumerate(eligible)
            if base + (1 if index < remainder else 0) > 0
        ]

    def _allocate_limits(self, limit: int | None) -> dict[str, int | None]:
        """Return the per-source limit allocation for this run."""
        if limit is None:
            return {scraper.SOURCE: None for scraper in self.scrapers}

        count = len(self.scrapers)
        if count == 0:
            return {}

        base, remainder = divmod(limit, count)
        allocations: dict[str, int | None] = {}

        for index, scraper in enumerate(self.scrapers):
            allocations[scraper.SOURCE] = base + (1 if index < remainder else 0)

        return allocations

    @staticmethod
    def _flatten_source_jobs(
        source_jobs: dict[str, list[JobListing]],
    ) -> list[JobListing]:
        """Return all source results in scraper/source insertion order."""
        return [
            job
            for jobs in source_jobs.values()
            for job in jobs
        ]

    @staticmethod
    def _deduplicate(jobs: list[JobListing]) -> list[JobListing]:
        """Remove duplicates based on (title, company, url) key."""
        seen: set[tuple] = set()
        unique: list[JobListing] = []

        for job in jobs:
            key = job.dedup_key
            if key not in seen:
                seen.add(key)
                unique.append(job)

        return unique
