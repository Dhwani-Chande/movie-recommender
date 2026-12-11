import csv
from datetime import datetime
import tempfile
from pathlib import Path
import unittest

from scripts.data.api_client import ApiUnavailable
from scripts.data.schema import SchemaError, UserProfile, Violation
from scripts.m3.build_cohort_input import build_rows, describe, recent_unknown_users, write_csv


def profile(user_id="7", age=24, occupation="college/grad student", gender="F"):
    return UserProfile(user_id=user_id, age=age, occupation=occupation, gender=gender)


class DescribeTest(unittest.TestCase):
    def test_uses_age_and_occupation_but_never_gender(self):
        text = describe(profile(gender="F"))
        self.assertEqual(text, "I am 24 years old and work as college/grad student.")
        self.assertNotIn("F", text.replace("I am", ""))
        self.assertEqual(describe(profile(gender="M")), text)

    def test_unknown_occupation_gives_age_only(self):
        self.assertEqual(describe(profile(occupation="other or not specified")), "I am 24 years old.")


class RecentUnknownUsersTest(unittest.TestCase):
    def test_skips_known_old_and_invalid_users_and_orders_by_last_seen(self):
        t = lambda hour: datetime(2026, 12, 9, hour)
        rows = [
            (t(1), "1", "200", ""),   # before --since
            (t(5), "2", "200", ""),
            (t(6), "3", "200", ""),   # known to the model
            (t(7), "abc", "200", ""),  # invalid ID
            (t(8), "4", "0", ""),     # any status counts: they asked
            (t(9), "2", "200", ""),   # user 2 seen again, later
        ]
        users = recent_unknown_users(rows, {"3": []}, since=t(2))
        self.assertEqual(users, ["2", "4"])


class BuildRowsTest(unittest.TestCase):
    def test_counts_failures_and_stops_at_limit(self):
        def get_user(user_id):
            if user_id == "1":
                return None
            if user_id == "2":
                raise ApiUnavailable("down")
            if user_id == "3":
                raise SchemaError("user", [Violation("age", "out_of_range")])
            return profile(user_id=user_id)

        rows, stats = build_rows(["1", "2", "3", "4", "5", "6"], get_user, limit=2)
        self.assertEqual([user for user, _ in rows], ["4", "5"])
        self.assertEqual(stats, {"not_found": 1, "api_error": 1, "schema_error": 1, "written": 2})


class WriteCsvTest(unittest.TestCase):
    def test_writes_header_rows_and_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cohort.csv"
            write_csv(path, [("4", "I am 24 years old.")])
            with path.open(newline="") as handle:
                self.assertEqual(list(csv.reader(handle)), [["user_id", "description"], ["4", "I am 24 years old."]])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ["cohort.csv"])
            with self.assertRaises(FileExistsError):
                write_csv(path, [])


if __name__ == "__main__":
    unittest.main()
