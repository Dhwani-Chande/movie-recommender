"""Regression checks for Model B's artifact and Recall@20 contracts."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ModelBTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def run_module(self, name, *args):
        return subprocess.run(
            [sys.executable, "-m", f"scripts.model_b.{name}", *map(str, args)],
            cwd=ROOT, text=True, capture_output=True,
        )

    def test_training_preserves_row_counts_and_valid_gzip_rankings(self):
        source = self.root / "train.csv.gz"
        with gzip.open(source, "wt") as file:
            file.write("user_id,movie_id,event_type\n1,b,watch\n1,b,watch\n2,a,watch\n3,c,watch\n2,z,rating\n2,bad/movie,watch\n")
        model_path = self.root / "model.json.gz"
        result = self.run_module("train", "--train", source, "--output", model_path)
        self.assertEqual(result.returncode, 0, result.stderr)
        with gzip.open(model_path, "rt") as file:
            model = json.load(file)
        self.assertEqual(model["popular_movies"], ["b", "a", "c"])
        self.assertEqual(model["recommendations"]["1"], ["a", "c"])
        self.assertEqual(model["training_rows"], 4)
        self.assertIn("Training + export seconds:", result.stdout)

    def test_exhausted_catalog_keeps_nonempty_fallback_and_rejects_large_limit(self):
        source = self.root / "train.csv"
        source.write_text("user_id,movie_id\n1,a\n")
        output = self.root / "model.json"
        result = self.run_module("train", "--train", source, "--output", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(output.read_text())["recommendations"]["1"], ["a"])
        invalid = self.run_module("train", "--train", source, "--limit", 21)
        self.assertNotEqual(invalid.returncode, 0)

    def evaluate_fixture(self, model, train, test):
        train_path, test_path = self.root / "train.csv", self.root / "test.csv"
        train_path.write_text("user_id,movie_id\n" + train)
        test_path.write_text("user_id,movie_id\n" + test)
        model_path = self.root / "model.json.gz"
        with gzip.open(model_path, "wt") as file:
            json.dump(model, file)
        output = self.root / "metrics.json"
        result = self.run_module("evaluate", "--train", train_path, "--test", test_path, "--model", model_path, "--output", output)
        return result, json.loads(output.read_text()) if output.exists() else None

    def test_rank_21_does_not_count_as_recall_at_20(self):
        model = {"limit": 30, "popular_movies": ["a"], "recommendations": {"1": [f"m{i}" for i in range(20)] + ["target"]}}
        result, metrics = self.evaluate_fixture(model, "1,seen\n", "1,target\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(metrics["hits"], 0)

    def test_macro_micro_seen_filter_and_cold_start(self):
        model = {"limit": 1, "popular_movies": ["a"], "recommendations": {"1": ["a", "b"]}}
        result, metrics = self.evaluate_fixture(model, "1,seen\n", "1,seen\n1,a\n1,b\n1,b\n2,a\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(metrics["relevant_user_movies"], 3)
        self.assertEqual(metrics["macro_recall_at_20"], .75)
        self.assertAlmostEqual(metrics["micro_recall_at_20"], 2 / 3)

    def test_empty_eligible_set_is_not_reported_as_zero_accuracy(self):
        model = {"popular_movies": ["a"], "recommendations": {}}
        result, metrics = self.evaluate_fixture(model, "1,a\n", "1,a\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(metrics)


if __name__ == "__main__":
    unittest.main()
