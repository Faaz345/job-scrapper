"""
Unit tests for the Naukri Playwright scraper.

Uses mocked Playwright page objects to test DOM extraction
and URL construction without launching a real browser.
"""

import sys
import os
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from job_agent.scrapers.naukri import NaukriScraper
from job_agent.scrapers.base import ScraperError
from job_agent.models import JobListing


# ── Mock DOM data (what page.evaluate returns) ───────────────────

MOCK_DOM_JOBS = [
    {
        "title": "Backend Developer",
        "url": "https://www.naukri.com/job-listings-backend-dev-acme-101",
        "company": "Acme Corp",
        "location": "Bangalore",
        "salary": "₹8L - ₹15L",
        "experience": "3-5 Yrs",
        "datePosted": "3 days ago",
    },
    {
        "title": "Senior Backend Developer",
        "url": "https://www.naukri.com/job-listings-senior-backend-globex-102",
        "company": "Globex Inc",
        "location": "Mumbai, Remote",
        "salary": "",
        "experience": "5-8 Yrs",
        "datePosted": "1 day ago",
    },
    {
        "title": "Python Backend Engineer",
        "url": "https://www.naukri.com/job-listings-python-backend-startupxyz-103",
        "company": "StartupXYZ",
        "location": "Delhi NCR",
        "salary": "₹12L - ₹20L",
        "experience": "2-4 Yrs",
        "datePosted": "Today",
    },
]

MOCK_DOM_EMPTY = []


