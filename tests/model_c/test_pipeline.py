"""Test Model C data preparation, training, and evaluation."""

import csv
from contextlib import redirect_stdout
from datetime import timedelta
import gzip
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

import numpy as np
from threadpoolctl import threadpool_limits

from scripts.model_c.data import Watch, Rating, audit_test_order, read_ratings, read_watches, select_users, timestamp, validation_split
from scripts.model_c.engine import Features, build_inputs, fit, recommend, top_indices
from scripts.model_c.experiment import load_saved, run
from scripts.model_c.metrics import evaluate, metric_differences, truth_from_ratings, truth_from_watches


T = timestamp("2026-01-01T00:00:00")


def watch(user, movie, day=0, minute=10, lasts_days=0):
    first = T + timedelta(days=day)
    return Watch(user, movie, first, first + timedelta(days=lasts_days), minute)


def rating(user, movie, value, day=0):
    return Rating(user, movie, value, T + timedelta(days=day))


def archive_fixture(path, duplicate=False):
    headers_w = ["user_id", "movie_id", "max_minute", "first_ts", "last_ts"]
    headers_r = ["user_id", "movie_id", "rating", "ts"]
    train = []
    test = []
    for user, movies in (("1", ["a", "b", "c"]), ("2", ["a", "d", "e"]), ("3", ["b", "d", "f"]), ("4", ["a", "e", "f"])):
        for day, movie in enumerate(movies):
            event = watch(user, movie, day)
            train.append([user, movie, event.max_minute, event.first.isoformat(), event.last.isoformat()])
        test.append([user, "new", 20, (T + timedelta(days=5)).isoformat(), (T + timedelta(days=5)).isoformat()])
    if duplicate:
        train.append(train[0])
    ratings = [["1", "d", 5, (T + timedelta(days=1)).isoformat()], ["2", "b", 2, (T + timedelta(days=1)).isoformat()]]
    with zipfile.ZipFile(path, "w") as packed:
        for member, headers, records in (
            ("split/train_watches.csv.gz", headers_w, train),
            ("split/test_watches.csv.gz", headers_w, test),
            ("split/train_ratings.csv.gz", headers_r, ratings),
            ("split/test_ratings.csv.gz", headers_r, [["1", "new", 5, (T + timedelta(days=5)).isoformat()]]),
        ):
            text = io.StringIO()
            writer = csv.writer(text)
            writer.writerow(headers)
            writer.writerows(records)
            packed.writestr(member, gzip.compress(text.getvalue().encode()))


class DataTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.archive = Path(self.directory.name) / "data.zip"
        archive_fixture(self.archive)

    def test_subset_is_deterministic_and_user_based(self):
        self.assertEqual(select_users(self.archive, 2, "seed"), select_users(self.archive, 2, "seed"))
        users = set(select_users(self.archive, 2, "seed"))
        events = read_watches(self.archive, "split/train_watches.csv.gz", users)
        self.assertEqual(len(events), 6)
        self.assertEqual({event.user for event in events}, users)
        with self.assertRaises(ValueError):
            select_users(self.archive, 0, "seed")

    def test_all_training_users_includes_rating_only_users(self):
        text = io.StringIO()
        writer = csv.writer(text)
        writer.writerow(["user_id", "movie_id", "rating", "ts"])
        writer.writerow(["99", "rating_only", 5, T.isoformat()])
        replacement = self.archive.with_name("with_rating_user.zip")
        with zipfile.ZipFile(self.archive) as source, zipfile.ZipFile(replacement, "w") as target:
            for member in source.namelist():
                data = gzip.compress(text.getvalue().encode()) if member == "split/train_ratings.csv.gz" else source.read(member)
                target.writestr(member, data)
        self.assertEqual(select_users(replacement, None, "unused"), ["1", "2", "3", "4", "99"])
        self.assertNotIn("99", select_users(replacement, 25000, "seed"))

    def test_duplicates_rejected_not_minute_weighted(self):
        archive_fixture(self.archive, duplicate=True)
        with self.assertRaises(ValueError):
            read_watches(self.archive, "split/train_watches.csv.gz", {"1"})

    def test_validation_embargo_and_tied_watch_times(self):
        watches = [watch("1", "a"), watch("1", "b", 2), watch("1", "c", 2), watch("2", "a")]
        ratings = [rating("1", "a", 5, 1), rating("1", "b", 5, 2), rating("1", "c", 1, 3)]
        train, train_ratings, heldout, cutoffs = validation_split(watches, ratings)
        self.assertEqual({event.movie for event in heldout}, {"b", "c"})
        self.assertEqual(len(train), 2)
        self.assertEqual(len(train_ratings), 1)
        self.assertEqual(cutoffs["1"], T + timedelta(days=2))

    def test_audit_rejects_temporal_and_pair_overlap(self):
        with self.assertRaises(ValueError):
            audit_test_order([watch("1", "a")], [], [watch("1", "a", 5)], [])
        with self.assertRaises(ValueError):
            audit_test_order([watch("1", "a", 2)], [], [watch("1", "b", 1)], [])

    def test_read_ratings(self):
        ratings = read_ratings(self.archive, "split/train_ratings.csv.gz", {"1"})
        self.assertEqual(len(ratings), 1)
        self.assertEqual(ratings[0].value, 5)


