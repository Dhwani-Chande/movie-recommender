import unittest

from scripts.cold_start.rank import rank_for_genres

CATALOG = [  # descending popularity
    {"movie_id": "popular+comedy", "genres": ["Comedy"]},
    {"movie_id": "big+action", "genres": ["Action", "Thriller"]},
    {"movie_id": "scary+one", "genres": ["Horror"]},
    {"movie_id": "romcom", "genres": ["Comedy", "Romance"]},
    {"movie_id": "scary+thriller", "genres": ["Horror", "Thriller"]},
    {"movie_id": "love+story", "genres": ["Romance", "Drama"]},
]


class RankForGenresTest(unittest.TestCase):
    def test_different_preferences_give_different_lists(self):
        horror = rank_for_genres(["Horror"], CATALOG, limit=3)
        romance = rank_for_genres(["Romance"], CATALOG, limit=3)
        self.assertEqual(horror[:2], ["scary+one", "scary+thriller"])
        self.assertEqual(romance[:2], ["romcom", "love+story"])
        self.assertNotEqual(horror, romance)

    def test_more_matching_genres_rank_higher(self):
        ranked = rank_for_genres(["Horror", "Thriller"], CATALOG, limit=3)
        self.assertEqual(ranked, ["scary+thriller", "big+action", "scary+one"])

    def test_genre_matching_ignores_case(self):
        self.assertEqual(rank_for_genres(["horror"], CATALOG, limit=1), ["scary+one"])

    def test_pads_with_catalog_then_popular_movies(self):
        ranked = rank_for_genres(["Western"], CATALOG, popular=["extra+1", "popular+comedy", "extra+2"], limit=8)
        self.assertEqual(ranked, [entry["movie_id"] for entry in CATALOG] + ["extra+1", "extra+2"])

    def test_excluded_movies_never_appear(self):
        ranked = rank_for_genres(["Horror"], CATALOG, exclude=["scary+one"], limit=20)
        self.assertNotIn("scary+one", ranked)
        self.assertEqual(ranked[0], "scary+thriller")

    def test_output_is_unique_and_limited(self):
        popular = [f"movie+{index}" for index in range(40)]
        ranked = rank_for_genres(["Comedy"], CATALOG, popular=popular)
        self.assertEqual(len(ranked), 20)
        self.assertEqual(len(set(ranked)), 20)

    def test_no_preferences_keeps_popularity_order(self):
        self.assertEqual(rank_for_genres([], CATALOG, limit=2), ["popular+comedy", "big+action"])


if __name__ == "__main__":
    unittest.main()