class TestNaukriScraper(unittest.TestCase):
    """Tests for NaukriScraper."""

    def setUp(self):
        self.scraper = NaukriScraper()

    # ── Initialisation ──────────────────────────────────────────

    def test_source_is_naukri(self):
        self.assertEqual(self.scraper.SOURCE, "naukri")

    def test_headless_launch_uses_installed_chrome(self):
        """Headless mode should prefer installed Google Chrome."""
        scraper = NaukriScraper(headless=True)
        pw = MagicMock()
        browser = MagicMock()
        context = MagicMock()
        pw.chromium.launch.return_value = browser
        browser.new_context.return_value = context

        result_browser, result_context = scraper._launch_browser(pw)

        self.assertEqual(result_browser, browser)
        self.assertEqual(result_context, context)
        pw.chromium.launch.assert_called_once()
        kwargs = pw.chromium.launch.call_args.kwargs
        self.assertEqual(kwargs["channel"], "chrome")
        self.assertTrue(kwargs["headless"])

    # ── URL construction ────────────────────────────────────────

    def test_build_search_url_page_1(self):
        url = NaukriScraper._build_search_url("Backend Developer", 1)
        self.assertEqual(url, "https://www.naukri.com/backend-developer-jobs")

    def test_build_search_url_page_2(self):
        url = NaukriScraper._build_search_url("Data Scientist", 2)
        self.assertEqual(url, "https://www.naukri.com/data-scientist-jobs-2")

    def test_build_search_url_with_location(self):
        url = NaukriScraper._build_search_url("Product Manager", 1, "Mumbai")
        self.assertEqual(url, "https://www.naukri.com/product-manager-jobs-in-mumbai")

    def test_build_search_url_special_chars(self):
        url = NaukriScraper._build_search_url("C++ Developer", 1)
        self.assertIn("c-developer-jobs", url)

    # ── DOM extraction ──────────────────────────────────────────

    def test_extract_jobs_maps_fields(self):
        """Should correctly map DOM data to JobListing objects."""
        page = MagicMock()
        page.evaluate.return_value = MOCK_DOM_JOBS

        listings = self.scraper._extract_jobs_from_dom(page)

        self.assertEqual(len(listings), 3)

        acme = listings[0]
        self.assertEqual(acme.title, "Backend Developer")
        self.assertEqual(acme.company, "Acme Corp")
        self.assertEqual(acme.location, "Bangalore")
        self.assertEqual(acme.salary, "₹8L - ₹15L")
        self.assertEqual(acme.url, "https://www.naukri.com/job-listings-backend-dev-acme-101")
        self.assertEqual(acme.source, "naukri")
        self.assertEqual(acme.date_posted, "3 days ago")

    def test_extract_jobs_empty_salary(self):
        """Jobs with empty salary should have empty string."""
        page = MagicMock()
        page.evaluate.return_value = MOCK_DOM_JOBS

        listings = self.scraper._extract_jobs_from_dom(page)

        globex = listings[1]
        self.assertEqual(globex.salary, "")

    def test_extract_jobs_empty_dom(self):
        """Should return empty list when no jobs in DOM."""
        page = MagicMock()
        page.evaluate.return_value = MOCK_DOM_EMPTY

        listings = self.scraper._extract_jobs_from_dom(page)
        self.assertEqual(listings, [])

    def test_extract_jobs_skips_no_title(self):
        """Jobs without title should be skipped."""
        page = MagicMock()
        page.evaluate.return_value = [
            {"title": "", "url": "", "company": "Corp", "location": "", "salary": "", "experience": "", "datePosted": ""},
            MOCK_DOM_JOBS[0],
        ]

        listings = self.scraper._extract_jobs_from_dom(page)
        self.assertEqual(len(listings), 1)
        self.assertEqual(listings[0].title, "Backend Developer")

    # ── Page scraping flow ──────────────────────────────────────

    def test_scrape_page_returns_listings(self):
        """_scrape_page should return listings when cards are found."""
        page = MagicMock()
        page.goto.return_value = MagicMock(status=200)
        page.wait_for_selector.return_value = True
        page.wait_for_timeout.return_value = None
        page.evaluate.return_value = MOCK_DOM_JOBS

        listings = self.scraper._scrape_page(page, "https://naukri.com/test", 1)

        self.assertEqual(len(listings), 3)
        page.goto.assert_called_once()
        page.wait_for_selector.assert_called_once()

    def test_scrape_page_403_raises_error(self):
        """Should raise ScraperError on 403 response."""
        page = MagicMock()
        page.goto.return_value = MagicMock(status=403)

        with self.assertRaises(ScraperError) as ctx:
            self.scraper._scrape_page(page, "https://naukri.com/test", 1)

        self.assertIn("403", str(ctx.exception))

    def test_scrape_page_no_cards_returns_empty(self):
        """Should return empty list when no cards render."""
        page = MagicMock()
        page.goto.return_value = MagicMock(status=200)
        page.wait_for_selector.side_effect = Exception("Timeout")

        listings = self.scraper._scrape_page(page, "https://naukri.com/test", 1)
        self.assertEqual(listings, [])

    # ── Full scrape with mocked browser ─────────────────────────

    @patch("job_agent.scrapers.naukri.time.sleep")
    @patch("job_agent.scrapers.naukri.sync_playwright")
    def test_scrape_full_flow(self, mock_pw_class, mock_sleep):
        """Full scrape flow should launch browser, extract jobs, close."""
        # Set up the mock chain
        mock_pw = MagicMock()
        mock_pw_class.return_value.__enter__ = MagicMock(return_value=mock_pw)
        mock_pw_class.return_value.__exit__ = MagicMock(return_value=False)

        mock_browser = MagicMock()
        mock_context = MagicMock()
        mock_page = MagicMock()

        mock_pw.chromium.launch.return_value = mock_browser
        mock_browser.new_context.return_value = mock_context
        mock_context.new_page.return_value = mock_page

        # Page 1: return jobs
        mock_page.goto.return_value = MagicMock(status=200)
        mock_page.wait_for_selector.return_value = True
        # Return jobs on first evaluate, then empty on second page
        mock_page.evaluate.side_effect = [MOCK_DOM_JOBS, MOCK_DOM_EMPTY]
        mock_page.wait_for_timeout.return_value = None

        results = self.scraper.scrape("Backend Developer")

        self.assertEqual(len(results), 3)
        mock_browser.close.assert_called_once()

    @patch("job_agent.scrapers.naukri.time.sleep")
    @patch("job_agent.scrapers.naukri.sync_playwright")
    def test_scrape_respects_limit(self, mock_pw_class, mock_sleep):
        mock_pw = MagicMock()
        mock_pw_class.return_value.__enter__ = MagicMock(return_value=mock_pw)
        mock_pw_class.return_value.__exit__ = MagicMock(return_value=False)

        mock_browser = MagicMock()
        mock_context = MagicMock()
        mock_page = MagicMock()

        mock_pw.chromium.launch.return_value = mock_browser
        mock_browser.new_context.return_value = mock_context
        mock_context.new_page.return_value = mock_page

        mock_page.goto.return_value = MagicMock(status=200)
        mock_page.wait_for_selector.return_value = True
        mock_page.evaluate.return_value = MOCK_DOM_JOBS
        mock_page.wait_for_timeout.return_value = None

        results = self.scraper.scrape("Backend Developer", limit=2)

        self.assertEqual(len(results), 2)
        mock_browser.close.assert_called_once()

    # ── Stealth ─────────────────────────────────────────────────

    @patch("job_agent.scrapers.naukri.time.sleep")
    @patch("job_agent.scrapers.naukri.sync_playwright")
    def test_scrape_limit_fetches_past_default_three_pages(self, mock_pw_class, mock_sleep):
        mock_pw = MagicMock()
        mock_pw_class.return_value.__enter__ = MagicMock(return_value=mock_pw)
        mock_pw_class.return_value.__exit__ = MagicMock(return_value=False)

        mock_browser = MagicMock()
        mock_context = MagicMock()
        mock_page = MagicMock()

        mock_pw.chromium.launch.return_value = mock_browser
        mock_browser.new_context.return_value = mock_context
        mock_context.new_page.return_value = mock_page

        def page_jobs(page_number: int) -> list[dict]:
            start = (page_number - 1) * 20
            return [
                {
                    "title": f"Frontend Engineer {index}",
                    "url": f"https://www.naukri.com/job-listings-frontend-{index}",
                    "company": f"Company {index}",
                    "location": "Mumbai",
                    "salary": "",
                    "experience": "2-4 Yrs",
                    "datePosted": "Today",
                }
                for index in range(start, start + 20)
            ]

        mock_page.goto.return_value = MagicMock(status=200)
        mock_page.wait_for_selector.return_value = True
        mock_page.evaluate.side_effect = [page_jobs(page) for page in range(1, 6)]
        mock_page.wait_for_timeout.return_value = None

        results = self.scraper.scrape("Frontend Engineer", location="Mumbai", limit=81)

        self.assertEqual(len(results), 81)
        self.assertEqual(mock_page.goto.call_count, 5)
        self.assertIn(
            "https://www.naukri.com/frontend-engineer-jobs-in-mumbai-4",
            [call.args[0] for call in mock_page.goto.call_args_list],
        )
        mock_browser.close.assert_called_once()

    def test_apply_stealth_calls_add_init_script(self):
        """Should inject anti-detection script."""
        page = MagicMock()
        NaukriScraper._apply_stealth(page)
        page.add_init_script.assert_called_once()
        script = page.add_init_script.call_args[0][0]
        self.assertIn("webdriver", script)


if __name__ == "__main__":
    unittest.main()
