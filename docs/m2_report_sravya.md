# M2 report sections: Sravya (to paste into `m2_report.md`)

## Data quality

All code is in [scripts/data/](https://github.com/uic-cs544-f2026/project-team04/tree/main/scripts/data);
design and results are in [docs/data/data_quality.md](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/data/data_quality.md).

**Schema enforcement.** Each input passes through one validator before use.
[`kafka_parser.parse_line`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/kafka_parser.py)
turns a Kafka line into a typed watch, rate or request event, or a `ParseFailure` with a reason code
(bad timestamp, user ID, movie ID or rating, truncated request, unknown action). It never raises, so bad
lines are counted and dropped instead of breaking the pipeline.
[`schema.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/schema.py)
range-checks events and validates `/user` and `/movie` answers (required fields, types, ranges, matching
ID), coercing the API's quirks such as numbers sent as strings.
[`api_client.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/api_client.py)
adds timeouts, retries and caching, and separates "not found" from outages and schema errors. For our
`/recommend`, the same list check covers our answer format and every result echoed into Kafka.

**Drift detection.** [`drift.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/drift.py)
profiles a data window against an October reference: noise-corrected PSI on event mix, ratings, watch
minutes, user and movie attributes, request status and latency, plus checks on rare categories, success
rate, latency budget and personalization.
[`check_quality.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/check_quality.py)
writes a report and exits 1 on an alert.

**Results.** Across the 7 days Kafka keeps (33 windows, 3.3M messages) inputs were clean. The checks
found rating drift, time-of-day latency and connection resets (95-99% success), which disappeared after
the container deployment ([Nov 25 report](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/data_quality/report_20261125.md)).
[Fault injection](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/data_quality/report_injected_example.md):
all 5 injected faults raise alerts.

## Pipeline implementation and testing (data collection and preparation)

**Structure.** [`run_collector.sh`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/run_collector.sh)
keeps a kcat consumer writing `movielog4` to disk and restarts it when the tunnel drops.
[`build_snapshot.sh`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/build_snapshot.sh)
condenses the raw logs into watch pairs, ratings and grader requests. It uses awk because the logs are
62 GB. It also removes duplicates from collector restarts and rejoins request lines split over two lines.
[`finalize_snapshot.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/finalize_snapshot.py)
keeps the latest rating per user and movie and writes the per-user time split that every model is
evaluated on. The result is published as a release, most recently
[data-20261123](https://github.com/uic-cs544-f2026/project-team04/releases/tag/data-20261123)
(5.5M watch pairs, 4.0M ratings, 5.5M requests). The parsing and checks above are the shared modules
this stage and Model B's
[`prepare_data.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/prepare_data.py) use.

**Tests.** [tests/data/](https://github.com/uic-cs544-f2026/project-team04/tree/main/tests/data) has 93
tests with 99% line and branch coverage of `scripts/data`
([coverage report](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/data_quality/coverage_20261125.md)).
They cover:
- every parse-failure reason, all three timestamp formats and split request lines;
- each `/user` and `/movie` schema rule, including the API's string-encoded values;
- the API client against a stubbed HTTP layer: retries on transient failures, giving up, connection refused, 404, other HTTP errors, malformed JSON and the cache;
- PSI and its noise floor against simulated samples, rating drift and rare-category shifts that must alert, and small samples that must not;
- the command line end to end, including exit codes;
- `build_snapshot.sh` end to end on a hand-made raw log. Its awk output is compared with the Python
  parser on the same input, and the train/test split is checked for leakage.

**Why this is adequate.** The test inputs are the anomalies we actually saw in the stream (split lines,
three timestamp formats, `"null"` strings, collector status lines, restart duplicates), not invented
ones. The refactored `prepare_data.py` produced byte-identical output on 120k real log lines. The checks
caught every fault in a fault-injection run, and before publishing the 62 GB snapshot we checked it for
duplicates, invalid IDs, out-of-range values and leakage.

## Use of AI tools (data part)

The data parsing, schema and drift modules, their tests, the snapshot scripts and these report sections
were developed with help from an AI coding assistant. I reviewed, tested and ran them.
