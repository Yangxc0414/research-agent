import unittest

from research_agent.scientist_two_search import ArxivNoveltySearch, LocalNoveltySearch


class ScientistTwoSearchTest(unittest.TestCase):
    def test_local_search_ranks_reference_pool(self):
        search = LocalNoveltySearch([
            {"title": "Unrelated cooking recipe", "abstract": "food"},
            {"title": "Adaptive retrieval for agent memory", "abstract": "retrieval confidence gating"},
        ])
        rows = search.search("confidence gating in retrieval", limit=2)
        self.assertEqual(rows[0]["title"], "Adaptive retrieval for agent memory")

    def test_arxiv_search_requires_explicit_network_authorization(self):
        self.assertEqual(ArxivNoveltySearch(allow_network=False).search("test", limit=2), [])


if __name__ == "__main__":
    unittest.main()
