"""
Abstract base class for all scrapers.

Every platform-specific scraper (Naukri, RemoteOK, Wellfound) must
subclass BaseScraper and implement the `scrape` method.
"""

from abc import ABC, abstractmethod
import logging

from job_agent.models import JobListing


class BaseScraper(ABC):
    """Contract that all platform scrapers must fulfil.

    Class Attributes:
        SOURCE: A lowercase string identifying the platform
                (must be one of config.VALID_SOURCES).

    Methods:
        scrape(job_title, location=None, limit=None) -> list[JobListing]
    """

    SOURCE: str = ""  # Override in subclass, e.g. "remoteok"

    def __init__(self) -> None:
        if not self.SOURCE:
            raise ValueError(
                f"{self.__class__.__name__} must define a non-empty SOURCE attribute."
            )
        self.logger = logging.getLogger(f"job_agent.scrapers.{self.SOURCE}")

    @abstractmethod
    def scrape(
        self,
        job_title: str,
        location: str | None = None,
        limit: int | None = None,
    ) -> list[JobListing]:
        """Scrape the platform for jobs matching `job_title`.

        Args:
            job_title: The role to search for (e.g. "Backend Developer").
            location: Optional city/region filter.
            limit: Optional maximum listings to return.

        Returns:
            A list of normalised JobListing objects.

        Raises:
            ScraperError: If the scraping process fails irrecoverably.
        """
        ...

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} source={self.SOURCE!r}>"


class ScraperError(Exception):
    """Raised when a scraper encounters an unrecoverable error."""

    def __init__(self, source: str, message: str) -> None:
        self.source = source
        super().__init__(f"[{source}] {message}")
