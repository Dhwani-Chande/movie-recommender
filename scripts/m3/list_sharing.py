"""Measure, per UTC day, the share of successful answers that were the day's most common list.

Every user without a list of their own gets the same popularity list, so a rising share means the
model knows fewer of the users who ask. Responses are not tagged with the path that made them.
"""

import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path

from scripts.online_eval.evaluate import open_csv, sha256


def by_day(rows):
    days = defaultdict(Counter)
    for row in rows:
        if row["status"] == "200":
            days[row["ts"][:10]][row["results"]] += 1
    result = {}
    for day, lists in sorted(days.items()):
        total, common = lists.total(), lists.most_common(1)[0][1]
        result[day] = {"answers": total, "most_common_list": common, "share": common / total, "distinct_lists": len(lists)}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("requests", type=Path, help="requests.csv.gz from build_snapshot.sh")
    args = parser.parse_args()
    with open_csv(args.requests) as handle:
        days = by_day(csv.DictReader(handle))
    print(json.dumps({"requests_sha256": sha256(args.requests), "days": days}, indent=2))


if __name__ == "__main__":
    main()
