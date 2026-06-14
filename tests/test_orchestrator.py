import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from job_agent.models import JobListing
from job_agent.orchestrator import Orchestrator
from job_agent.scrapers.base import BaseScraper


class FakeScraper(BaseScraper):
    SOURCE = "fake"

    def __init__(self, name: str = "fake"):
        super().__init__()
        self.SOURCE = name
        self.calls = []

    def scrape(
        self,
        job_title: str,
        location: str | None = None,
        limit: int | None = None,
    ) -> list[JobListing]:
        self.calls.append((job_title, location, limit))
        count = limit or 3
        return [
            JobListing(
                title=f"{job_title} {index}",
                company="Acme",
                location=location or "Remote",
                url=f"https://example.com/{self.SOURCE}-{index}",
                source=self.SOURCE,
            )
            for index in range(count)
        ]


class CappedFakeScraper(FakeScraper):
    def __init__(self, name: str, capacity: int):
        super().__init__(name)
        self.capacity = capacity

    def scrape(
        self,
        job_title: str,
        location: str | None = None,
        limit: int | None = None,
    ) -> list[JobListing]:
        self.calls.append((job_title, location, limit))
        requested = limit if limit is not None else self.capacity
        count = min(requested, self.capacity)
        return [
            JobListing(
                title=f"{job_title} {index}",
                company=f"{self.SOURCE} Co",
                location=location or "Remote",
                url=f"https://example.com/{self.SOURCE}-{index}",
                source=self.SOURCE,
            )
            for index in range(count)
        ]


class TestOrchestrator(unittest.TestCase):
    def test_passes_location_to_scrapers(self):
        scraper = FakeScraper()
        orchestrator = Orchestrator([scraper])

        results = orchestrator.run("Product Manager", location="Mumbai")

        self.assertEqual(scraper.calls, [("Product Manager", "Mumbai", None)])
        self.assertEqual(len(results), 3)
        self.assertEqual(results[0].location, "Mumbai")

    def test_limit_is_passed_to_single_scraper(self):
        """With 1 scraper, per_source_limit = ceil(2/1) = 2."""
        scraper = FakeScraper()
        orchestrator = Orchestrator([scraper])

        results = orchestrator.run("Product Manager", location="Mumbai", limit=2)

        self.assertEqual(scraper.calls, [("Product Manager", "Mumbai", 2)])
        self.assertEqual(len(results), 2)
        self.assertEqual(orchestrator.last_fetched_count, 2)
        self.assertEqual(orchestrator.last_saved_count, 2)

    def test_limit_divided_equally_across_scrapers(self):
        """With 2 scrapers and limit=6, each gets 3."""
        scraper_a = FakeScraper("alpha")
        scraper_b = FakeScraper("beta")
        orchestrator = Orchestrator([scraper_a, scraper_b])

        results = orchestrator.run("Engineer", limit=6)

        # Each scraper should receive per_source_limit = 3
        self.assertEqual(scraper_a.calls, [("Engineer", None, 3)])
        self.assertEqual(scraper_b.calls, [("Engineer", None, 3)])

        # Total should be capped at the requested limit
        self.assertEqual(len(results), 6)
        self.assertEqual(orchestrator.last_saved_count, 6)

        # Both sources should appear
        self.assertIn("alpha", orchestrator.last_source_counts)
        self.assertIn("beta", orchestrator.last_source_counts)

    def test_limit_300_allocates_100_to_three_sources(self):
        scraper_a = FakeScraper("remoteok")
        scraper_b = FakeScraper("naukri")
        scraper_c = FakeScraper("wellfound")
        orchestrator = Orchestrator([scraper_a, scraper_b, scraper_c])

        results = orchestrator.run("Frontend Engineer", location="Mumbai", limit=300)

        self.assertEqual(scraper_a.calls, [("Frontend Engineer", "Mumbai", 100)])
        self.assertEqual(scraper_b.calls, [("Frontend Engineer", "Mumbai", 100)])
        self.assertEqual(scraper_c.calls, [("Frontend Engineer", "Mumbai", 100)])
        self.assertEqual(orchestrator.last_source_limits, {
            "remoteok": 100,
            "naukri": 100,
            "wellfound": 100,
        })
        self.assertEqual(len(results), 300)

    def test_remainder_allocated_one_by_one(self):
        scraper_a = FakeScraper("alpha")
        scraper_b = FakeScraper("beta")
        scraper_c = FakeScraper("gamma")
        orchestrator = Orchestrator([scraper_a, scraper_b, scraper_c])

        results = orchestrator.run("Engineer", limit=5)

        self.assertEqual(scraper_a.calls, [("Engineer", None, 2)])
        self.assertEqual(scraper_b.calls, [("Engineer", None, 2)])
        self.assertEqual(scraper_c.calls, [("Engineer", None, 1)])
        self.assertEqual(len(results), 5)

    def test_refill_shortfall_from_source_that_filled_allocation(self):
        remoteok = CappedFakeScraper("remoteok", capacity=2)
        naukri = CappedFakeScraper("naukri", capacity=10)
        wellfound = CappedFakeScraper("wellfound", capacity=1)
        orchestrator = Orchestrator([remoteok, naukri, wellfound])

        results = orchestrator.run("Frontend Engineer", location="India", limit=9)

        self.assertEqual(remoteok.calls, [("Frontend Engineer", "India", 3)])
        self.assertEqual(naukri.calls, [
            ("Frontend Engineer", "India", 3),
            ("Frontend Engineer", "India", 6),
        ])
        self.assertEqual(wellfound.calls, [("Frontend Engineer", "India", 3)])
        self.assertEqual(len(results), 9)
        self.assertEqual(orchestrator.last_source_counts, {
            "remoteok": 2,
            "naukri": 6,
            "wellfound": 1,
        })
        self.assertEqual(orchestrator.last_source_limits, {
            "remoteok": 3,
            "naukri": 6,
            "wellfound": 3,
        })
        self.assertEqual(orchestrator.last_fetched_count, 9)
        self.assertEqual(orchestrator.last_saved_count, 9)

    def test_refill_stops_when_no_source_filled_allocation(self):
        scraper_a = CappedFakeScraper("alpha", capacity=2)
        scraper_b = CappedFakeScraper("beta", capacity=2)
        scraper_c = CappedFakeScraper("gamma", capacity=2)
        orchestrator = Orchestrator([scraper_a, scraper_b, scraper_c])

        results = orchestrator.run("Engineer", limit=9)

        self.assertEqual(scraper_a.calls, [("Engineer", None, 3)])
        self.assertEqual(scraper_b.calls, [("Engineer", None, 3)])
        self.assertEqual(scraper_c.calls, [("Engineer", None, 3)])
        self.assertEqual(len(results), 6)
        self.assertEqual(orchestrator.last_source_counts, {
            "alpha": 2,
            "beta": 2,
            "gamma": 2,
        })
        self.assertEqual(orchestrator.last_fetched_count, 6)
        self.assertEqual(orchestrator.last_saved_count, 6)


if __name__ == "__main__":
    unittest.main()