class FeatureTests(unittest.TestCase):
    def test_negative_override_neutral_exclusion_and_positive_boost(self):
        inputs = build_inputs(
            [watch("1", "a"), watch("1", "b")],
            [rating("1", "a", 1), rating("1", "b", 5), rating("1", "neutral", 3)],
            ["1"], Features(engagement_weight=0),
        )
        row = inputs.confidence.toarray()[0]
        self.assertEqual(row[inputs.movie_index["a"]], -41)
        self.assertEqual(row[inputs.movie_index["b"]], 51)
        self.assertEqual(row[inputs.movie_index["neutral"]], 0)
        self.assertIn("neutral", inputs.seen["1"])
        self.assertFalse(inputs.candidates[inputs.movie_index["a"]])
        self.assertEqual(inputs.stats["negative_overrides_watch"], 1)

    def test_recency_has_seven_day_half_life(self):
        inputs = build_inputs([watch("1", "old"), watch("1", "new", 7)], [], ["1"], Features(engagement_weight=0))
        row = inputs.confidence.toarray()[0]
        self.assertEqual(row[inputs.movie_index["old"]], 6)
        self.assertEqual(row[inputs.movie_index["new"]], 11)

    def test_future_engagement_summary_not_used(self):
        inputs = build_inputs([watch("1", "a", minute=90, lasts_days=4)], [], ["1"], Features())
        self.assertEqual(inputs.confidence[0, 0], 11)
        self.assertEqual(inputs.stats["engagement_summaries_embargoed"], 1)
        eligible = build_inputs([watch("1", "a", minute=900)], [], ["1"], Features())
        self.assertEqual(eligible.confidence[0, 0], 13.5)

    def test_validation_cutoff_rejects_late_rating(self):
        with self.assertRaises(ValueError):
            build_inputs([watch("1", "a")], [rating("1", "b", 5, 3)], ["1"], Features(), {"1": T + timedelta(days=2)})

    def test_invalid_features_and_duplicate_interactions(self):
        for kwargs in ({"confidence_scale": -1}, {"rating_weight": float("nan")}, {"half_life_days": 0}):
            with self.assertRaises(ValueError):
                Features(**kwargs)
        with self.assertRaises(ValueError):
            build_inputs([watch("1", "a"), watch("1", "a")], [], ["1"], Features())


