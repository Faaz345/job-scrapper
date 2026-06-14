"""
Unit tests for the RemoteOK scraper.

Uses mocked HTTP responses to avoid hitting the live API.
"""

import sys
import os
import unittest
from unittest.mock import patch, MagicMock

# Ensure src/ is on the path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from job_agent.scrapers.remoteok import RemoteOKScraper
from job_agent.scrapers.base import ScraperError
from job_agent.models import JobListing


# ── Sample API response fixture ──────────────────────────────────

MOCK_API_RESPONSE = [
    # Element 0: legal notice (skipped by scraper)
    {"legal": "https://remoteok.com/legal"},

    # Element 1: matching job
    {
        "slug": "remote-backend-developer-acme-corp-123456",
        "id": "123456",
        "epoch": "1717200000",
        "date": "2026-06-01T00:00:00+00:00",
        "company": "Acme Corp",
        "position": "Backend Developer",
        "tags": ["python", "django", "backend"],
        "location": "Worldwide",
        "salary_min": 80000,
        "salary_max": 120000,
        "url": "https://remoteOK.com/remote-jobs/remote-backend-developer-acme-corp-123456",
    },

    # Element 2: another matching job (different casing)
    {
        "slug": "remote-senior-backend-developer-globex-789",
        "id": "789",
        "epoch": "1717300000",
        "date": "2026-06-02T00:00:00+00:00",
        "company": "Globex Inc",
        "position": "Senior Backend Developer",
        "tags": ["go", "kubernetes"],
        "location": "",
        "salary_min": 100000,
        "salary_max": None,
        "url": "",
    },

    # Element 3: non-matching job
    {
        "slug": "remote-frontend-designer-widgets-111",
        "id": "111",
        "epoch": "1717400000",
        "date": "2026-06-03T00:00:00+00:00",
        "company": "Widgets LLC",
        "position": "Frontend Designer",
        "tags": ["figma", "css"],
        "location": "US Only",
        "salary_min": None,
        "salary_max": 90000,
        "url": "",
    },

    # Element 4: matching via tags only
    {
        "slug": "remote-python-engineer-dataco-222",
        "id": "222",
        "epoch": "1717500000",
        "date": "2026-06-04T00:00:00+00:00",
        "company": "DataCo",
        "position": "Python Engineer",
        "tags": ["python", "backend", "developer"],
        "location": "Remote",
        "salary_min": None,
        "salary_max": None,
        "url": "",
    },
]


