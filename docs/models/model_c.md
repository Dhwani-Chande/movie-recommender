# Model C

Confidence-weighted implicit ALS trained on watches and ratings. It ranks unseen
movies by user/movie vector dot product and exports top-20 lists for the API.
Users without positive training evidence receive a popularity fallback.

- Training and evaluation: `scripts/model_c/`
- Artifact format: [model files](../../models/model_c/README.md)
- Latest run: `models/model_c/featured-als-20261024-v1/`
- Latest results: [October 24 metrics](../../results/model_c/snapshot-20261024-v1/metrics.json)
- Dependencies: `requirements.txt`, Python 3.11 or 3.12

## Training

All runs use 32 factors, regularization 0.1, 20 iterations, and seed 42.
Fitting uses four ALS threads and one BLAS thread. Ranking uses up to four
BLAS threads. The October 24 run uses the same code and weights as October 21.

| Signal | Weight |
| --- | --- |
| Watch | One positive interaction per user/movie pair |
| Recency | Seven-day half-life relative to the user's observation cutoff |
| Engagement | Up to 25% extra watch strength, capped at 90 minutes |
| Rating 4 or 5 | Add `2 * (rating - 3) * recency` |
| Rating 1 or 2 | Override watch interest with `-2 * (3 - rating) * recency` |
| Rating 3 | Keep the watch signal |

Engagement uses `log1p(min(max_minute, 90)) / log1p(90)` only when `last_ts`
is at or before the cutoff. Positive strength `s` becomes confidence `1 + 10*s`.
Negative strength becomes `-(1 + 10*abs(s))`, which the library interprets as
preference zero with stronger confidence. Missing interactions have preference
zero and confidence 1. Library `alpha` is 1.

Ranking excludes movies watched or rated in training. Candidates need positive
support from at least one training user. Ties are broken by movie ID.

## Evaluation

Each snapshot provides a per-user chronological train/test split. Validation
holds out each eligible user's latest distinct training-watch timestamp,
including ties, and excludes ratings at or after it. The initial settings were
selected using validation NDCG@20; later runs kept them fixed with `--no-tune`.

Evaluation uses one top-20 list per user against unique held-out watches and,
separately, movies rated 4 or 5. Training-seen targets are excluded. Users without
eligible targets are skipped; targets outside the candidate catalog count as
misses.

| Metric | Definition |
| --- | --- |
| Hit Rate@20 | Fraction of users with at least one hit |
| Macro Recall@20 | Mean of each user's hits divided by their target count |
| NDCG@20 | Mean rank-discounted gain normalized by each user's ideal ranking |
| Catalog coverage | Fraction of candidate movies appearing in the lists |

Users have different cutoffs, so another user's later training events can
contribute to an earlier user's prediction.

## Results

Data releases: [October 21](https://github.com/uic-cs544-f2026/project-team04/releases/tag/data-20261021)
and [October 24](https://github.com/uic-cs544-f2026/project-team04/releases/tag/data-20261024).

| Measure | October 21 | October 24 |
| --- | ---: | ---: |
| Training users | 201,651 | 242,053 |
| Training watch pairs | 825,283 | 1,291,260 |
| Training ratings | 573,362 | 894,745 |
| Evaluated users, watches | 171,973 | 213,292 |
| Watch Hit Rate@20 | 5.0153% | 6.1048% |
| Watch macro Recall@20 | 3.8210% | 3.8472% |
| Watch NDCG@20 | 0.015265 | 0.016266 |
| Watch catalog coverage | 1.0570% | 1.0107% |
| Evaluated users, ratings 4 or 5 | 82,664 | 110,543 |
| High-rating Hit Rate@20 | 5.3107% | 5.8475% |
| High-rating macro Recall@20 | 4.7237% | 4.7974% |
| High-rating NDCG@20 | 0.018319 | 0.018968 |
| Final ALS fit | 22.943 s | 25.502 s |
| Complete pipeline | 241.339 s | 302.441 s |
| Warm ranking p99 | 0.595 ms | 0.558 ms |
| Peak training memory | 1,098.2 MiB | 1,435.7 MiB |
| Compressed serving artifact | 11,411,423 bytes | 13,720,084 bytes |

Hit rate and NDCG increased, but recall barely changed and coverage fell.
The test sets and user populations differ, so this is not a controlled comparison.
Ranking latency measures factor scoring and top-20 selection, not HTTP latency.
The API serves precomputed lists.

## Why recall is low

- **Concentrated recommendations.** October 21 lists contained only 281 movies
  from 26,584 candidates. About two-thirds of held-out watch pairs were outside
  that set. October 24 coverage remains near 1%.
- **Sparse histories.** The October 21 median was four training movies per user.
  Recall was 4.13% for users with one movie and 3.82% for users with nine or more,
  suggesting the current model gains little from longer histories.
- **Unvalidated signal weights.** Watches do not guarantee enjoyment, low ratings
  override watch interest, and engagement is only a proxy. Each signal needs an
  ablation test.
- **Limited tuning.** ALS optimizes reconstruction error, not top-20 ranking.
  The initial search tested only three configurations.

Only 0.073% of October 21 watch targets were outside the candidate catalog,
so cold items explain little of the low recall. Next, test binary-watch-only ALS,
then add ratings, recency, and engagement separately using validation NDCG.

## Saved runs

| Snapshot | Model directory | Results file |
| --- | --- | --- |
| October 21 | `models/model_c/featured-als-full-v1/` | `results/model_c/metrics.json` |
| October 23 | `models/model_c/featured-als-20261023-v1/` | `results/model_c/snapshot-20261023-v1/metrics.json` |
| October 24 | `models/model_c/featured-als-20261024-v1/` | `results/model_c/snapshot-20261024-v1/metrics.json` |

October 24 is the latest run. Each run includes its serving artifact, metadata,
and metrics in Git. Factors, confidence matrices, mappings, and snapshots remain
on the VM under `/home/kprab/project-team04` and are ignored by Git.
Earlier runs are preserved. Model C is not deployed.

## Commands

Evaluate the October 24 run on the VM:

```bash
cd /home/kprab/project-team04
OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 /home/kprab/model-c-study/.venv/bin/python -m scripts.model_c.evaluate \
  --data-zip data/snapshots/movielog4_data_20261024.zip \
  --model-dir models/model_c/featured-als-20261024-v1 \
  --results-dir results/model_c/snapshot-20261024-v1
```

The evaluator verifies dataset and artifact hashes, regenerates rankings, and
compares metrics with the saved results.

Retrain into new directories on the VM:

```bash
nice -n 10 env OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 \
  /home/kprab/model-c-study/.venv/bin/python -m scripts.model_c.train \
  --data-zip data/snapshots/movielog4_data_20261024.zip \
  --model-dir models/model_c/full-retrain \
  --results-dir results/model_c/full-retrain \
  --all-users --no-tune --factors 32 --regularization 0.1 \
  --iterations 20 --seed 42 --threads 4
```

For local tests, install `requirements.txt` in a Python 3.11 or 3.12 environment:

```bash
python3.11 -m venv .venv-c
.venv-c/bin/python -m pip install -r requirements.txt
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv-c/bin/python -m unittest discover -s tests/model_c
.venv-c/bin/python -m unittest discover -s tests
```
