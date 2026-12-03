import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from research_agent.adapters import frontier_feeds as feeds
from research_agent.framework_api import ResearchAgentAPI, ResearchAgentAPIError
from research_agent.frontier_radar import compile_frontier_plan


def rss(url):
    host = url.split("/")[2]
    row = """<item><title>Retrieval update</title><category>Agent</category>
        <pubDate>Tue, 17 Nov 2026 00:00:00 GMT</pubDate><link>https://%s/original</link></item>""" % host
    old = row.replace("2026", "2025").replace("original", "older")
    return ("<rss><channel>" + row + row + old + "</channel></rss>").encode()


class FrontierFeedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.api = ResearchAgentAPI(Path(self.temp.name))
        self.cache = patch.dict(feeds._CACHE, {}, clear=True)
        self.cache.start()
        self.addCleanup(self.cache.stop)
        self.query = {"allow_network": True, "year": 2026, "keywords": ["agent"]}

    def search(self, **changes):
        return self.api.call_tool("research_frontier_search", dict(self.query, **changes))["result"]

    @patch.object(feeds, "_read_feed", side_effect=rss)
    def test_explicit_network_scope_and_compilable_metadata_receipt(self, reader):
        for bad in ({"allow_network": "true"}, {"allow_network": False}, {"keywords": []}, {"year": True}, {"url": "https://example.org"}):
            with self.assertRaises(ResearchAgentAPIError):
                self.search(**bad)
        reader.assert_not_called()
        result = self.search()
        self.assertEqual(len(result["signals"]), 2)
        for signal in result["signals"]:
            canonical = json.dumps(signal["metadata"], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            self.assertEqual(signal["source_sha256"], hashlib.sha256(canonical.encode()).hexdigest())
            self.assertEqual(signal["concepts"], ["Agent"])
        self.assertEqual(result["coverage"][0]["entries"], 2)
        self.assertEqual(result["coverage"][0]["earliest"], "2025-11-17")
        plan = compile_frontier_plan(dict(result, domain="software engineering"))
        self.assertEqual(len(plan["review"]["signals"]), 2)
        self.assertFalse(plan["candidates"])
        self.assertFalse(plan["fixture_mode"])
        self.assertEqual(self.search(keywords=["unmentioned"])["signals"], [])
        self.assertEqual(reader.call_count, len(feeds.FEEDS))

    @patch.object(feeds, "_read_feed")
    def test_partial_outage_keeps_healthy_source(self, reader):
        def partial(url):
            if url == feeds.FEEDS[0]["url"]:
                return rss(url)
            raise TimeoutError()

        reader.side_effect = partial
        result = self.search()
        self.assertEqual([row["status"] for row in result["coverage"]], ["ok", "error"])
        self.assertEqual(len(result["signals"]), 1)

    @patch.object(feeds, "_read_feed", return_value=b"<html/>")
    def test_invalid_response_is_a_source_error(self, reader):
        result = self.search()
        self.assertTrue(all(row["status"] == "error" for row in result["coverage"]))
        self.assertFalse(result["signals"])
