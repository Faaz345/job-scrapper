import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from job_agent.ai_parser import (
    AIParserError,
    _intent_from_response,
    _load_json_content,
    parse_query_with_ai,
)
from job_agent.query_parser import parse_query


class TestAIParser(unittest.TestCase):
    def test_load_json_content_accepts_plain_json(self):
        data = _load_json_content('{"job_title": "Frontend Engineer"}')

        self.assertEqual(data["job_title"], "Frontend Engineer")

    def test_load_json_content_extracts_json_object(self):
        data = _load_json_content('```json\n{"limit": 300}\n```')

        self.assertEqual(data["limit"], 300)

    def test_intent_from_response_validates_fields(self):
        fallback = parse_query("find frontend jobs")
        intent = _intent_from_response(
            "find me 300 frontend remote jobs from all platforms",
            {
                "job_title": "Frontend Engineer",
                "remote": True,
                "sources": ["naukri", "remoteok", "wellfound", "bad"],
                "limit": "300",
                "expanded_terms": ["Frontend Developer", "React Developer", "React Developer"],
                "confidence": 0.87,
            },
            fallback,
        )

        self.assertEqual(intent.parsed_query.job_title, "Frontend Engineer")
        self.assertEqual(intent.parsed_query.location, "Remote")
        self.assertEqual(intent.sources, {"naukri", "remoteok", "wellfound"})
        self.assertEqual(intent.limit, 300)
        self.assertEqual(intent.expanded_terms, ["Frontend Developer", "React Developer"])
        self.assertEqual(intent.confidence, 0.87)

    @patch("job_agent.ai_parser.config.DEEPSEEK_API_KEY", "")
    def test_missing_key_raises(self):
        with self.assertRaises(AIParserError):
            parse_query_with_ai("frontend jobs")

    @patch("job_agent.ai_parser.config.DEEPSEEK_API_KEY", "test-key")
    @patch("job_agent.ai_parser.httpx.post")
    def test_parse_query_with_ai_calls_deepseek(self, mock_post):
        response = MagicMock()
        response.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": (
                            '{"job_title":"Product Manager","location":"Mumbai",'
                            '"sources":["wellfound"],"limit":25}'
                        )
                    }
                }
            ]
        }
        response.raise_for_status.return_value = None
        mock_post.return_value = response

        intent = parse_query_with_ai("get 25 PM roles in Mumbai from Wellfound")

        self.assertEqual(intent.parsed_query.job_title, "Product Manager")
        self.assertEqual(intent.parsed_query.location, "Mumbai")
        self.assertEqual(intent.sources, {"wellfound"})
        self.assertEqual(intent.limit, 25)
        self.assertIn("/chat/completions", mock_post.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
