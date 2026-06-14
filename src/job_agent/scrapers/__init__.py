"""
Scrapers sub-package.

Each module exposes a concrete scraper class that inherits from
BaseScraper and implements the `scrape(job_title) → list[JobListing]`
contract.
"""

from job_agent.scrapers.base import BaseScraper
from job_agent.scrapers.wellfound import WellfoundScraper

__all__ = ["BaseScraper", "WellfoundScraper"]
