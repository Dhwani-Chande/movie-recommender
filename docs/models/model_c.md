# Model C

Model C uses implicit ALS to learn user/movie vectors from watches and ratings.
Recommendations score movies by vector dot product, remove training-seen movies,
and return the top 20. Users without positive training evidence receive a
training-popularity fallback.

## Files

- Code: `scripts/model_c/`
- Saved full-data model: `models/model_c/featured-als-full-v1/`
- Results: [`results/model_c/metrics.json`](../../results/model_c/metrics.json)
- Dependencies: `requirements.txt`

The model directory contains factors, ID mappings, the confidence matrix,
precomputed recommendations, and metadata. See the
[artifact guide](../../models/model_c/README.md).

## Data and training

Source: the team's [data-20261021 release](https://github.com/uic-cs544-f2026/project-team04/releases/tag/data-20261021).
The ZIP contains deduplicated watch/rating CSVs and shared train/test splits.
The full model uses **201,651 users, 825,283 watch pairs, and 573,362 ratings**.
Ratings annotate watch pairs rather than adding another row for each streamed minute.

Training combines these signals:

- **Watches:** one positive interaction per user/movie pair.
- **Recency:** confidence decays with a seven-day half-life, relative to the
  user's observation cutoff.
- **Engagement:** add up to 25% watch strength using
  `log1p(min(max_minute, 90)) / log1p(90)`. Use it only when `last_ts` is at or
  before the cutoff; otherwise use the watch signal alone.
- **Ratings 4–5:** add `2 * (rating - 3) * recency` to positive strength.
- **Ratings 1–2:** override watch interest with negative strength
  `-2 * (3 - rating) * recency`.
- **Rating 3:** retain the watch signal without adding rating strength.

Positive strength `s` becomes confidence `1 + 10*s`. Negative strength becomes
signed confidence `-(1 + 10*abs(s))`, which the library treats as preference zero
with stronger confidence. Library `alpha` is 1. Missing interactions have
preference zero and confidence 1.

The saved model uses **32 factors, regularization 0.1, 20 iterations, and seed 42**.
ALS fits with four native threads and one BLAS thread; ranking uses up to four
BLAS threads. Movie scores are sorted descending, with movie-ID tie breaking.
Movies watched or rated in training are excluded, and candidates require positive
support from at least one training user.

## Validation and evaluation

Validation holds out each eligible user's latest distinct training-watch
timestamp, including ties, and excludes ratings at or after that timestamp.
Settings are selected using validation NDCG@20. The full-data run uses the fixed
settings above, then refits on the shared training split.

Evaluation regenerates rankings from saved factors and checks them against:

- Unique held-out watches per user.
- Held-out movies rated 4 or 5, reported separately.

Training-seen targets are excluded. Users with no eligible targets are skipped.
Targets outside the candidate catalog remain misses. Each user receives one
static top-20 list for the held-out block.

| Metric | Definition |
| --- | --- |
| Hit Rate@20 | Fraction of evaluated users with at least one hit. |
| Macro Recall@20 | Average of each user's hits divided by their target count. |
| NDCG@20 | Average rank-discounted gain, normalized by each user's ideal ranking. |
| Catalog coverage | Fraction of candidate movies appearing in the evaluated lists. |

The shared split is chronological within users. Users have different cutoffs,
so another user's later training events can contribute to an earlier user's
prediction.

## Full-model results

The saved summary evaluates **171,973 users** on watch targets.

| Metric | Watches | Ratings 4–5 |
| --- | ---: | ---: |
| Hit Rate@20 | 5.0153% | 5.3107% |
| Macro Recall@20 | 3.8210% | 4.7237% |
| NDCG@20 | 0.015265 | 0.018319 |

| Performance measure | Result |
| --- | ---: |
| Final ALS fit | 22.943 s |
| Complete pipeline | 241.339 s |
| Warm full-catalog ranking p99 | 0.595 ms |
| Training-process peak memory | 1,098.2 MiB |
| Compressed serving artifact | 11,411,423 bytes |

