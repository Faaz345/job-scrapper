"""
Naukri scraper — fetches jobs using Playwright browser automation.

Naukri is a JS-heavy SPA protected by Akamai CDN-level bot detection.
Only a headed (visible) Chromium browser with anti-detection flags
can reliably load the page. This scraper:

  1. Launches headed Chromium with webdriver detection disabled
  2. Navigates to the Naukri search results page
  3. Waits for job cards to render
  4. Extracts job data from the live DOM
  5. Handles pagination up to MAX_PAGES
"""

import time
import logging

from playwright.sync_api import sync_playwright, Browser, BrowserContext, Page, Error as PlaywrightError

from job_agent.models import JobListing
from job_agent.query_parser import slugify
from job_agent.scrapers.base import BaseScraper, ScraperError
from job_agent import config

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────

_BASE_URL = "https://www.naukri.com"

# Selector for the job card wrapper (each has a data-job-id)
_CARD_SELECTOR = ".srp-jobtuple-wrapper"

# Time to wait for the page to fully render (ms)
_RENDER_WAIT_MS = 8000

# Naukri search pages usually render about 20 job cards.
_JOBS_PER_PAGE = 20


class NaukriScraper(BaseScraper):
    """Scraper for Naukri.com using Playwright browser automation.

    Launches a headed Chromium instance with anti-detection flags
    to bypass Akamai's CDN-level bot protection, then extracts
    job listings from the rendered DOM.
    """

    SOURCE = "naukri"

    def __init__(self, headless: bool | None = None):
        super().__init__()
        self.headless = config.NAUKRI_HEADLESS if headless is None else headless

    def scrape(
        self,
        job_title: str,
        location: str | None = None,
        limit: int | None = None,
    ) -> list[JobListing]:
        """Scrape Naukri for jobs matching job_title.

        Args:
            job_title: Role to search for (e.g. "Backend Developer").
            location:  Optional city filter (e.g. "Mumbai").
            limit:     Max jobs to return. Dynamically increases page count
                       beyond MAX_PAGES if needed (~20 jobs per page).

        Returns:
            List of JobListing objects from Naukri.

        Raises:
            ScraperError: When the page cannot be loaded or parsed.
        """
        all_listings: list[JobListing] = []
        seen_keys: set[str] = set()

        if limit is not None:
            pages_needed = -(-limit // _JOBS_PER_PAGE)
            max_pages = max(config.MAX_PAGES, pages_needed * 2)
        else:
            max_pages = config.MAX_PAGES

        logger.info(
            "Naukri: will scrape up to %s pages to collect %s jobs",
            max_pages,
            limit if limit is not None else "available",
        )

        with sync_playwright() as pw:
            browser, context = self._launch_browser(pw)

            try:
                page = context.new_page()
                self._apply_stealth(page)

                for page_num in range(1, max_pages + 1):
                    logger.info(f"Naukri: scraping page {page_num}/{max_pages} for '{job_title}'")

                    url = self._build_search_url(job_title, page_num, location)
                    listings = self._scrape_page(page, url, page_num)

                    if not listings:
                        logger.info(f"Naukri: no results on page {page_num}, stopping")
                        break

                    new_listings = self._new_unique_listings(listings, seen_keys)
                    if not new_listings:
                        logger.info(
                            "Naukri: page %s had no new unique jobs, stopping",
                            page_num,
                        )
                        break

                    if limit is not None:
                        remaining = limit - len(all_listings)
                        new_listings = new_listings[:remaining]

                    all_listings.extend(new_listings)

                    if limit is not None and len(all_listings) >= limit:
                        logger.info(f"Naukri: reached requested limit of {limit} jobs")
                        break

                    # Polite delay between pages
                    if page_num < max_pages:
                        time.sleep(config.PAGE_DELAY)

            finally:
                browser.close()

        logger.info(f"Naukri: found {len(all_listings)} total jobs for '{job_title}'")
        return all_listings

    # ── Browser setup ──────────────────────────────────────────────

    def _new_unique_listings(
        self,
        listings: list[JobListing],
        seen_keys: set[str],
    ) -> list[JobListing]:
        """Return only listings not seen on earlier Naukri pages."""
        unique: list[JobListing] = []

        for listing in listings:
            key = self._listing_key(listing)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            unique.append(listing)

        return unique

    @staticmethod
    def _listing_key(listing: JobListing) -> str:
        if listing.url:
            return listing.url.strip().lower()
        return "|".join([
            listing.title.strip().lower(),
            listing.company.strip().lower(),
            listing.location.strip().lower(),
        ])

    def _launch_browser(self, pw) -> tuple[Browser, BrowserContext]:
        """Launch Chromium/Chrome with anti-detection flags."""
        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
        ]

        if self.headless:
            try:
                browser = pw.chromium.launch(
                    channel="chrome",
                    headless=True,
                    args=launch_args,
                )
            except PlaywrightError:
                logger.warning(
                    "Installed Google Chrome was not available; falling back "
                    "to bundled Chromium headless mode, which Naukri may block."
                )
                browser = pw.chromium.launch(
                    headless=True,
                    args=launch_args,
                )
        else:
            browser = pw.chromium.launch(
                headless=False,
                args=launch_args,
            )
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1366, "height": 768},
            locale="en-IN",
            timezone_id="Asia/Kolkata",
        )
        return browser, context

    @staticmethod
    def _apply_stealth(page: Page) -> None:
        """Inject scripts to hide automation markers."""
        page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3] });
            Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en', 'hi'] });
            window.chrome = { runtime: {} };
        """)

    # ── URL construction ───────────────────────────────────────────

    @staticmethod
    def _build_search_url(job_title: str, page: int, location: str | None = None) -> str:
        """Build Naukri search URL.

        Pattern: /backend-developer-jobs or /backend-developer-jobs-in-mumbai
        """
        title_slug = slugify(job_title)
        url = f"{_BASE_URL}/{title_slug}-jobs"
        if location:
            url += f"-in-{slugify(location)}"
        if page > 1:
            url += f"-{page}"
        return url

    # ── Page scraping ──────────────────────────────────────────────

    def _scrape_page(self, page: Page, url: str, page_num: int) -> list[JobListing]:
        """Navigate to a search page and extract job listings."""
        try:
            response = page.goto(url, timeout=30000)

            if response and response.status == 403:
                raise ScraperError(
                    self.SOURCE,
                    "Naukri returned 403 Forbidden. Your IP may be temporarily "
                    "blocked. Try again later or use a VPN."
                )

            # Wait for job cards to render
            try:
                page.wait_for_selector(_CARD_SELECTOR, timeout=15000)
            except Exception:
                # Page loaded but no cards — could be empty results
                logger.warning(f"Naukri: no job cards found on page {page_num}")
                return []

            # Extra wait for dynamic content to settle
            page.wait_for_timeout(2000)

            # Extract jobs from the DOM
            return self._extract_jobs_from_dom(page)

        except ScraperError:
            raise
        except Exception as exc:
            if page_num == 1:
                raise ScraperError(self.SOURCE, f"Failed to load page: {exc}") from exc
            logger.warning(f"Naukri: page {page_num} failed: {exc}")
            return []

    def _extract_jobs_from_dom(self, page: Page) -> list[JobListing]:
        """Extract all job listings from the currently loaded page DOM."""
        raw_jobs = page.evaluate("""
            () => {
                const wrappers = document.querySelectorAll('.srp-jobtuple-wrapper');
                return Array.from(wrappers).map(w => {
                    const card = w.querySelector('.cust-job-tuple');
                    if (!card) return null;

                    // Title & URL
                    const titleEl = card.querySelector('a.title');
                    const title = titleEl ? titleEl.textContent.trim() : '';
                    const url = titleEl ? titleEl.href : '';

                    // Company
                    const compEl = card.querySelector('a.comp-name, .comp-name');
                    const company = compEl ? compEl.textContent.trim() : '';

                    // Location — inside .locWdth or .loc-wrap
                    const locEl = card.querySelector('.locWdth, .loc-wrap .ellipsis, .loc-wrap span');
                    const location = locEl ? locEl.textContent.trim() : '';

                    // Salary — inside .sal-wrap or .ni-job-tuple-icon-salary
                    const salEl = card.querySelector('.sal-wrap span, .ni-job-tuple-icon-salary + span');
                    let salary = salEl ? salEl.textContent.trim() : '';
                    if (/not\\s*disclos/i.test(salary)) salary = '';

                    const descEl = card.querySelector('.job-desc, .job-description, .tuple-desc, .job-desc-container');
                    const description = descEl ? descEl.textContent.trim() : '';

                    const skillEls = card.querySelectorAll('.tags-gt .tag-li, .tag-li, .styles_chip__7YCfG, .job-tags span');
                    const skills = Array.from(skillEls)
                        .map(el => el.textContent.trim())
                        .filter(Boolean)
                        .slice(0, 10)
                        .join(', ');

                    const logoEl = card.querySelector('img.logoImage, img.comp-logo, .comp-logo img, img[src*="companyLogo"]');
                    const companyLogoUrl = logoEl ? logoEl.src : '';

                    // Experience
                    const expEl = card.querySelector('.exp-wrap span, .expwdth');
                    const experience = expEl ? expEl.textContent.trim() : '';

                    // Date posted — inside .row6 or .job-post-day
                    const dateEl = card.querySelector('.row6 span, .job-post-day');
                    let datePosted = dateEl ? dateEl.textContent.trim() : '';
                    // Clean up appended text like "save"
                    datePosted = datePosted.replace(/save$/i, '').trim();

                    return { title, url, company, location, salary, description, skills, companyLogoUrl, experience, datePosted };
                }).filter(Boolean);
            }
        """)

        listings = []
        for job in raw_jobs:
            if not job.get("title"):
                continue

            listings.append(JobListing(
                title=job["title"],
                company=job.get("company", ""),
                location=job.get("location", ""),
                salary=job.get("salary", ""),
                description=job.get("description", ""),
                skills=job.get("skills", "") or job.get("experience", ""),
                company_logo_url=job.get("companyLogoUrl", ""),
                url=job.get("url", ""),
                source=self.SOURCE,
                date_posted=job.get("datePosted", ""),
            ))

        return listings
