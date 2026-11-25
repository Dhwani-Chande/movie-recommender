import gzip
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from scripts.cold_start.llm import GenreResult
from scripts.online_eval.cost import build_report, count_traffic, known_users, llm_cost_per_call, measure_llm_tokens

REQUESTS = [
    "ts,user_id,server,status,results,response_time",
    '2026-10-24T10:00:00,9,vm:8082,200,"a",40',              # before start
    '2026-10-25T19:00:00,1,vm:8082,200,"a",40',              # known user
    '2026-10-25T19:10:00,2,vm:8082,200,"pop",40',            # new user, day 1
    '2026-10-25T20:00:00,2,vm:8082,200,"pop",40',            # same user again
    '2026-10-26T08:00:00,3,vm:8082,0,"Connection reset",800',  # new user, day 2 (any status counts)
]


class CostTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.requests = Path(directory.name) / "requests.csv.gz"
        with gzip.open(self.requests, "wt", encoding="utf-8") as handle:
            handle.write("\n".join(REQUESTS) + "\n")
        self.model = Path(directory.name) / "model.json.gz"
        with gzip.open(self.model, "wt", encoding="utf-8") as handle:
            json.dump({"recommendations": {"1": ["a"]}, "popular_movies": ["pop"]}, handle)

    def test_known_users_come_from_the_model(self):
        self.assertEqual(known_users(self.model), {"1"})

    def test_count_traffic_finds_new_users_by_first_day(self):
        traffic = count_traffic(self.requests, {"1"}, datetime(2026, 10, 25, 18, 45, 53))
        self.assertEqual(traffic["requests"], 4)
        self.assertEqual(traffic["active_hours"], 3)
        self.assertEqual(traffic["new_users"], 2)
        self.assertEqual(traffic["new_users_per_day"], {"2026-10-25": 1, "2026-10-26": 1})

    def test_llm_cost_uses_per_million_prices(self):
        self.assertAlmostEqual(llm_cost_per_call(1_000_000, 0, 0.075, 0.30), 0.075)
        self.assertAlmostEqual(llm_cost_per_call(178, 40, 0.075, 0.30), 0.00002535)

    def test_report_combines_serving_and_llm_costs(self):
        traffic = {"requests": 3600, "active_hours": 2, "new_users": 30,
                   "new_users_per_day": {"2026-10-25": 10, "2026-10-26": 20}}
        tokens = {"avg_input_tokens": 1_000_000, "avg_output_tokens": 0}
        report = build_report(traffic, tokens, input_price=1.0, output_price=2.0, vm_hourly=0.18)
        self.assertAlmostEqual(report["serving"]["requests_per_hour"], 1800)
        self.assertAlmostEqual(report["serving"]["cost_per_request_usd"], 0.0001)
        self.assertAlmostEqual(report["serving"]["cost_per_day_usd"], 4.32)
        self.assertAlmostEqual(report["llm"]["cost_per_new_user_usd"], 1.0)
        self.assertAlmostEqual(report["llm"]["cost_per_day_mean_usd"], 15.0)
        self.assertEqual(report["llm"]["peak_day"], "2026-10-26")
        self.assertAlmostEqual(report["llm"]["cost_peak_day_usd"], 20.0)
        self.assertAlmostEqual(report["llm"]["cost_whole_period_usd"], 30.0)

    def test_measure_llm_tokens_averages_calls(self):
        def fake(text):
            return GenreResult(["Horror"], prompt_tokens=100, completion_tokens=len(text))

        result = measure_llm_tokens(["ab", "abcd"], analyze=fake)
        self.assertEqual((result["calls"], result["failures"]), (2, 0))
        self.assertEqual((result["avg_input_tokens"], result["avg_output_tokens"]), (100, 3))
        self.assertEqual(result["samples"][0]["genres"], ["Horror"])


if __name__ == "__main__":
    unittest.main()
