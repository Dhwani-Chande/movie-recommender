# Data parsing, schema checks and drift detection

Owner: Sravya. Code in [`scripts/data/`](../../scripts/data), tests in [`tests/data/`](../../tests/data).

## Modules

| Module | What it does |
|---|---|
| [`kafka_parser.py`](../../scripts/data/kafka_parser.py) | `parse_line` turns one movielog4 message into a `WatchEvent`, `RateEvent` or `RecommendationEvent`, or a `ParseFailure` with a reason code. It never raises. `iter_events` rejoins request lines the grader splits over two lines. |
| [`schema.py`](../../scripts/data/schema.py) | Value checks for parsed events; required fields, types and ranges for `/user` and `/movie`; the format of our `/recommend` answer. Coerces the API's quirks (numbers as strings, `"null"` for missing) into typed `UserProfile` / `MovieInfo`. |
| [`api_client.py`](../../scripts/data/api_client.py) | `MetadataClient.get_user(id)` / `get_movie(id)` with timeout, retry, LRU cache and outcome counters. Returns `None` for "not found", raises `SchemaError` or `ApiUnavailable` otherwise. |
| [`drift.py`](../../scripts/data/drift.py) | Builds a JSON profile of a data window and compares it with a reference: schema limits, PSI drift, rare-category shifts. |
| [`check_quality.py`](../../scripts/data/check_quality.py) | Command line for the above; writes a Markdown report and exits 1 on an alert. |
| [`ids.py`](../../scripts/data/ids.py) | User and movie ID rules, the same ones `service.py` enforces. |

`prepare_data.py` (Model B's input) and `finalize_snapshot.py` now use these modules or are split into testable
functions. Their output is byte-identical to before on 120k real log lines. `build_snapshot.sh` keeps its awk
parser for speed on the 30 GB raw log, and a test checks that it agrees with `kafka_parser` on tricky input.

## What is checked, per interface

| Interface | Schema enforcement | Drift detection |
|---|---|---|
| Kafka stream | Unparseable lines by reason (`bad_timestamp`, `bad_user_id`, `bad_watch_path`, `bad_rating`, `unknown_action`, `truncated_request`, ...), per kind; out-of-range values per event kind (rating 1-5, minute 0-1440, timestamp 2026-01-01 to now + 1 day) | PSI on event mix, rating histogram, watch-minute bins, share of watches on movies missing from the training catalog |
| `/user/<id>` | Required `user_id, age, occupation, gender`; integer types (numeric strings accepted); age 1-120; gender M/F; id matches the request. Unknown extra fields are kept and counted, not rejected. | PSI on age bins, gender, occupation |
| `/movie/<id>` | Required `id, title, genres[]`; numeric and date fields coerced and range-checked (vote_average 0-10, runtime 0-1440, non-negative budget/revenue/counts); id matches | PSI on genre and release decade |
| `/recommend` (ours) | `check_recommendation_body`: one line, 1-20 unique valid IDs, no spaces. `check_recommend_user_id` for the path. The same list check runs on every result the simulator echoes into Kafka. | Success rate (status 200), share over the 800 ms budget, PSI on status and latency, personalization (distinct lists per success) |

Thresholds are in `DEFAULT_THRESHOLDS` and can be overridden with `--thresholds file.json`:
PSI warn > 0.1, alert > 0.25; category share x3 warn, x10 alert (this catches rare categories such as
ratings, where PSI barely moves); parse failures and out-of-range values warn > 0.1%, alert > 1%.

## Running it

```
ssh -o ServerAliveInterval=60 -L 9092:localhost:9092 -L 8085:localhost:8085 <NetID>@cs544-f26.cs.uic.edu -NTf

kcat -b localhost:9092 -t movielog4 -C -o -100000 -e -q \
  | python -m scripts.data.check_quality check - \
      --reference results/data_quality/reference_profile.json \
      --api http://localhost:8085 --catalog <snapshot>/watches.csv.gz \
      --report results/data_quality/report_$(date +%Y%m%d).md
```

`profile` and `compare` run the two halves separately. Tests and coverage:

```
python -m pytest tests/data --cov=scripts/data --cov-report=term-missing
```

80 tests; 99% line coverage of `scripts/data` (the misses are `if __name__ == "__main__"` lines).

## Results, 2026-11-22

The reference profile ([`reference_profile.json`](../../results/data_quality/reference_profile.json)) samples
12 x 25k lines spread across the M1 raw log (Oct 14-30) plus 200 users and 200 movies from the API.

- [Live window](../../results/data_quality/report_20261122.md), last 100k messages: **no schema
  violations, no drift** in Kafka, `/user` or `/movie`. Two warnings about our service: 4.3% of
  `/recommend` calls fail with status 0 (connection reset), and only 8.6% of answers are distinct
  lists, below the 10% personalization bar.
- [Fault injection](../../results/data_quality/report_injected_example.md), the same window with truncated
  lines, a new action type, broken watch paths, out-of-range ratings and ratings shifted to 1: every fault
  raises an alert, and the report lists example lines for each.

The README's "roughly one rating in 3,000 messages" does not match the data. Ratings were about 0.5% of
messages in October and still are, so rating volume has not drifted.