Catalog coverage is **1.057%**, indicating concentrated recommendations.
Ranking latency measures factor scoring and top-20 selection; the API serves
precomputed lists through an in-memory lookup.

## Why ranking quality is limited

Hit Rate@20 of 5.02% means about five in 100 evaluated users received at least
one movie they subsequently watched. Macro Recall@20 of 3.82% is the average
fraction of each user's held-out movies retrieved. Serving is fast; the weak
part is selecting and ranking relevant movies.

### Concentration on popular movies

Across 171,973 test users, the top-20 lists contain only **281 distinct movies**
out of 26,584 eligible candidates. About two-thirds of held-out watch pairs
involve movies outside that recommendation union, making them guaranteed misses
for these predictions. ALS personalizes the ordering, but mostly within a narrow
collection of popular titles.

### Sparse histories and limited benefit from additional history

The median user has four training movies. That provides little evidence for
learning preferences. Longer histories also barely improve recall in this run:

| Training movies | Macro Recall@20 |
| --- | ---: |
| 1 | 4.13% |
| 2–4 | 3.73% |
| 5–8 | 3.79% |
| 9+ | 3.82% |

This suggests the current settings are not extracting much additional value
from richer histories; sparsity alone does not explain the result.

### Signal weights need validation

Watches indicate interest rather than guaranteed enjoyment. Low ratings override
watch-positive evidence, while the primary evaluation rewards predicting future
watches. `max_minute` is an imperfect engagement signal, and the rating and
recency weights are initial choices. Controlled experiments are needed to
determine which signals help or hurt ranking quality.

### ALS objective and tuning

ALS minimizes confidence-weighted reconstruction error rather than optimizing
top-20 recall or NDCG directly. The initial validation search tested only three
configurations. Confidence strength, feature weights, factor count, and iteration
count remain underexplored.

Unretrievable movies account for only **0.073%** of full-data watch targets, so
cold items explain little of the low recall. Faster hardware also does not
address the ranking issue.

The next experiment should establish binary-watch-only ALS, then add ratings,
recency, and engagement individually. Select settings using validation NDCG
and monitor catalog concentration alongside recall. Use a fresh held-out period
for the final assessment after further experimentation.

## Commands

Run from the repository root with Python **3.11 or 3.12**. On the VM, `python3`
is Python 3.12; on the Mac, use `python3.11`:

```bash
python3.11 -m venv .venv-c
.venv-c/bin/python -m pip install -r requirements.txt
```

Evaluate the retained full-data model:

```bash
OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 .venv-c/bin/python -m scripts.model_c.evaluate \
  --data-zip data/snapshots/movielog4_data_20261021.zip \
  --model-dir models/model_c/featured-als-full-v1 \
  --results-dir results/model_c
```

The evaluator checks the dataset/model hashes in `metadata.json`, compares the
metrics with `metrics.json`, and prints the main scores. `--output` optionally
saves the evaluation to a new file.

Train again into new directories:

```bash
nice -n 10 env OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 \
  .venv-c/bin/python -m scripts.model_c.train \
  --data-zip data/snapshots/movielog4_data_20261021.zip \
  --model-dir models/model_c/full-retrain \
  --results-dir results/model_c/full-retrain \
  --all-users --no-tune --factors 32 --regularization 0.1 \
  --iterations 20 --seed 42 --threads 4
```

`--all-users` includes all training watch/rating users. `--no-tune` evaluates
the specified configuration on validation data and refits it. Training writes
model files plus `metadata.json` to the model directory and one `metrics.json`
to the results directory. The test split stays held out.

The VM snapshot is currently at
`/home/kprab/model-c-study/data-20261021/movielog4_data_20261021.zip`;
use that path for `--data-zip` when running there.

Test the code and HTTP serving:

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv-c/bin/python -m unittest discover -s tests/model_c -v
.venv-c/bin/python -m unittest discover -s tests -v
.venv-c/bin/python -m scripts.serving.test_local_serving \
  --model models/model_c/featured-als-full-v1/model_c.json.gz
```

The HTTP test starts Gunicorn on a temporary loopback port and prints its results.
