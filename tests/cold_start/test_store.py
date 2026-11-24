import json
import tempfile
import threading
import unittest
from pathlib import Path

from scripts.cold_start.llm import GenreResult
from scripts.cold_start.store import ColdStartStore

CATALOG = [
    {"movie_id": "popular+comedy", "genres": ["Comedy"]},
    {"movie_id": "scary+one", "genres": ["Horror"]},
    {"movie_id": "love+story", "genres": ["Romance"]},
]
KEYWORDS = {"horror": "Horror", "romance": "Romance", "comedy": "Comedy"}


def keyword_analyze(text, allowed):
    """Stand-in for the LLM that picks genres named in the text."""
    genres = [genre for word, genre in KEYWORDS.items() if word in text.lower() and genre in allowed]
    return GenreResult(genres, prompt_tokens=100, completion_tokens=5)


class ColdStartStoreTest(unittest.TestCase):
    def make_store(self, analyze=keyword_analyze):
        store = ColdStartStore(CATALOG, popular=["extra"], analyze=analyze, limit=3)
        self.addCleanup(store.close)
        return store

    def test_unknown_user_has_no_ranking(self):
        self.assertIsNone(self.make_store().rank("1"))

    def test_described_users_get_their_own_rankings(self):
        store = self.make_store()
        store.add_description("1", "I love horror").result(timeout=5)
        store.add_description("2", "Romance please").result(timeout=5)
        self.assertEqual(store.rank("1")[0], "scary+one")
        self.assertEqual(store.rank("2")[0], "love+story")
        self.assertEqual(len(store.rank("1")), 3)

    def test_description_without_usable_genres_falls_back(self):
        store = self.make_store()
        store.add_description("1", "I like long walks").result(timeout=5)
        self.assertIsNone(store.rank("1"))

    def test_analysis_errors_fall_back_and_are_counted(self):
        def failing(text, allowed):
            raise RuntimeError("provider down")

        store = self.make_store(failing)
        store.add_description("1", "horror").result(timeout=5)
        self.assertIsNone(store.rank("1"))
        self.assertEqual(store.usage()["failures"], 1)

    def test_known_or_pending_users_are_not_reanalyzed(self):
        release = threading.Event()
        calls = []

        def slow(text, allowed):
            calls.append(text)
            release.wait(5)
            return keyword_analyze(text, allowed)

        store = self.make_store(slow)
        first = store.add_description("1", "horror")
        self.assertIsNone(store.add_description("1", "horror again"))  # still pending
        release.set()
        first.result(timeout=5)
        self.assertIsNone(store.add_description("1", "comedy"))  # already known
        self.assertEqual(calls, ["horror"])

    def test_rank_excludes_movies_the_user_has_seen(self):
        store = self.make_store()
        store.add_description("1", "horror").result(timeout=5)
        self.assertNotIn("scary+one", store.rank("1", exclude=["scary+one"]))

    def test_usage_totals_tokens_for_cost_reporting(self):
        store = self.make_store()
        store.add_description("1", "horror").result(timeout=5)
        store.add_description("2", "comedy").result(timeout=5)
        self.assertEqual(store.usage(), {"calls": 2, "failures": 0, "prompt_tokens": 200, "completion_tokens": 10})

    def test_from_file_loads_catalog_and_genres(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.json"
            path.write_text(json.dumps({"genres": ["Horror"], "movies": CATALOG}), encoding="utf-8")
            store = ColdStartStore.from_file(path, analyze=keyword_analyze)
        self.addCleanup(store.close)
        self.assertEqual(store.genres, ["Horror"])
        store.add_description("1", "horror and romance").result(timeout=5)
        self.assertEqual(store.genres_for("1"), ["Horror"])  # Romance is not in this catalog

    def test_from_file_rejects_malformed_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.json"
            path.write_text(json.dumps({"movies": [{"title": "no id"}]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                ColdStartStore.from_file(path)


if __name__ == "__main__":
    unittest.main()