class RankingTests(unittest.TestCase):
    def test_user_without_positive_evidence_gets_seen_filtered_fallback(self):
        inputs = build_inputs(
            [watch("1", "a"), watch("2", "a"), watch("2", "b")],
            [rating("1", "a", 1)], ["1", "2"], Features(),
        )
        model = SimpleNamespace(user_factors=np.zeros((2, 2)), item_factors=np.zeros((2, 2)))
        self.assertNotIn("1", inputs.positive_users)
        self.assertEqual(recommend(model, inputs, ["1"])["1"], ["b"])

    def test_exact_top_k_with_boundary_ties(self):
        scores = np.array([0.5, 0.9, 0.5, 0.5, -np.inf])
        self.assertEqual(top_indices(scores, 2).tolist(), [1, 0])
        self.assertEqual(top_indices(np.array([-np.inf]), 20).tolist(), [])

    def test_seen_filter_and_unknown_user_fallback(self):
        inputs = build_inputs([watch("1", "a"), watch("2", "b"), watch("2", "c")], [rating("1", "d", 3)], ["1", "2"], Features())
        model = SimpleNamespace(user_factors=np.array([[1.0], [1.0]]), item_factors=np.array([[100.0], [2.0], [3.0], [200.0]]))
        rankings = recommend(model, inputs, ["1", "999"])
        self.assertEqual(rankings["1"], ["c", "b"])
        self.assertEqual(rankings["999"], ["a", "b", "c"])

    def test_macro_recall_ndcg_and_unretrievable_targets(self):
        rankings = {"1": ["a"], "2": ["b"]}
        truth = {"1": {"a"}, "2": {"b", "c", "d"}}
        result = evaluate(rankings, truth, {}, {"a", "b"})
        self.assertAlmostEqual(result["macro_recall_at_20"], 2 / 3)
        self.assertEqual(result["micro_recall_at_20"], 0.5)
        self.assertEqual(result["unretrievable_target_pairs"], 2)
        self.assertEqual(result["users_with_hit"], 2)
        self.assertEqual(result["hit_rate_at_20"], 1)
        earlier = evaluate({"1": ["a", "x"]}, {"1": {"a"}}, {}, {"a", "x"})
        later = evaluate({"1": ["x", "a"]}, {"1": {"a"}}, {}, {"a", "x"})
        self.assertGreater(earlier["macro_ndcg_at_20"], later["macro_ndcg_at_20"])

    def test_hit_rate_counts_users_instead_of_relevant_movies(self):
        result = evaluate(
            {"1": ["a", "b"], "2": ["x"], "3": []},
            {"1": {"a", "b", "c"}, "2": {"d"}, "3": {"seen"}},
            {"3": {"seen"}}, {"a", "b", "c", "d", "x"},
        )
        self.assertEqual(result["users_evaluated"], 2)
        self.assertEqual(result["users_with_hit"], 1)
        self.assertEqual(result["hit_rate_at_20"], 0.5)
        self.assertAlmostEqual(result["macro_recall_at_20"], 1 / 3)

    def test_hit_rate_matches_recall_with_one_target_per_user(self):
        result = evaluate({"1": ["a"], "2": ["x"]}, {"1": {"a"}, "2": {"b"}}, {}, {"a", "b", "x"})
        self.assertEqual(result["hit_rate_at_20"], result["macro_recall_at_20"])

    def test_recorded_metric_checks_allow_new_metrics_and_updated_descriptions(self):
        recorded = {"watch": {"hits": 2, "macro_recall_at_20": 0.5}, "note": "older description"}
        current = {"watch": {"hits": 2, "macro_recall_at_20": 0.5, "hit_rate_at_20": 1.0}}
        self.assertEqual(metric_differences(current, recorded), [])
        current["watch"]["hits"] = 3
        self.assertEqual(metric_differences(current, recorded), ["watch.hits"])
        del current["watch"]["hits"]
        self.assertEqual(metric_differences(current, recorded), ["watch.hits"])

    def test_recorded_metrics_allow_rounding_but_detect_real_changes(self):
        recorded = {"hits": 8712, "macro_recall_at_20": 0.038209583287298975}
        current = {"hits": 8712, "macro_recall_at_20": 0.038209583287298524}
        self.assertEqual(metric_differences(current, recorded), [])
        current["macro_recall_at_20"] = 0.0383
        self.assertEqual(metric_differences(current, recorded), ["macro_recall_at_20"])
        current = {"hits": 8713, "macro_recall_at_20": recorded["macro_recall_at_20"]}
        self.assertEqual(metric_differences(current, recorded), ["hits"])

    def test_duplicates_do_not_weight_labels(self):
        truth = truth_from_watches([watch("1", "a"), watch("1", "a", 2)])
        self.assertEqual(truth, {"1": {"a"}})
        self.assertEqual(truth_from_ratings([rating("1", "a", 5), rating("1", "b", 2)]), {"1": {"a"}})
        result = evaluate({"1": []}, {"1": {"a"}}, {"1": {"a"}}, {"a"})
        self.assertIsNone(result["macro_recall_at_20"])
        self.assertIsNone(result["hit_rate_at_20"])
        self.assertEqual(result["excluded_already_seen_targets"], 1)
        with self.assertRaises(ValueError):
            evaluate({"1": ["a", "a"]}, {"1": {"a"}}, {}, {"a"})

    def test_can_fit_real_als_on_tiny_matrix(self):
        inputs = build_inputs([watch("1", "a"), watch("1", "b"), watch("2", "b"), watch("2", "c")], [], ["1", "2"], Features())
        with threadpool_limits(limits=1):
            model = fit(inputs, 4, 0.1, 3, 1, 42)
            rankings = recommend(model, inputs, inputs.users)
        self.assertEqual(model.user_factors.shape, (2, 4))
        self.assertEqual(rankings["1"], ["c"])
        self.assertEqual(rankings["2"], ["a"])


