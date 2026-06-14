import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from job_agent.query_parser import parse_query, slugify


class TestQueryParser(unittest.TestCase):
    def test_product_manager_in_mumbai(self):
        parsed = parse_query("Find product manager roles in Mumbai")

        self.assertEqual(parsed.job_title, "Product Manager")
        self.assertEqual(parsed.location, "Mumbai")
        self.assertEqual(parsed.search_label, "Product Manager in Mumbai")

    def test_backend_developer_in_bangalore(self):
        parsed = parse_query("Backend developer jobs in Bangalore")

        self.assertEqual(parsed.job_title, "Backend Developer")
        self.assertEqual(parsed.location, "Bangalore")

    def test_remote_location(self):
        parsed = parse_query("Data Scientist remote")

        self.assertEqual(parsed.job_title, "Data Scientist")
        self.assertEqual(parsed.location, "Remote")

    def test_no_location(self):
        parsed = parse_query("Frontend Engineer")

        self.assertEqual(parsed.job_title, "Frontend Engineer")
        self.assertIsNone(parsed.location)

    def test_pm_acronym_and_typo(self):
        parsed = parse_query("Find PM roles in mumbai")

        self.assertEqual(parsed.job_title, "Product Manager")
        self.assertEqual(parsed.location, "Mumbai")

        typo = parse_query("Find prodcut manager roles in Mumbai")
        self.assertEqual(typo.job_title, "Product Manager")

    def test_slugify(self):
        self.assertEqual(slugify("Product Manager"), "product-manager")
        self.assertEqual(slugify("C++ Developer"), "c-developer")


if __name__ == "__main__":
    unittest.main()
