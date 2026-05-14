import os
import tempfile
import unittest
from pathlib import Path

from x_agent.repositories.airdrop_publish_repository import (
    list_airdrop_posted_to_x_at,
    load_airdrop_publish_state,
    upsert_airdrop_publish_state,
)


class AirdropPublishRepositoryTest(unittest.TestCase):
    def setUp(self) -> None:
        fd, self.db_path = tempfile.mkstemp(suffix="-airdrop-publish.db")
        os.close(fd)
        self.path = Path(self.db_path)

    def tearDown(self) -> None:
        try:
            os.remove(self.db_path)
        except OSError:
            pass

    def test_roundtrip_rank_draft_clear(self) -> None:
        ts = "2026-01-01T00:00:00Z"
        rank = {"recommended_count": 2, "selected_items": [{"project": "A"}], "ranked_indices": [0, 1]}
        upsert_airdrop_publish_state(self.path, analysis_run_id=7, rank=rank, clear_draft=False, updated_at=ts)
        st = load_airdrop_publish_state(self.path, analysis_run_id=7)
        self.assertIsNotNone(st)
        assert st is not None
        self.assertEqual(st["rank"]["recommended_count"], 2)
        draft = {"main_tweet": "hello", "thread": ["b"], "hashtags_line": "#x"}
        upsert_airdrop_publish_state(self.path, analysis_run_id=7, draft=draft, clear_draft=False, updated_at=ts)
        st2 = load_airdrop_publish_state(self.path, analysis_run_id=7)
        assert st2 is not None
        self.assertEqual(st2["draft"]["main_tweet"], "hello")
        self.assertEqual(st2["rank"]["recommended_count"], 2)
        upsert_airdrop_publish_state(
            self.path,
            analysis_run_id=7,
            rank={"recommended_count": 1, "selected_items": [{"project": "B"}], "ranked_indices": [0]},
            clear_draft=True,
            updated_at=ts,
        )
        st3 = load_airdrop_publish_state(self.path, analysis_run_id=7)
        assert st3 is not None
        self.assertEqual(st3["draft"], {})

    def test_posted_to_x_persists_when_updating_draft(self) -> None:
        ts = "2026-02-01T00:00:00Z"
        upsert_airdrop_publish_state(
            self.path,
            analysis_run_id=11,
            rank={"recommended_count": 1, "selected_items": [{"project": "A"}], "ranked_indices": [0]},
            clear_draft=False,
            updated_at=ts,
        )
        upsert_airdrop_publish_state(
            self.path,
            analysis_run_id=11,
            posted_to_x_at="2026-02-02T12:00:00Z",
            updated_at=ts,
        )
        upsert_airdrop_publish_state(
            self.path,
            analysis_run_id=11,
            draft={"full_text": "hello"},
            clear_draft=False,
            updated_at=ts,
        )
        st = load_airdrop_publish_state(self.path, analysis_run_id=11)
        assert st is not None
        self.assertEqual(st["draft"].get("full_text"), "hello")
        self.assertEqual(st.get("posted_to_x_at"), "2026-02-02T12:00:00Z")

    def test_list_posted_map(self) -> None:
        ts = "2026-03-01T00:00:00Z"
        upsert_airdrop_publish_state(self.path, analysis_run_id=3, posted_to_x_at="2026-03-02T01:00:00Z", updated_at=ts)
        upsert_airdrop_publish_state(self.path, analysis_run_id=4, draft={"full_text": "x"}, clear_draft=False, updated_at=ts)
        m = list_airdrop_posted_to_x_at(self.path, analysis_run_ids=[3, 4, 99])
        self.assertEqual(m.get(3), "2026-03-02T01:00:00Z")
        self.assertNotIn(4, m)
        self.assertNotIn(99, m)


if __name__ == "__main__":
    unittest.main()
