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
| `/recommend` (ours) | `check_recommendation_body`: one line, 1-20 unique valid IDs, no spaces. `check_recommend_user_id` for the path. The same list check runs on every result the simulator echoes into Kafka. | Success rate (status 200), share over the 800 ms budget, PSI on status and latency, personalization (share of answers that differ from the most common list, as M1 defines it) |

Thresholds are in `DEFAULT_THRESHOLDS` and can be overridden with `--thresholds file.json`:
PSI warn > 0.1, alert > 0.25; category share x3 warn, x10 alert (this catches rare categories such as
ratings, where PSI barely moves); parse failures and out-of-range values warn > 0.1%, alert > 1%.

PSI thresholds apply to PSI *minus the noise floor*, the PSI that sampling alone produces when nothing
has changed: about (K − 1)(1/n_ref + 1/n_cur) for K categories. Without this correction the first
weekly run raised false alerts on user occupation: 16 categories and 100 vs 200 sampled users give a
floor of 0.225, almost the 0.25 alert line, even though the user table never changes. A test checks the
formula against simulated samples.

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

93 tests; 99% line and branch coverage of `scripts/data`
([coverage report](../../results/data_quality/coverage_20261125.md)).

## Results, 2026-11-22

The reference profile ([`reference_profile.json`](../../results/data_quality/reference_profile.json)) samples
12 x 25k lines spread across the M1 raw log (Oct 14-30) plus 200 users and 200 movies from the API.

- [Live window](../../results/data_quality/report_20261122.md), last 100k messages: **no schema
  violations, no drift** in Kafka, `/user` or `/movie`. One warning about our service: 4.3% of
  `/recommend` calls fail with status 0 (connection reset).
- [Fault injection](../../results/data_quality/report_injected_example.md), the same window with truncated
  lines, a new action type, broken watch paths, out-of-range ratings and ratings shifted to 1: every fault
  raises an alert, and the report lists example lines for each.

### Across the full Kafka retention, Nov 15-23

[`quality_history.sh`](../../scripts/data/quality_history.sh) samples 100k messages every 6 hours across the
7 days Kafka keeps (33 windows from Nov 15 06:00 to Nov 23 06:00 UTC, 3.3M messages, plus 100 users and
100 movies from the API per window), and
[`summary.md`](../../results/data_quality/history/summary.md) tabulates them. Rerunning it adds only new windows.

- **Inputs are clean.** No unparseable lines and no out-of-range values in any window, and no API
  schema errors. User and movie metadata show no drift.
- **Ratings drifted moderately** (warn in 5 of 33 windows). 5-star ratings rose from 20% of ratings in
  October to about 30-34%, and 3-star ratings fell from 25% to about 16%. One plausible cause is that we
  recommend popular, highly rated films, so users rate what they were shown. Worth discussing with the
  online evaluation.
- **Our latency follows the time of day** (alert in 16 windows). The share of answers taking 50-199 ms
  (instead of under 50 ms) averages 25% in the 00:00 UTC windows and 19% at 18:00 UTC, against 1-4% at
  06:00 and 12:00 UTC and 1.6% in October. At 00:00 it rose from 14.5% on Nov 16 to 31-36% on Nov 22-23.
  Nothing comes near the 800 ms budget, so this is load, not failure.
- **Connection resets.** Status-200 answers range from 94.8% to 98.8%, below 98% in 29 of 33 windows; every
  failure is `java.net.SocketException: Connection reset`, returned in 0-2 ms. The cause is not yet known
  (see the PR notes for the service owner).
- **Personalization is fine:** 12.7-17.8% of answers differ from the most common list in every window
  (M1 requires 10%). Only 6-9% are *distinct* lists, because Model A gives many users the same
  non-fallback list; an earlier version of this check measured that instead and wrongly reported a problem.

### After the container deployment, 2026-11-25

[Report](../../results/data_quality/report_20261125.md) on the last 100k messages (Nov 26 02:25 UTC):
inputs are still clean and metadata shows no drift. Two changes in our own service show up as alerts, and
both are intended. The connection resets are gone: 100% of `/recommend` calls returned 200, so the
status-0 share fell from 2.7% to 0. Personalization rose to 90% with the Nov 23 model. The evening
latency pattern is unchanged (26% of answers in 50-199 ms, none near 800 ms). A deliberate change to the
service is drift by definition, so the reference profile should be rebuilt after each deploy; otherwise
these alerts would hide a real regression.

### Dataset

The [`data-20261123` release](https://github.com/uic-cs544-f2026/project-team04/releases/tag/data-20261123)
is built with `build_snapshot.sh` from all 62 GB collected (Oct 14-31 and Nov 15-23; Nov 1-14 was not
collected and has expired from Kafka): 5.52M watch pairs, 4.00M ratings, 5.51M requests, 604K users.
Before publishing we checked it for duplicate rows, invalid IDs, out-of-range values and train/test
leakage, and traced the 203K dropped duplicates to collector reconnects.

### Rating volume

The README's "roughly one rating in 3,000 messages" does not match the data. Ratings were about 0.5% of
messages in October and still are, so rating volume has not drifted.
