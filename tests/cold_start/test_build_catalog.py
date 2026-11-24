import gzip
import tempfile
import unittest
from pathlib import Path

from scripts.cold_start.build_catalog import build_catalog, count_viewers, extract_genres


class CountViewersTest(unittest.TestCase):
    def test_orders_by_distinct_viewers_then_movie_id(self):
        rows = [
            "user_id,movie_id,max_minute",
            "1,b+movie,5", "2,b+movie,3", "1,b+movie,9",  # repeat viewer counts once
            "3,a+movie,1", "4,a+movie,1",
            "5,c+movie,2",
            ",missing+user,1", "6,,1",
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "train.csv.gz"
            with gzip.open(path, "wt", encoding="utf-8") as handle:
                handle.write("\n".join(rows) + "\n")
            self.assertEqual(count_viewers(path), ["a+movie", "b+movie", "c+movie"])


class ExtractGenresTest(unittest.TestCase):
    def test_accepts_the_common_api_shapes(self):
        cases = {
            "names": {"genres": ["Horror", "Thriller"]},
            "objects": {"genres": [{"id": 27, "name": "Horror"}, {"id": 53, "name": "Thriller"}]},
            "string": {"genres": "Horror, Thriller"},
        }
        for name, payload in cases.items():
            with self.subTest(name):
                self.assertEqual(extract_genres(payload), ["Horror", "Thriller"])

    def test_bad_payloads_give_no_genres(self):
        for payload in [None, [], {}, {"genres": None}, {"genres": [1, {"id": 2}, " "]}]:
            with self.subTest(payload=payload):
                self.assertEqual(extract_genres(payload), [])


class BuildCatalogTest(unittest.TestCase):
    def test_keeps_popularity_order_and_skips_movies_without_genres(self):
        responses = {
            "first": {"genres": ["Comedy"]},
            "missing": None,
            "no+genres": {"genres": []},
            "second": {"genres": [{"name": "Horror"}, {"name": "Comedy"}]},
        }
        catalog = build_catalog(responses, responses.get)
        self.assertEqual(catalog["movies"], [
            {"movie_id": "first", "genres": ["Comedy"]},
            {"movie_id": "second", "genres": ["Horror", "Comedy"]},
        ])
        self.assertEqual(catalog["genres"], ["Comedy", "Horror"])


if __name__ == "__main__":
    unittest.main()
