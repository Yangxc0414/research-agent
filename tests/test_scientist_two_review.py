import io
import json
import unittest

from research_agent.scientist_two_review import HttpReviewer, ReviewerError, ReviewerRouter


class _Response:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class ScientistTwoReviewTest(unittest.TestCase):
    def test_http_reviewer_requires_opt_in(self):
        reviewer = HttpReviewer("https://reviewer.example/review", allow_network=False)
        with self.assertRaises(ReviewerError):
            reviewer.review({"manuscript": "test"})

    def test_http_reviewer_parses_service_response(self):
        reviewer = HttpReviewer("https://reviewer.example/review", allow_network=True,
                                transport=lambda request, timeout: _Response({"score": 8, "strengths": ["clear"]}))
        result = reviewer.review({"manuscript": "test"})
        self.assertEqual(result["score"], 8)

    def test_router_separates_in_distribution_and_held_out(self):
        first, second = object(), object()
        router = ReviewerRouter(first, second)
        self.assertIs(router.for_style("scholarpeer", held_out=False), first)
        self.assertIs(router.for_style("stanford_agentic", held_out=True), second)


if __name__ == "__main__":
    unittest.main()
