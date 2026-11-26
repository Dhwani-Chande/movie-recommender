# Milestone 2: Team 4 movie recommendations

## Containerization and deployment

The inference service runs in Docker on the team VM at `131.193.32.34:8082`. The
[Dockerfile](https://github.com/uic-cs544-f2026/project-team04/blob/main/Dockerfile) builds a
`python:3.12-slim` image with only the serving packages, the service code, and the cold-start package
and genre catalog. It runs gunicorn as a non-root user with a health check; data, tests and `.env`
stay out of the image.
[compose.yaml](https://github.com/uic-cs544-f2026/project-team04/blob/main/compose.yaml) restarts the
container automatically, passes the Groq key from the host's `.env`, and mounts the models read-only,
so a new model needs no rebuild. On 25 November we moved port 8082 from the M1 systemd service to the
container (21 s downtime); the old unit is kept for rollback. On 26 November a rebuild from the merged
`main` added cold start (49 s downtime).

Unknown users get the cold-start ranking once their self-description has been analyzed, otherwise the
popularity fallback. We found no source of descriptions in the course setup. `/user/<id>` for five
new users returned only age, occupation and gender. The stream had no other event types across 3.3M
messages (Nov 15–23). Our service received only `/recommend` and `/health` requests. We deliberately
expose no public endpoint for descriptions, since anyone could use it to run up LLM cost. A future
source only needs to call `ColdStartStore.add_description`.

On a second machine (an arm64 laptop running Docker through OrbStack), the same `docker compose up`
built and started the service with the VM's model. All 200 random users we sent to both machines got
identical answers
([evidence](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/deployments/second_machine_20261126.md)).

Details: [docs/serving/docker.md](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/serving/docker.md).

## Automated model updates

[`update_model.sh`](https://github.com/uic-cs544-f2026/project-team04/blob/main/update_model.sh) retrains and redeploys in one command:

```bash
split=data/snapshots/data-20261123/split
./update_model.sh "$split/train_watches.csv.gz" "$split/test_watches.csv.gz" data/candidates/data-20261123
```

Step 1, [`retrain.sh`](https://github.com/uic-cs544-f2026/project-team04/blob/main/retrain.sh) and the [candidate builder](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/model_a/retrain.py), trains
Model A, reloads the artifact with the service's loader and evaluates it. The candidate directory
(model, metrics, and a manifest with SHA-256 checksums of the splits and model) appears only if every
step succeeds. On the Nov 23 release it trained on 4,376,943 watch pairs and reached Macro Recall@20 of
48.99% on 555,599 test users ([metrics](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/model_a/metrics_20261123.json)).

Step 2, [`deploy.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/serving/deploy.py), checks the model hash against the manifest, loads
it with the service's loader, copies it to a new release directory and atomically repoints the
`current` symlink. It then sends gunicorn `HUP` and waits until ten consecutive responses carry the new
`X-Model-SHA256` header, restoring the previous release if they never do.

**Evidence.** On 25 November the live hash changed from `d43c384c…` (Oct 24 model) to `042a38ac…` at
22:23:27 UTC, and a probe returned 20 movies with the new hash
([record](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/deployments/deploy_20261125T222240Z.json)). Requests wait while new workers load the
model (44 s), but in repeated swaps on a test container 0 of 2,366 requests failed. Blue/green containers
would remove the wait.

## Online evaluation

**Accuracy metric: 24-hour hit rate.** A successful `/recommend` answer is a hit when the same user starts
watching one of the 20 returned movies within 24 hours. It measures what we care about (recommendations
that get watched), and it needs only data the platform already gives us.

**Telemetry.** The simulator writes every request back into `movielog4` with our answer, the status
and the latency, and the stream also carries every watch event. Both are in the
[data-20261123 snapshot](https://github.com/uic-cs544-f2026/project-team04/releases/tag/data-20261123)
(`requests.csv.gz`, `watches.csv.gz`). We also record whether each answer was a personalized Model A
list or the popularity fallback.

**Computation.** [`scripts/online_eval/evaluate.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/online_eval/evaluate.py) joins each
successful request with the user's later watch starts. Requests whose 24-hour window runs past the end
of the data (477,938) or overlaps an hour with no logged requests (256,183, mostly the Nov 1-14
collection gap) are excluded, so missing data never counts as a miss.

**Results** ([online_20261123.json](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/online_eval/online_20261123.json), Oct 25 to Nov 23):
of 4,251,755 eligible requests, **54.7% were hits** (65.2% of those followed by any watch). Personalized
answers hit 49.0% (812,679 requests), fallback answers 56.1% (3,439,076). 95.2% of 576,906 users had at
least one hit.

**Consistency with Milestone 1.** The numbers are not directly comparable: offline we measured Recall@20
of held-out movies (7.0% Macro Recall@20 on the October split), while the online metric counts any one
of 20 movies being started within a day. The direction agrees, though. Offline, popularity was so
strong that Model A weights it 75%, and online the popularity fallback hits at least as often as
personalized lists. A hit is also not proof the recommendation caused the watch, since popular movies
get watched anyway, so the online rate is an upper bound on our effect.

**Cost** ([`cost.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/online_eval/cost.py),
[cost_20261125.json](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/online_eval/cost_20261125.json)). Serving: we allocate a stated rate of
$0.192/hour (AWS m5.xlarge on demand, comparable to the 4 vCPU / 16 GB VM) over 15,202 requests per hour
of logged traffic, so $0.0126 per 1,000 requests and $4.61 per day. LLM: 10 measured cold-start calls to
Groq `gpt-oss-20b` averaged 178 input and 40 output tokens; at $0.075 / $0.30 per million tokens that
is $0.0000254 per new user. With one call per user the model has no list for (an upper bound: 22,594 per
day on average), that is about $0.57 per day.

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

## Pipeline implementation and testing

**Structure.** Each step is a module or script that runs on its own and passes files to the next:
collection ([`run_collector.sh`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/run_collector.sh)), cleaning and the per-user time split
([`build_snapshot.sh`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/build_snapshot.sh),
[`finalize_snapshot.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/finalize_snapshot.py), published as
[releases](https://github.com/uic-cs544-f2026/project-team04/releases/tag/data-20261123)), parsing and
validation ([`kafka_parser.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/kafka_parser.py), [`schema.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/data/schema.py)),
Model A training ([reader](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/model_a/data.py), [trainer](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/model_a/train.py),
[writer](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/model_a/save.py), [evaluator](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/model_a/evaluate.py)), cold start
([`scripts/cold_start/`](https://github.com/uic-cs544-f2026/project-team04/tree/main/scripts/cold_start)),
serving ([`service.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/service.py)), deployment ([`deploy.py`](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/serving/deploy.py)) and
telemetry ([`scripts/online_eval/`](https://github.com/uic-cs544-f2026/project-team04/tree/main/scripts/online_eval)).
Rerunning on newer data is one command per stage.

**Tests.** In the [latest CI run](https://github.com/uic-cs544-f2026/project-team04/actions/runs/45748236556) all 387 test cases pass, with 71% line and 68% branch
coverage of `scripts/` and `service.py`; the coverage report is the run's `test-and-coverage-reports`
artifact. The pipeline modules are at 82-100%; the gaps are Milestone 1 experiment scripts.
- *Data* ([tests/data](https://github.com/uic-cs544-f2026/project-team04/tree/main/tests/data), 93 tests,
  99% [coverage](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/data_quality/coverage_20261125.md)): every parse-failure reason, timestamp
  format and split line; each API schema rule; the API client against stubbed HTTP (retries, outages,
  404, malformed JSON, cache); PSI against simulated samples; `build_snapshot.sh` end to end, compared
  with the Python parser and checked for train/test leakage.
- *Model A* ([test_model_a_pipeline.py](https://github.com/uic-cs544-f2026/project-team04/blob/main/tests/test_model_a_pipeline.py)): `retrain.sh` end to end on a
  small split, hand-calculated rankings, exclusion of seen movies, and failures that must not publish a
  candidate. A regression check reproduced all 242,053 M1 user lists and M1's 7.01% Macro Recall@20
  ([check](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/model_a/m2_pipeline_check.json)).
- *Cold start and online evaluation* (62 tests): a fake LLM, prompt injection, timeouts, ranking, the
  service hookup; the hit-rate join and gap exclusions on hand-made logs; the cost arithmetic.
- *Serving and deployment* ([test_service.py](https://github.com/uic-cs544-f2026/project-team04/blob/main/tests/test_service.py),
  [test_deploy.py](https://github.com/uic-cs544-f2026/project-team04/blob/main/tests/test_deploy.py)): response format, fallback, invalid IDs, corrupt models, the
  hash header; swaps, rollback, hash mismatch and reload timeouts against a fake gunicorn.

**Why this is adequate.** The tests target the code that transforms data and can fail silently. Their
inputs are anomalies actually seen in the stream, and the refactored data and Model A code reproduces
the M1 outputs exactly. A fault-injection run raises an alert for every injected fault. The ML
algorithms themselves are not retested, as the assignment allows.

## Continuous integration

[GitHub Actions](https://github.com/uic-cs544-f2026/project-team04/actions) runs
[ci.yml](https://github.com/uic-cs544-f2026/project-team04/blob/main/.github/workflows/ci.yml) on every
push and pull request. The `test` job installs the dependencies in a fresh Python 3.12 environment
and runs the whole pytest suite with line and branch coverage of `scripts/` and `service.py`. It
publishes a JUnit report and XML/HTML coverage reports as the `test-and-coverage-reports` artifact,
with the pass counts and coverage table on the run summary. The `container` job builds the image from
the Dockerfile, starts it and checks for the model-hash header, 20 movies for a user, and a 400 for
an invalid user ID. A failing test or a broken image fails the run.

We use GitHub-hosted runners. The course recommends a self-hosted runner on the VM, but registering
one requires repository admin rights, which team members do not have. The workflow switches to
`[self-hosted, linux]` by changing one line; the VM already has Docker and Python 3.12. Latest run on `main`:
[45748236556](https://github.com/uic-cs544-f2026/project-team04/actions/runs/45748236556) (tests and container smoke test passed). The mentor can see runs with their existing repository access.

## Pull requests

Each member works on a branch and opens a pull request into `main`; another member reviews it, and CI
runs on every pull request. Dhwani reviewed and approved
[#2](https://github.com/uic-cs544-f2026/project-team04/pull/2) (data quality),
[#3](https://github.com/uic-cs544-f2026/project-team04/pull/3) (Model A retraining) and
[#6](https://github.com/uic-cs544-f2026/project-team04/pull/6) (Docker, model updates, CI).
[#4](https://github.com/uic-cs544-f2026/project-team04/pull/4) (cold start, online evaluation) and the
docs-only follow-up [#7](https://github.com/uic-cs544-f2026/project-team04/pull/7) were merged at the
deadline without a formal review, after we checked that all branches merged cleanly and the combined
suite passed.

## Team contract update

No update to team contract.

## Use of AI tools

We used AI coding assistants throughout the milestone: to debug code, design the repository
structure, generate initial boilerplate, and help write code, tests, documentation and report
sections. Every member reviewed, tested and ran the work they submitted, and the numbers in this
report come from our own runs, linked above.
