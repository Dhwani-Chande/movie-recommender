# Model B: Popularity with Unseen-Movie Filtering

## 1. Overview

Model B ranks movies by their frequency in the training watch rows. For a known user, it removes movies already watched during training and keeps up to 20 recommendations. Unknown users receive the global top 20. Movie-ID ordering breaks popularity ties consistently.

This is a simple baseline with inexpensive serving. Seen-movie filtering makes some users' lists different, but it does not learn individual taste or item similarity. A more complex model is not automatically more accurate; the comparison must use the same data and metric.

## 2. Data Preparation

The input CSV needs `user_id` and `movie_id`; if `event_type` is present, only `watch` rows are used. Plain and gzip-compressed CSVs are supported. Invalid movie IDs are excluded.

Each retained training row contributes one popularity count. Therefore, the shared preparation step must document whether repeated streamed minutes were deduplicated. A dataset with one row per user/movie pair makes this count equivalent to the number of distinct viewers.

The latest run uses release `data-20261024`: 1,291,260 training watch pairs and 345,253 test watch pairs, using the supplied per-user chronological split. The archive SHA256 is `24faad4aa2faacf78f8a48ba8e943795fe1d96e8390566f2998133a7cd9ccde8`, matching the archive recorded in Model C's October 24 metadata. The archive hash and split counts were verified; training covered 242,053 users and 26,797 movies. Model comparisons must use the same snapshot and evaluation definition.

## 3. Model and Serving

Training counts movies, sorts them by descending count and then movie ID, and exports the global list plus precomputed unseen lists for known users. If a user has watched every catalog movie, the global list is used to keep the response nonempty; that edge case can repeat seen movies. The latest verified artifact is [models/model_b/model_b.json.gz](../../models/model_b/model_b.json.gz). Earlier model artifacts are kept with the local run evidence; this directory contains only the latest verified model.

The shared Flask service looks up a saved list and uses its existing fallback policy for unknown users. Retraining is needed to incorporate new watch history. The live proportion of personalized responses must be checked using actual recommendation-request logs.

## 4. Offline Evaluation

For each test user, form the set of unique test movies and remove training-seen movies. Skip users with no eligible targets. Compare the first `min(20, model limit)` recommendations against these targets; unknown users use the global fallback.

- **Macro Recall@20:** calculate hits divided by eligible targets for each user, then average over users.
- **Micro Recall@20:** divide total hits by total eligible user/movie pairs.

Do not label the earlier `0.069476` result as macro Recall@20. The current run below uses the corrected evaluator and the October 24 split. [Model A's saved October 23 results](../../results/model_a/metrics_20261023.json) use an older snapshot and cannot be compared directly with this run.

## 5. Model Performance

| Quality | Measurement | October 24 result |
|---|---|---|
| Prediction accuracy | Macro Recall@20 | 0.070138 (7.0138%) |
| Training cost | Wall time for loading, training, and artifact export | 8.653860 s |
| Inference cost | Mean warm Flask request latency using the same workload as A | 0.209923 ms |
| Model size | Compressed serving-artifact bytes | 1,555,602 bytes (1.48 MiB) |

Measured on the team VM using release `data-20261024`, Python 3.12.3, and Flask 3.1.3. Evaluation covered 213,292 users and 345,253 eligible user/movie pairs, with 23,958 hits and micro Recall@20 of 0.069393. The benchmark used 100 warm-ups and 10,000 requests; median latency was 0.177827 ms, p95 was 0.210634 ms, and p99 was 0.299280 ms. All 19 Model B and service tests passed on the VM.

The [latest saved results](../../results/model_b/data_20261024.json) contain full-precision measurements, data hashes, code hashes, and the serving-artifact hash. The JSON retains the original isolated-run artifact path, `models/model_b.json.gz`; the identical verified file is stored in the repository at [models/model_b/model_b.json.gz](../../models/model_b/model_b.json.gz). This run did not deploy the artifact.

Do not mix measurements from older snapshots with the October 24 results. In-process latency excludes model loading, production networking, and production-server overhead; it does not prove the course response-time requirement.

## 6. Limitations

Popularity tends to favor frequently watched movies. Sparse histories and unknown users can produce many identical lists. Watch events are implicit feedback, not ratings of enjoyment. The final model choice remains a team decision after comparing models on the same snapshot and checking live request behavior.

## 7. Reproduction

After downloading and verifying the October 24 release, place the ZIP in the ignored `data/snapshots/` directory and run these commands from the repository root. The dated data path identifies the snapshot; the model path is the default used by the service and Model B scripts.

```bash
python3 -m zipfile -e data/snapshots/movielog4_data_20261024.zip \
  data/snapshots/data-20261024

python3 -m scripts.model_b.train \
  --train data/snapshots/data-20261024/split/train_watches.csv.gz \
  --output models/model_b/model_b.json.gz

python3 -m scripts.model_b.evaluate \
  --train data/snapshots/data-20261024/split/train_watches.csv.gz \
  --test data/snapshots/data-20261024/split/test_watches.csv.gz \
  --model models/model_b/model_b.json.gz \
  --output results/model_b/evaluation_20261024.json

python3 -m scripts.model_b.benchmark \
  --model models/model_b/model_b.json.gz \
  --output results/model_b/inference_20261024.json
```

Replace the data arguments if the shared files use another repository-relative location. Training prints elapsed time from data loading through artifact export and the artifact's byte size. Record these values alongside the evaluation results; the Model B benchmark matches the workload in Model A’s existing benchmark. The separate VM run script saves all four measurements and data/code hashes in `results/model_b_results.json`.

With Flask installed, run the focused checks:

```bash
python3 -m unittest discover -s tests -p 'test_model_b.py' -v
python3 -m unittest discover -s tests -p 'test_service.py' -v
```

AI assistance was used for Model B code changes, tests, benchmarking, run automation, and documentation. The October 24 rerun used the existing model implementation without further changes to its logic.
