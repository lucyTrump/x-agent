import unittest

from x_agent.analysis_payload import build_analysis_input


def _normalize_whitespace(value: str) -> str:
    return " ".join(str(value).split())


class AnalysisPayloadTest(unittest.TestCase):
    def test_build_analysis_input_keeps_collection_metadata(self) -> None:
        payload = build_analysis_input(
            {
                "title": "Timeline",
                "url": "https://x.com/home",
                "collectionRunId": "run-1",
                "sourceBatchIds": [1, "2", "bad"],
            },
            [
                {
                    "tweet_id": "1",
                    "handle": "alice",
                    "tweet_datetime": "",
                    "url": "https://x.com/a/status/1",
                    "content": " hello   world ",
                }
            ],
            max_tweets_hard=100,
            max_chars=100,
            normalize_whitespace=_normalize_whitespace,
        )
        self.assertEqual(payload["collection_run_id"], "run-1")
        self.assertEqual(payload["source_batch_ids"], [1, 2])
        self.assertEqual(payload["tweet_count"], 1)
        self.assertEqual(payload["tweets"][0]["content"], "hello world")

    def test_build_analysis_input_respects_char_budget(self) -> None:
        payload = build_analysis_input(
            {"title": "Timeline", "url": "https://x.com/home"},
            [
                {
                    "tweet_id": "1",
                    "handle": "alice",
                    "tweet_datetime": "",
                    "url": "https://x.com/a/status/1",
                    "content": "abcdef",
                },
                {
                    "tweet_id": "2",
                    "handle": "bob",
                    "tweet_datetime": "",
                    "url": "https://x.com/b/status/2",
                    "content": "ghijkl",
                },
            ],
            max_tweets_hard=100,
            max_chars=8,
            normalize_whitespace=_normalize_whitespace,
        )
        self.assertEqual(payload["tweet_count"], 2)
        self.assertEqual(payload["tweets"][0]["content"], "abcdef")
        self.assertEqual(payload["tweets"][1]["content"], "gh")


if __name__ == "__main__":
    unittest.main()