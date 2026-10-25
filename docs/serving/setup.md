# Prediction service

## Deployment

Model A serves `GET http://131.193.32.34:8082/recommend/<userid>`.
The October 24 model was deployed on October 25, 2026 at 18:45:53 UTC,
replacing Model B. Model C is not deployed.

| Setting | Value |
| --- | --- |
| Serving code commit | `0076ae44706c7040e6f8bd87e755a65eb6b58f16` |
| Model in Git | `models/model_a/model_a_20261024.json.gz` |
| Release directory on VM | `/home/kprab/movie-serving/releases/model-a-20261024-0076ae4/` |
| Model path relative to the release directory | `models/model_a/model_a_20261024.json.gz` |
| Server | Gunicorn, two workers with two threads each |
| Entry point | `wsgi:app`, configured by `gunicorn.conf.py` |
| Process manager | User systemd unit `movie-recommendations.service` |

Model SHA256:

```text
d43c384c150d5c98271c77169b9f1e156b591e0d4839cb8a954c8df2f12a5a62
```

The release directory contains serving files copied from the recorded commit.
`MODEL_PATH` points to the model's absolute path. Systemd starts Gunicorn after
boot and restarts it after failure. User linger keeps the service running after
logout. The previous unit is saved for rollback. Systemd files and deployment
records are not committed to Git.

## Ranking and request handling

Model A scores candidates using 75% normalized log-popularity and 25% normalized
BM25 item-similarity scores. It excludes movies watched during training and fills
short lists with popular unseen movies. Training saves the ordered top-20 lists;
the server does not run BM25 during requests.

Each worker validates and loads the artifact at startup. Known users receive
their saved list; unknown numeric users receive the global popularity fallback.
Responses contain up to 20 comma-separated movie IDs in rank order, with no
trailing newline. Invalid user IDs return HTTP 400. `/health` returns `ok` after
the model loads, and `X-Model-SHA256` identifies the artifact. Request handling
uses an in-memory lookup, with no file reads or calls to Kafka or external APIs.

## Verification

### Public HTTP check

A public check after deployment returned 200 valid responses from 200 requests
at concurrency four. Every response matched the Model A artifact. Latency p99
was 63.607 ms, with a maximum of 67.159 ms, below the 800 ms limit.

### Grader evidence

Kafka topic `movielog4` recorded 3,163 recommendation requests between
October 25, 2026 at 18:45:53 UTC and 19:01:59 UTC. A successful request has grader
status 200 and a response time below 800 ms. For this check, a personalized
success must also match Model A's saved list for the user and differ from the
model's global fallback. Percentages use all requests, including failures.

| Measure | Model A result |
| --- | ---: |
| Status 200 responses under 800 ms | 3,086 |
| Successful lists differing from the global fallback | 999 |
| Personalized successes / all requests | 31.58% |
| Distinct successful lists | 227 |
| Grader latency p99 for successful responses | 34 ms |
| Connection resets | 77 |

All 3,086 successful lists matched the deployed artifact. This interval exceeds
2,000 successes and 10% personalization. The cause of the 77 connection resets
has not been determined.

The rolling window from October 24 at 19:01:59 UTC through October 25 at
19:01:59 UTC contained 212,520 requests and 151,317 successful responses under
800 ms. Successful lists differing from the window's most common list accounted
for 14.44% of all requests. This window includes the earlier Model B deployment.
The measurement ended at 19:01:59 UTC; it does not include later traffic or
represent the full 24 hours immediately before submission.

## Implementation

- Training: [`scripts/model_a/train.py`](../../scripts/model_a/train.py)
- Model design: [Model A](../models/model_a.md)
- API: [`service.py`](../../service.py)
- Entry point: [`wsgi.py`](../../wsgi.py)
- Server configuration: [`gunicorn.conf.py`](../../gunicorn.conf.py)
- HTTP checker: [`scripts/serving/check_service.py`](../../scripts/serving/check_service.py)

Deployed code: https://github.com/uic-cs544-f2026/project-team04/tree/0076ae44706c7040e6f8bd87e755a65eb6b58f16
