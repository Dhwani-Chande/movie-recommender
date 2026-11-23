"""Regression checks for the Model A training, evaluation, and release handoff."""

import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

from scipy.sparse import csr_matrix

from scripts.model_a.data import load_watch_history
from scripts.model_a.evaluate import evaluate_model
from scripts.model_a.save import save_model
from scripts.model_a.train import generate_recommendations
from service import create_app, load_model


ROOT = Path(__file__).resolve().parents[1]


def write_split(path, pairs, timestamp):
    with gzip.open(path, "wt", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("user_id", "movie_id", "max_minute", "first_ts", "last_ts"))
        for user, movie in pairs:
            writer.writerow((user, movie, 0, timestamp, timestamp))


class ModelAUnitTests(unittest.TestCase):
    def test_split_reader_deduplicates_watches_and_rejects_invalid_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.csv"
            path.write_text("user_id,movie_id,event_type\n1,a,watch\n1,a,watch\n1,b,rating\n")
            self.assertEqual(load_watch_history(path), {"1": {"a"}})
            path.write_text("user_id,title\n1,a\n")
            with self.assertRaisesRegex(ValueError, "movie_id"):
                load_watch_history(path)

    def test_interrupted_export_leaves_previous_model_servable(self):
        def interrupted_rankings():
            yield "1", ["new"]
            raise RuntimeError("ranking interrupted")

        with tempfile.TemporaryDirectory() as tmp:
            model_path = Path(tmp) / "model.json.gz"
            save_model(model_path, ["old"], [("1", ["old"])])
            original = model_path.read_bytes()
            with self.assertRaisesRegex(RuntimeError, "ranking interrupted"):
                save_model(model_path, ["new"], interrupted_rankings())
            self.assertEqual(model_path.read_bytes(), original)
            self.assertEqual(load_model(model_path)[0]["recommendations"], {"1": ["old"]})

    def test_hybrid_scores_filter_seen_and_break_ties_by_movie_id(self):
        movies = ["seen", "popular", "similar", "b-tie", "a-tie"]
        watched = csr_matrix([[1, 0, 0, 0, 0]])
        similarity = Mock()
        similarity.recommend.return_value = ([0, 2], [1.0, 1.0])
        ranked = generate_recommendations(
            similarity, watched, movies, [1.0, 1.0, 0.8, 0.5, 0.5],
            list(range(len(movies))), 0,
        )
        # 75% * 0.8 + 25% * 1 beats the unboosted popularity score of 0.75.
        self.assertEqual(ranked, ["similar", "popular", "a-tie", "b-tie"])

    def test_per_user_recall_fallback_and_top_20_cutoff(self):
        model = {
            "popular_movies": ["popular"],
            "recommendations": {"1": ["hit", *[f"other-{i}" for i in range(19)], "rank-21"]},
        }
        train = {"1": {"seen"}, "3": {"seen"}}
        test = {
            "1": {"seen", "hit", "rank-21", "missing"},
            "2": {"popular"},
            "3": {"seen"},
        }
        metrics = evaluate_model(model, train, test)
        # User 1 recovers 1 of 3 unseen targets. User 2 recovers 1 of 1 via
        # the fallback. User 3 has no unseen targets and contributes no weight.
        self.assertEqual(metrics["users_evaluated"], 2)
        self.assertEqual(metrics["hits"], 2)
        self.assertEqual(metrics["relevant_user_movies"], 4)
        self.assertAlmostEqual(metrics["macro_recall_at_20"], (1 / 3 + 1) / 2)
        self.assertEqual(metrics["micro_recall_at_20"], 2 / 4)


class ModelARetrainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.train = self.work / "train_watches.csv.gz"
        self.test = self.work / "test_watches.csv.gz"
        self.candidate = self.work / "candidate"

        # Overlapping histories give the real BM25 trainer enough candidates
        # for its 100-neighbor configuration. "popular" has the most viewers.
        pairs = []
        for i in range(110):
            titles = [f"film-{(i + offset) % 110:03d}" for offset in (0, 2, 4)]
            if i % 2 == 0:
                titles.append("popular")
            pairs.extend((str(i + 1), title) for title in titles)
        write_split(self.train, pairs, "2026-11-18T10:00:00")

    def run_retrain(self):
        return subprocess.run(
            [str(ROOT / "retrain.sh"), str(self.train), str(self.test), str(self.candidate)],
            cwd=self.work, env={**os.environ, "PYTHON": sys.executable},
            capture_output=True, text=True, timeout=60,
        )

    def test_retrain_creates_a_servable_candidate_and_preserves_it_on_retry(self):
        write_split(self.test, [("1", "film-001"), ("999", "popular")], "2026-11-19T10:00:00")
        run = self.run_retrain()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

        manifest = json.loads((self.candidate / "manifest.json").read_text())
        metrics = json.loads((self.candidate / "metrics.json").read_text())
        self.assertEqual(metrics["users_evaluated"], 2)
        self.assertEqual(metrics["relevant_user_movies"], 2)
        self.assertGreaterEqual(metrics["hits"], 1)  # Unknown user watches the most popular movie.
        for label, path in (("train", self.train), ("test", self.test)):
            expected_digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(manifest["inputs"][label]["sha256"], expected_digest)
        self.assertEqual(manifest["inputs"]["train"]["latest_first_watch_utc"], "2026-11-18T10:00:00+00:00")
        self.assertEqual(manifest["inputs"]["test"]["latest_first_watch_utc"], "2026-11-19T10:00:00+00:00")

        artifact = self.candidate / "model_a.json.gz"
        model, digest = load_model(artifact)
        self.assertEqual(manifest["model"]["sha256"], digest)
        self.assertEqual(model["popular_movies"][0], "popular")
        client = create_app(artifact).test_client()
        expected_lists = {"1": model["recommendations"]["1"], "999": model["popular_movies"]}
        for user, expected in expected_lists.items():
            with self.subTest(user=user):
                response = client.get("/recommend/" + user)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["X-Model-SHA256"], digest)
                self.assertEqual(response.get_data(as_text=True), ",".join(expected))
                self.assertEqual(len(set(expected)), 20)
                self.assertEqual(len(expected), 20)
        seen = {"popular", "film-000", "film-002", "film-004"}
        self.assertTrue(seen.isdisjoint(model["recommendations"]["1"]))

        retry = self.run_retrain()
        self.assertNotEqual(retry.returncode, 0, retry.stdout)
        self.assertEqual(hashlib.sha256(artifact.read_bytes()).hexdigest(), digest)
        self.assertEqual(json.loads((self.candidate / "manifest.json").read_text()), manifest)

    def test_no_eligible_test_targets_do_not_publish_a_candidate(self):
        write_split(self.test, [("1", "popular")], "2026-11-19T10:00:00")
        run = self.run_retrain()
        self.assertNotEqual(run.returncode, 0, run.stdout)
        self.assertIn("no eligible test users", run.stderr)
        self.assertFalse(self.candidate.exists(), "An unevaluated model was published")


if __name__ == "__main__":
    unittest.main()
