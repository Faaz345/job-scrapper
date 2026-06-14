import sys
import os
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from job_agent.scrapers.base import ScraperError
from job_agent.scrapers.wellfound import WellfoundScraper


class TestWellfoundScraper(unittest.TestCase):
    def test_build_search_url_with_location(self):
        url = WellfoundScraper._build_search_url("Product Manager", "Mumbai")

        self.assertEqual(url, "https://wellfound.com/role/l/product-manager/mumbai")

    def test_build_search_url_without_location(self):
        url = WellfoundScraper._build_search_url("Backend Developer")

        self.assertEqual(url, "https://wellfound.com/role/l/backend-developer")

    def test_missing_api_key_raises_scraper_error(self):
        scraper = WellfoundScraper(api_key="")

        with self.assertRaises(ScraperError) as ctx:
            scraper.scrape("Product Manager")

        self.assertIn("FIRECRAWL_API_KEY", str(ctx.exception))

    def test_scrape_maps_firecrawl_markdown_response(self):
        client = MagicMock()
        client.scrape_url.return_value = {
            "markdown": "\n".join([
                "[**Acme**](https://wellfound.com/company/acme)",
                "[Product Manager](https://wellfound.com/jobs/123-product-manager) Full-time",
                "$80k - $120k",
                "Mumbai",
                "2 days ago",
                "Save",
                "Apply",
                "[**Skip Me**](https://wellfound.com/company/skip-me)",
                "[Product Designer](https://wellfound.com/jobs/456-product-designer) Full-time",
                "Mumbai",
                "1 day ago",
            ])
        }
        scraper = WellfoundScraper(api_key="test-key", client=client)

        results = scraper.scrape("Product Manager", location="Mumbai")

        self.assertEqual(len(results), 1)
        job = results[0]
        self.assertEqual(job.title, "Product Manager")
        self.assertEqual(job.company, "Acme")
        self.assertEqual(job.location, "Mumbai")
        self.assertEqual(job.salary, "$80k - $120k")
        self.assertEqual(job.url, "https://wellfound.com/jobs/123-product-manager")
        self.assertEqual(job.source, "wellfound")
        self.assertEqual(job.date_posted, "2 days ago")

        called_url = client.scrape_url.call_args.args[0]
        self.assertEqual(called_url, "https://wellfound.com/role/l/product-manager/mumbai")
        kwargs = client.scrape_url.call_args.kwargs
        self.assertEqual(kwargs["formats"], ["markdown", "links"])
        self.assertEqual(kwargs["proxy"], "auto")

    def test_scrape_respects_limit(self):
        client = MagicMock()
        client.scrape_url.return_value = {
            "extract": {
                "jobs": [
                    {
                        "title": "Product Manager",
                        "company": "Acme",
                        "location": "Mumbai",
                        "url": "/jobs/1-product-manager",
                    },
                    {
                        "title": "Senior Product Manager",
                        "company": "Globex",
                        "location": "Mumbai",
                        "url": "/jobs/2-senior-product-manager",
                    },
                ]
            }
        }
        scraper = WellfoundScraper(api_key="test-key", client=client)

        results = scraper.scrape("Product Manager", location="Mumbai", limit=1)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].company, "Acme")
        self.assertEqual(client.scrape_url.call_count, 1)

    def test_scrape_fetches_later_pages_until_limit(self):
        client = MagicMock()
        client.scrape_url.side_effect = [
            {
                "markdown": "\n".join([
                    "# Product Manager Jobs in Mumbai",
                    "#### Page 1 of 2",
                    "[**Acme**](https://wellfound.com/company/acme)",
                    "[Product Manager](https://wellfound.com/jobs/1-product-manager) Full-time",
                    "Mumbai",
                    "2 days ago",
                ])
            },
            {
                "markdown": "\n".join([
                    "# Product Manager Jobs in Mumbai",
                    "#### Page 2 of 2",
                    "[**Globex**](https://wellfound.com/company/globex)",
                    "[Senior Product Manager](https://wellfound.com/jobs/2-senior-product-manager) Full-time",
                    "Mumbai",
                    "1 day ago",
                ])
            },
        ]
        scraper = WellfoundScraper(api_key="test-key", client=client)

        results = scraper.scrape("Product Manager", location="Mumbai", limit=2)

        self.assertEqual(len(results), 2)
        self.assertEqual([job.company for job in results], ["Acme", "Globex"])
        self.assertEqual(client.scrape_url.call_count, 2)
        self.assertEqual(
            client.scrape_url.call_args_list[1].args[0],
            "https://wellfound.com/role/l/product-manager/mumbai?page=2",
        )

    def test_scrape_fetches_later_pages_when_page_count_missing(self):
        client = MagicMock()
        client.scrape_url.side_effect = [
            {
                "markdown": "\n".join([
                    "[**Acme**](https://wellfound.com/company/acme)",
                    "[Frontend Engineer](https://wellfound.com/jobs/1-frontend-engineer) Full-time",
                    "Mumbai",
                    "2 days ago",
                ])
            },
            {
                "markdown": "\n".join([
                    "[**Globex**](https://wellfound.com/company/globex)",
                    "[Frontend Developer](https://wellfound.com/jobs/2-frontend-developer) Full-time",
                    "Remote",
                    "1 day ago",
                ])
            },
        ]
        scraper = WellfoundScraper(api_key="test-key", client=client)

        results = scraper.scrape("Frontend Engineer", location="Mumbai", limit=2)

        self.assertEqual(len(results), 2)
        self.assertEqual([job.company for job in results], ["Acme", "Globex"])
        self.assertEqual(client.scrape_url.call_count, 2)
        self.assertEqual(
            client.scrape_url.call_args_list[1].args[0],
            "https://wellfound.com/role/l/frontend-engineer/mumbai?page=2",
        )

    def test_scrape_continues_after_one_duplicate_page(self):
        client = MagicMock()
        client.scrape_url.side_effect = [
            {
                "markdown": "\n".join([
                    "# Frontend Engineer Jobs in Mumbai",
                    "#### Page 1 of 3",
                    "[**Acme**](https://wellfound.com/company/acme)",
                    "[Frontend Engineer](https://wellfound.com/jobs/1-frontend-engineer) Full-time",
                    "Mumbai",
                    "2 days ago",
                ])
            },
            {
                "markdown": "\n".join([
                    "# Frontend Engineer Jobs in Mumbai",
                    "#### Page 2 of 3",
                    "[**Acme**](https://wellfound.com/company/acme)",
                    "[Frontend Engineer](https://wellfound.com/jobs/1-frontend-engineer) Full-time",
                    "Mumbai",
                    "2 days ago",
                ])
            },
            {
                "markdown": "\n".join([
                    "# Frontend Engineer Jobs in Mumbai",
                    "#### Page 3 of 3",
                    "[**Globex**](https://wellfound.com/company/globex)",
                    "[React Developer](https://wellfound.com/jobs/2-react-developer) Full-time",
                    "Remote only * India",
                    "1 day ago",
                ])
            },
        ]
        scraper = WellfoundScraper(api_key="test-key", client=client)

        results = scraper.scrape("Frontend Engineer", location="Mumbai", limit=2)

        self.assertEqual(len(results), 2)
        self.assertEqual([job.company for job in results], ["Acme", "Globex"])
        self.assertEqual(client.scrape_url.call_count, 3)

    def test_scrape_retries_transient_firecrawl_failure(self):
        client = MagicMock()
        client.scrape_url.side_effect = [
            RuntimeError("temporary proxy failure"),
            {
                "markdown": "\n".join([
                    "[**Acme**](https://wellfound.com/company/acme)",
                    "[Product Manager](https://wellfound.com/jobs/1-product-manager) Full-time",
                    "Mumbai",
                    "2 days ago",
                ])
            },
        ]
        scraper = WellfoundScraper(api_key="test-key", client=client)

        with patch("job_agent.scrapers.wellfound.time.sleep") as sleep:
            results = scraper.scrape("Product Manager", location="Mumbai", limit=1)

        self.assertEqual(len(results), 1)
        self.assertEqual(client.scrape_url.call_count, 2)
        sleep.assert_called_once()

    def test_scrape_tries_related_role_variants_when_under_limit(self):
        client = MagicMock()
        client.scrape_url.side_effect = [
            {
                "markdown": "\n".join([
                    "[**Acme**](https://wellfound.com/company/acme)",
                    "[Frontend Engineer](https://wellfound.com/jobs/1-frontend-engineer) Full-time",
                    "Mumbai",
                    "2 days ago",
                ])
            },
            {
                "markdown": "\n".join([
                    "[**Acme**](https://wellfound.com/company/acme)",
                    "[Frontend Engineer](https://wellfound.com/jobs/1-frontend-engineer) Full-time",
                    "Mumbai",
                    "2 days ago",
                ])
            },
            {
                "markdown": "\n".join([
                    "[**Acme**](https://wellfound.com/company/acme)",
                    "[Frontend Engineer](https://wellfound.com/jobs/1-frontend-engineer) Full-time",
                    "Mumbai",
                    "2 days ago",
                ])
            },
            {
                "markdown": "\n".join([
                    "[**Globex**](https://wellfound.com/company/globex)",
                    "[Frontend Developer](https://wellfound.com/jobs/2-frontend-developer) Full-time",
                    "Remote only * India",
                    "1 day ago",
                ])
            },
        ]
        scraper = WellfoundScraper(api_key="test-key", client=client)

        results = scraper.scrape("Frontend Engineer", location="Mumbai", limit=2)

        self.assertEqual(len(results), 2)
        self.assertEqual([job.company for job in results], ["Acme", "Globex"])
        self.assertEqual(
            client.scrape_url.call_args_list[3].args[0],
            "https://wellfound.com/role/l/frontend-developer/mumbai",
        )

    def test_extract_jobs_handles_nested_data_json(self):
        scraper = WellfoundScraper(api_key="test-key", client=MagicMock())
        response = {"data": {"json": {"jobs": [{"title": "Dev", "company": "Co", "url": "https://x.test"}]}}}

        jobs = scraper._extract_jobs(response)

        self.assertEqual(jobs[0]["title"], "Dev")

    def test_parse_markdown_jobs_extracts_multiple_cards(self):
        scraper = WellfoundScraper(api_key="test-key", client=MagicMock())
        markdown = "\n".join([
            "[**FactWise**](https://wellfound.com/company/assistry)",
            "[Technical Product Manager](https://wellfound.com/jobs/4125957-technical-product-manager) Full-time",
            "Rs 33,000 - Rs 70,000",
            "In office * Mumbai",
            "0years of exp",
            "1 month ago",
            "Save",
            "Apply",
            "[**Second Co**](https://wellfound.com/company/second-co)",
            "[Senior Data Scientist](https://wellfound.com/jobs/100-senior-data-scientist) Full-time",
            "$100k - $160k",
            "Remote",
            "3 weeks ago",
        ])

        jobs = scraper._parse_markdown_jobs(markdown)

        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0]["title"], "Technical Product Manager")
        self.assertEqual(jobs[0]["company"], "FactWise")
        self.assertEqual(jobs[0]["salary"], "Rs 33,000 - Rs 70,000")
        self.assertEqual(jobs[0]["location"], "In office * Mumbai")
        self.assertEqual(jobs[0]["date_posted"], "1 month ago")
        self.assertEqual(jobs[1]["title"], "Senior Data Scientist")

    def test_filter_jobs_requires_all_title_keywords(self):
        jobs = [
            {"title": "Technical Product Manager", "location": "Mumbai"},
            {"title": "Lead Product Designer", "location": "Mumbai"},
            {"title": "Customer Success Manager", "location": "Mumbai"},
        ]

        filtered = WellfoundScraper._filter_jobs(jobs, "Product Manager", "Mumbai")

        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["title"], "Technical Product Manager")

    def test_filter_jobs_matches_engineer_developer_synonyms(self):
        jobs = [
            {"title": "Frontend Developer", "location": "Remote"},
            {"title": "Front End Engineer", "location": "Remote"},
            {"title": "React Developer", "location": "Remote"},
            {"title": "Angular Developer", "location": "Remote"},
            {"title": "UI Engineer", "location": "Remote"},
            {"title": "Backend Engineer", "location": "Remote"},
            {"title": "Frontend Designer", "location": "Remote"},
        ]

        filtered = WellfoundScraper._filter_jobs(jobs, "Frontend Engineer", "Mumbai")

        self.assertEqual(
            [job["title"] for job in filtered],
            [
                "Frontend Developer",
                "Front End Engineer",
                "React Developer",
                "Angular Developer",
                "UI Engineer",
            ],
        )


if __name__ == "__main__":
    unittest.main()
