import unittest

from x_agent.analysis_runtime import analyze_ingest_batch


class AnalysisRuntimeTest(unittest.TestCase):
    def test_analyze_ingest_batch_success_flow(self) -> None:
        saved = []
        result = analyze_ingest_batch(
            {"collectionRunId": "run-1"},
            [{"tweet_id": "1", "content": "hello"}],
            12,
            build_analysis_input=lambda metadata, rows: {"tweet_count": 1, "tweets": rows},
            analysis_user_prompt=lambda payload, metadata: "prompt",
            call_analysis_model=lambda prompt_text, metadata: ({"executive_summary": "summary"}, "raw"),
            save_analysis_run=lambda **kwargs: saved.append(kwargs) or 8,
            mark_tweets_analyzed=lambda tweet_ids, analysis_run_id: 1,
            push_analysis_to_telegram=lambda **kwargs: {"telegramStatus": "sent", "telegramError": ""},
        )

        self.assertEqual(result["analysisStatus"], "success")
        self.assertEqual(result["analysisRunId"], 8)
        self.assertEqual(saved[0]["status"], "success")

    def test_analyze_ingest_batch_failed_flow_saves_failed_run(self) -> None:
        saved = []
        result = analyze_ingest_batch(
            {"collectionRunId": "run-2"},
            [{"tweet_id": "1", "content": "hello"}],
            12,
            build_analysis_input=lambda metadata, rows: {"tweet_count": 1, "tweets": rows},
            analysis_user_prompt=lambda payload, metadata: "prompt",
            call_analysis_model=lambda prompt_text, metadata: (_ for _ in ()).throw(RuntimeError("boom")),
            save_analysis_run=lambda **kwargs: saved.append(kwargs) or 9,
            mark_tweets_analyzed=lambda tweet_ids, analysis_run_id: 0,
            push_analysis_to_telegram=lambda **kwargs: {"telegramStatus": "sent", "telegramError": ""},
        )

        self.assertEqual(result["analysisStatus"], "failed")
        self.assertEqual(result["analysisRunId"], 9)
        self.assertEqual(saved[0]["status"], "failed")


if __name__ == '__main__':
    unittest.main()