class ExperimentTests(unittest.TestCase):
    def test_end_to_end_export_reload_and_test_embargo(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "data.zip"
            output = Path(directory) / "run"
            model_dir = Path(directory) / "models"
            archive_fixture(archive)
            import scripts.model_c.experiment as experiment
            actual_reader = experiment.read_watches
            test_reads = []

            def inspect_read(path, member, users):
                if member.startswith("split/test"):
                    self.assertEqual(fitter.call_count, 2)
                    test_reads.append(member)
                return actual_reader(path, member, users)

            with patch("scripts.model_c.experiment.fit", wraps=experiment.fit) as fitter, patch("scripts.model_c.experiment.read_watches", side_effect=inspect_read):
                report = run(archive, model_dir, output, user_count=4, factors=4, iterations=2, threads=1, tune=False)
            self.assertTrue(test_reads)
            self.assertEqual(report["data"]["selected_users"], 4)
            self.assertEqual(report["test"]["watch"]["unretrievable_target_pairs"], 4)
            self.assertEqual(report["test"]["watch"]["macro_recall_at_20"], 0)
            self.assertEqual([path.name for path in output.iterdir()], ["metrics.json"])
            self.assertTrue((model_dir / "metadata.json").is_file())
            model, inputs = load_saved(model_dir)
            with gzip.open(model_dir / "model_c.json.gz", "rt") as handle:
                exported = json.load(handle)
            with threadpool_limits(limits=1):
                self.assertEqual(recommend(model, inputs, inputs.users), exported["recommendations"])
            from service import create_app
            client = create_app(model_dir / "model_c.json.gz").test_client()
            self.assertEqual(client.get("/recommend/1").status_code, 200)
            self.assertEqual(client.get("/recommend/999").status_code, 200)
            from scripts.model_c.evaluate import main as evaluate_main
            evaluation_path = output / "reevaluation.json"
            with patch("sys.argv", ["evaluate", "--data-zip", str(archive), "--model-dir", str(model_dir), "--results-dir", str(output), "--output", str(evaluation_path)]):
                with redirect_stdout(io.StringIO()):
                    evaluate_main()
            reevaluated = json.loads(evaluation_path.read_text())
            self.assertEqual(reevaluated["watch"]["hit_rate_at_20"], 0)
            with self.assertRaises(FileExistsError):
                run(archive, model_dir, output)


class TrainCliTests(unittest.TestCase):
    def test_full_data_cli_passes_separate_model_and_results_directories(self):
        from scripts.model_c.train import main
        argv = ["train", "--data-zip", "snapshot.zip", "--model-dir", "models/model_c/run", "--results-dir", "results/model_c/run", "--all-users", "--no-tune", "--threads", "4"]
        with patch("sys.argv", argv), patch("scripts.model_c.train.run") as runner:
            main()
        args = runner.call_args.args
        self.assertEqual(args[:4], (Path("snapshot.zip"), Path("models/model_c/run"), Path("results/model_c/run"), None))
        self.assertEqual(args[9], 4)
        self.assertFalse(args[-1])

    def test_subset_cli_defaults(self):
        from scripts.model_c.train import main
        argv = ["train", "--data-zip", "snapshot.zip", "--model-dir", "models/model_c/run", "--results-dir", "results/model_c/run"]
        with patch("sys.argv", argv), patch("scripts.model_c.train.run") as runner:
            main()
        self.assertEqual(runner.call_args.args[3], 25000)
        self.assertTrue(runner.call_args.args[-1])


if __name__ == "__main__":
    unittest.main()
