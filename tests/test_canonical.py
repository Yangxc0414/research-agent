import unittest

from research_agent.canonical import canonical_sha256


class CanonicalJsonTest(unittest.TestCase):
    def test_integral_floats_survive_javascript_json_round_trip(self):
        value = {"score": 1.0, "nested": [2.0, 0.5]}
        javascript_round_trip = {"score": 1, "nested": [2, 0.5]}
        self.assertEqual(canonical_sha256(value), canonical_sha256(javascript_round_trip))

    def test_non_integral_floats_remain_distinct(self):
        self.assertNotEqual(canonical_sha256({"score": 1.0}), canonical_sha256({"score": 1.5}))


if __name__ == "__main__":
    unittest.main()