class TestRemoteOKScraper(unittest.TestCase):
    """Tests for RemoteOKScraper."""

    def setUp(self):
        self.scraper = RemoteOKScraper()

    # ── Initialisation ──────────────────────────────────────────

    def test_source_is_remoteok(self):
        self.assertEqual(self.scraper.SOURCE, "remoteok")

    # ── Filtering logic ─────────────────────────────────────────

    def test_filter_by_title_case_insensitive(self):
        """Multi-word searches should match role titles, not loose tags."""
        result = self.scraper._filter_jobs(MOCK_API_RESPONSE[1:], "backend developer")
        positions = [j["position"] for j in result]

        self.assertIn("Backend Developer", positions)
        self.assertIn("Senior Backend Developer", positions)
        # "Python Engineer" only matches via tags, so it should not be
        # returned for a multi-word role title search.
        self.assertNotIn("Python Engineer", positions)
        # "Frontend Designer" should NOT match
        self.assertNotIn("Frontend Designer", positions)

    def test_single_word_filter_uses_title_not_noisy_tags(self):
        """RemoteOK's repeated feed tags should not create false matches."""
        result = self.scraper._filter_jobs(MOCK_API_RESPONSE[1:], "backend")
        positions = [j["position"] for j in result]

        self.assertIn("Backend Developer", positions)
        self.assertIn("Senior Backend Developer", positions)
        self.assertNotIn("Python Engineer", positions)

    def test_filter_by_location(self):
        """City searches should keep exact plus remote-friendly listings."""
        result = self.scraper._filter_by_location(MOCK_API_RESPONSE[1:], "Worldwide")

        companies = {job["company"] for job in result}
        self.assertIn("Acme Corp", companies)
        self.assertIn("Globex Inc", companies)
        self.assertIn("DataCo", companies)
        self.assertNotIn("Widgets LLC", companies)

    def test_filter_no_results(self):
        """Should return empty list for unmatched title."""
        result = self.scraper._filter_jobs(MOCK_API_RESPONSE[1:], "blockchain architect")
        self.assertEqual(result, [])

    def test_frontend_alias_uses_front_end_feed(self):
        urls, slugs = self.scraper._feed_urls_for_query("frontend")

        self.assertIn("front-end", slugs)
        self.assertIn("https://remoteok.com/remote-front-end-jobs.json", urls)
        self.assertNotIn("https://remoteok.com/remote-frontend-jobs.json", urls)

    def test_front_alias_matches_frontend_title_not_front_desk(self):
        jobs = [
            {"position": "Frontend Engineer", "tags": [], "company": "Acme"},
            {"position": "Data Scientist", "tags": ["front end", "react", "engineer"], "company": "NoisyTags"},
            {"position": "Front Desk Guest Experience Associate", "tags": [], "company": "DeskCo"},
        ]

        result = self.scraper._filter_jobs(jobs, "front", {"front-end"})

        self.assertEqual([job["company"] for job in result], ["Acme"])

    def test_category_backfill_adds_category_rows_after_strict_matches(self):
        strict_jobs = [
            {"id": "1", "position": "Frontend Engineer", "company": "Acme"},
        ]
        category_jobs = [
            {"id": "1", "position": "Frontend Engineer", "company": "Acme"},
            {"id": "2", "position": "Data Scientist", "company": "NoisyTags"},
            {"id": "3", "position": "Front Desk Guest Experience Associate", "company": "DeskCo"},
        ]

        result = self.scraper._merge_category_backfill(strict_jobs, category_jobs, limit=3)

        self.assertEqual(
            [job["company"] for job in result],
            ["Acme", "NoisyTags", "DeskCo"],
        )

    def test_frontend_query_uses_category_backfill(self):
        self.assertTrue(self.scraper._should_fill_from_category("frontend", {"front-end"}))
        self.assertTrue(self.scraper._should_fill_from_category("frontned engineer", {"front-end", "engineer"}))

    def test_frontend_typo_uses_front_end_feed(self):
        urls, slugs = self.scraper._feed_urls_for_query("frontned engineer")

        self.assertIn("front-end", slugs)
        self.assertIn("engineer", slugs)
        self.assertIn("https://remoteok.com/remote-front-end-jobs.json", urls)

    def test_developer_alias_uses_available_feeds(self):
        urls, slugs = self.scraper._feed_urls_for_query("developer")

        self.assertIn("engineer", slugs)
        self.assertIn("software", slugs)
        self.assertNotIn("developer", slugs)
        self.assertIn("https://remoteok.com/remote-engineer-jobs.json", urls)

    def test_location_terms_expand_mumbai_to_india_asia(self):
        terms = self.scraper._location_terms("Mumbai")

        self.assertIn("mumbai", terms)
        self.assertIn("india", terms)
        self.assertIn("asia", terms)

    def test_location_filter_drops_non_matching_unreadable_location(self):
        jobs = [
            {"position": "Frontend Engineer", "company": "RemoteCo", "location": ""},
            {"position": "Frontend Engineer", "company": "IndiaCo", "location": "Mumbai, India"},
            {"position": "Frontend Engineer", "company": "Unreadable", "location": "Ø§ÙÙØ¯ÙÙØ©"},
        ]

        result = self.scraper._filter_by_location(jobs, "India")

        self.assertEqual([job["company"] for job in result], ["RemoteCo", "IndiaCo"])

    def test_python_developer_requires_developer_like_title_for_tag_match(self):
        jobs = [
            {"position": "Data Processing Specialist", "tags": ["python"], "company": "Nope"},
            {"position": "Python Software Engineer", "tags": ["python"], "company": "Yep"},
        ]

        result = self.scraper._filter_jobs(jobs, "python developer", {"python"})

        self.assertEqual([job["company"] for job in result], ["Yep"])

    def test_frontend_engineer_does_not_fall_back_to_generic_engineer(self):
        jobs = [
            {"position": "Software Engineer Backend", "tags": ["engineer", "software"], "company": "BackendCo"},
            {"position": "Frontend Engineer", "tags": ["engineer", "software"], "company": "FrontendCo"},
        ]

        result = self.scraper._filter_jobs(jobs, "frontned engineer", {"front-end", "engineer", "software"})

        self.assertEqual([job["company"] for job in result], ["FrontendCo"])

    # ── Field mapping ───────────────────────────────────────────

    @patch("job_agent.scrapers.remoteok.httpx.get")
    def test_scrape_maps_fields_correctly(self, mock_get):
        """Verify API fields are correctly mapped to JobListing."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = MOCK_API_RESPONSE
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        results = self.scraper.scrape("Backend Developer")

        self.assertGreater(len(results), 0)

        # Check the first match (Acme Corp)
        acme = next(j for j in results if j.company == "Acme Corp")
        self.assertEqual(acme.title, "Backend Developer")
        self.assertEqual(acme.company, "Acme Corp")
        self.assertEqual(acme.location, "Worldwide")
        self.assertEqual(acme.salary, "$80,000 – $120,000")
        self.assertEqual(
            acme.url,
            "https://remoteok.com/remote-jobs/remote-backend-developer-acme-corp-123456",
        )
        self.assertEqual(acme.source, "remoteok")
        self.assertEqual(acme.date_posted, "2026-06-01T00:00:00+00:00")
        self.assertTrue(acme.scraped_at)  # auto-set

    @patch("job_agent.scrapers.remoteok.httpx.get")
    def test_backend_query_uses_backend_feed(self, mock_get):
        """Backend role searches should use RemoteOK's backend feed."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = MOCK_API_RESPONSE
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        self.scraper.scrape("Backend Developer")

        called_url = mock_get.call_args.args[0]
        self.assertEqual(called_url, "https://remoteok.com/remote-backend-jobs.json")

    @patch("job_agent.scrapers.remoteok.httpx.get")
    def test_scrape_respects_limit(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = MOCK_API_RESPONSE
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        results = self.scraper.scrape("Backend Developer", limit=1)

        self.assertEqual(len(results), 1)

    def test_slug_fallback_uses_remote_jobs_route(self):
        """Slug-only jobs should still get RemoteOK's working job route."""
        url = self.scraper._build_job_url({
            "slug": "remote-backend-developer-acme-corp-123456",
            "url": "",
            "apply_url": "",
        })

        self.assertEqual(
            url,
            "https://remoteok.com/remote-jobs/remote-backend-developer-acme-corp-123456",
        )

    @patch("job_agent.scrapers.remoteok.httpx.get")
    def test_empty_location_defaults_to_remote(self, mock_get):
        """Jobs with empty location should default to 'Remote'."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = MOCK_API_RESPONSE
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        results = self.scraper.scrape("Backend Developer")

        globex = next(j for j in results if j.company == "Globex Inc")
        self.assertEqual(globex.location, "Remote")

    @patch("job_agent.scrapers.remoteok.httpx.get")
    def test_salary_formats(self, mock_get):
        """Verify different salary scenarios are formatted correctly."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = MOCK_API_RESPONSE
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        results = self.scraper.scrape("Backend Developer")

        # min + max → "$80,000 – $120,000"
        acme = next(j for j in results if j.company == "Acme Corp")
        self.assertEqual(acme.salary, "$80,000 – $120,000")

        # min only → "$100,000+"
        globex = next(j for j in results if j.company == "Globex Inc")
        self.assertEqual(globex.salary, "$100,000+")

        # neither → ""
        dataco = self.scraper._map_to_listings([MOCK_API_RESPONSE[4]])[0]
        self.assertEqual(dataco.salary, "")

    def test_clean_text_repairs_arabic_mojibake_location(self):
        raw = (
            "\u00d9\u0085\u00d8\u00af\u00d9\u008a\u00d9\u0086\u00d8\u00a9 "
            "\u00d8\u00a7\u00d9\u0084\u00d8\u00b4\u00d8\u00a7\u00d8\u00b1"
            "\u00d9\u0082\u00d8\u00a9"
        )

        self.assertEqual(
            self.scraper._clean_text(raw),
            "\u0645\u062f\u064a\u0646\u0629 \u0627\u0644\u0634\u0627\u0631\u0642\u0629",
        )

    def test_clean_text_repairs_latin_and_punctuation_mojibake(self):
        self.assertEqual(
            self.scraper._clean_text("Desenvolvedor Front end J\u00c3\u00banior"),
            "Desenvolvedor Front end J\u00fanior",
        )
        self.assertEqual(
            self.scraper._clean_text("Hardware \u00e2\u0080\u0094 Data Center"),
            "Hardware \u2014 Data Center",
        )

    # ── Error handling ──────────────────────────────────────────

    @patch("job_agent.scrapers.remoteok.httpx.get")
    @patch("job_agent.scrapers.remoteok.time.sleep")  # don't actually wait
    def test_retries_on_server_error(self, mock_sleep, mock_get):
        """Should retry on 5xx and eventually raise ScraperError."""
        error_response = MagicMock()
        error_response.status_code = 500
        error_response.raise_for_status.side_effect = (
            __import__("httpx").HTTPStatusError(
                "Server Error",
                request=MagicMock(),
                response=error_response,
            )
        )
        mock_get.return_value = error_response

        with self.assertRaises(ScraperError) as ctx:
            self.scraper.scrape("Backend Developer")

        self.assertIn("remoteok", str(ctx.exception))
        # It retries the resolved role feeds, then falls back to the general API.
        self.assertEqual(mock_get.call_count, 12)

    @patch("job_agent.scrapers.remoteok.httpx.get")
    def test_raises_on_client_error(self, mock_get):
        """Should raise immediately on 4xx (not 429)."""
        error_response = MagicMock()
        error_response.status_code = 403
        error_response.raise_for_status.side_effect = (
            __import__("httpx").HTTPStatusError(
                "Forbidden",
                request=MagicMock(),
                response=error_response,
            )
        )
        mock_get.return_value = error_response

        with self.assertRaises(ScraperError):
            self.scraper.scrape("Backend Developer")

        # It skips blocked role feeds, then tries the general API once.
        self.assertEqual(mock_get.call_count, 4)

    # ── Deduplication key ───────────────────────────────────────

    def test_job_listing_dedup(self):
        """Two listings with same title/company/url should be equal."""
        a = JobListing(
            title="Dev", company="Co", location="Remote",
            url="https://example.com/1", source="remoteok",
        )
        b = JobListing(
            title="dev", company="co", location="NYC",
            url="https://example.com/1", source="remoteok",
        )
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))


if __name__ == "__main__":
    unittest.main()
