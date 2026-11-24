import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.cold_start.llm import GenreResult
from scripts.cold_start.store import ColdStartStore
from service import create_app

MODEL = {
    "limit": 20,
    "recommendations": {"1": ["known+pick"]},
    "popular_movies": ["popular+comedy", "scary+one", "love+story"],
}
CATALOG = [
    {"movie_id": "popular+comedy", "genres": ["Comedy"]},
    {"movie_id": "scary+one", "genres": ["Horror"]},
    {"movie_id": "love+story", "genres": ["Romance"]},
]


def horror_fan(text, allowed):
    return GenreResult(["Horror"] if "horror" in text.lower() else [])


class ServiceHookupTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.model_path = Path(directory.name) / "model.json"
        self.model_path.write_text(json.dumps(MODEL), encoding="utf-8")
        self.store = ColdStartStore(CATALOG, popular=MODEL["popular_movies"], analyze=horror_fan)
        self.addCleanup(self.store.close)
        self.client = create_app(self.model_path, cold_start=self.store).test_client()

    def get(self, user_id):
        response = self.client.get(f"/recommend/{user_id}")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True).split(",")

    def test_known_users_still_get_the_model_list(self):
        self.store.add_description("1", "horror").result(timeout=5)
        self.assertEqual(self.get("1"), ["known+pick"])

    def test_unknown_user_without_description_gets_popular_movies(self):
        self.assertEqual(self.get("2"), MODEL["popular_movies"])

    def test_unknown_user_with_description_gets_cold_start_list(self):
        self.store.add_description("3", "I love horror").result(timeout=5)
        self.assertEqual(self.get("3")[0], "scary+one")

    def test_unusable_description_keeps_the_fallback(self):
        self.store.add_description("4", "I like long walks").result(timeout=5)
        self.assertEqual(self.get("4"), MODEL["popular_movies"])

    def test_missing_catalog_disables_cold_start_without_breaking_service(self):
        with mock.patch.dict(os.environ, {"COLD_START_CATALOG": "/nonexistent/catalog.json"}):
            app = create_app(self.model_path)
        self.assertIsNone(app.config["COLD_START"])
        response = app.test_client().get("/recommend/5")
        self.assertEqual(response.get_data(as_text=True).split(","), MODEL["popular_movies"])


if __name__ == "__main__":
    unittest.main()
