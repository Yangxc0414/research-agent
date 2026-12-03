import unittest
from unittest.mock import Mock

from research_agent.adapters.ccf_publication import ccf_verifier


class PublicationPriorityTest(unittest.TestCase):
    def test_title_and_doi_must_match_publisher_record(self):
        paper = {"doi": "10.1234/example", "title": "Archive Retrieval Under Fixed Conditions"}
        record = {"DOI": paper["doi"], "title": [paper["title"]], "type": "journal-article",
                  "container-title": ["IEEE Transactions on Software Engineering"]}
        verify = ccf_verifier(fetch=Mock(return_value=record))
        self.assertEqual(verify(paper)["status"], "verified_ccf_a")
        self.assertEqual(verify(dict(paper, title="Other work"))["status"], "publication_unverified")

    def test_conference_requires_full_paper_type_and_excludes_workshop(self):
        paper = {"doi": "10.1234/example", "title": "Archive Retrieval"}
        record = {"DOI": paper["doi"], "title": [paper["title"]], "type": "proceedings-article",
                  "container-title": ["Proceedings"], "event": {"acronym": "ICSE"}}
        self.assertEqual(ccf_verifier(fetch=Mock(return_value=record))(paper)["status"], "ccf_a_track_unverified")
        record["assertion"] = [{"name": "paper type", "value": "Full Paper"}]
        self.assertEqual(ccf_verifier(fetch=Mock(return_value=record))(paper)["status"], "verified_ccf_a")
        record["container-title"] = ["ICSE Workshop"]
        self.assertEqual(ccf_verifier(fetch=Mock(return_value=record))(paper)["status"], "ccf_a_track_unverified")

    def test_missing_doi_and_transport_failure_keep_candidate_available(self):
        fetch = Mock(side_effect=TimeoutError)
        verify = ccf_verifier(fetch=fetch)
        self.assertEqual(verify({"title": "No DOI"})["status"], "doi_unavailable")
        fetch.assert_not_called()
        self.assertEqual(verify({"title": "Lookup unavailable", "doi": "10.1234/retry"})["status"], "lookup_unavailable")
