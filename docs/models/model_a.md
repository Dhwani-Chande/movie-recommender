# Model A: Popularity + BM25 Hybrid Recommender

## 1. Overview

Model A is a hybrid movie recommendation system that combines global movie popularity with personalized BM25 Item-KNN recommendations.

The final model uses:
- 75% popularity score
- 25% BM25 personalized score

It recommends up to 20 movies per user while excluding movies they have already watched.

We also experimented with other configurations, but BM25 did not show a meaningful accuracy improvement over popularity alone.

## 2. Dataset

We used the team's October 24 MovieLog4 dataset.

| Dataset Information | Count |
|---|---:|
| Training users | 242,053 |
| Unique movies in training | 26,797 |
| Training watch interactions | 1,291,260 |
| Test watch interactions | 345,253 |

The main features used were `user_id` and `movie_id`.

Watch interactions were treated as implicit positive feedback.

We also experimented with ratings-weighted popularity, but it did not improve validation Recall@20 on the earlier dataset.

## 3. Model Architecture

Model A combines two recommendation methods.

### Popularity

We count how many training users watched each movie.

Popularity scores are log-transformed and normalized to reduce large differences between popular and less popular movies.

### BM25 Item-KNN

We construct a sparse user-movie interaction matrix.

BM25 Item-KNN uses users' watch histories to identify relationships between movies and generate personalized recommendations.

We used the `implicit` Python library with:

| Parameter | Value |
|---|---:|
| Neighbors (K) | 100 |
| K1 | 1.2 |
| B | 0.75 |
| Threads | 4 |

### Hybrid Ranking

The final score is:

`Score(user, movie) = 0.75 × Popularity + 0.25 × BM25`

Candidates are collected from:
- The top 200 popular movies
- Up to 100 personalized BM25 recommendations

The model combines these scores, removes previously watched movies, and returns the top 20 recommendations.

Popular unseen movies are used as a fallback when needed.

Recommendations are precomputed during training and stored in a compressed JSON file for fast inference.

## 4. Validation Experiments

We created a chronological validation split from the October 24 training dataset.

| Validation Data | Interactions |
|---|---:|
| Validation training | 966,428 |
| Validation | 324,832 |

We compared different popularity and BM25 combinations.

| Model | Macro Recall@20 |
|---|---:|
| 100% Popularity | 0.068255 |
| 99% Popularity + 1% BM25 | **0.068261** |
| 95% Popularity + 5% BM25 | 0.068255 |
| 90% Popularity + 10% BM25 | 0.068239 |
| 75% Popularity + 25% BM25 | 0.068223 |
| Adaptive Hybrid | 0.068255 |

We also experimented with BM25 reranking and ratings-weighted popularity.

The 99/1 configuration achieved the highest October 24 validation recall, but it produced only one additional correct recommendation compared with popularity.

The final model uses the original 75/25 hybrid configuration for consistency with our previous experiments and to maintain a distinct approach from Model B.

These results do not establish that BM25 meaningfully improves accuracy.

## 5. Final Evaluation

We evaluated Model A on the October 24 held-out test dataset.

For each user, we excluded movies already watched during training and calculated how many eligible test movies appeared in the top 20 recommendations.

Macro Recall@20 averages recall across users, while Micro Recall@20 calculates total hits divided by total eligible user-movie pairs.

### October 24 Test Results

| Metric | Result |
|---|---:|
| Users evaluated | 213,292 |
| Relevant user-movie pairs | 345,253 |
| Correct recommendations | 23,956 |
| **Macro Recall@20** | **0.070129** |
| Micro Recall@20 | 0.069387 |

Model A and Model B achieved nearly identical test accuracy. Model B recorded 23,958 hits compared with Model A's 23,956.

## 6. Model Performance

Model A was trained and benchmarked on the Team 4 VM using the October 24 dataset.

The VM has 4 vCPU cores and 16 GB RAM.

| Metric | VM Result |
|---|---:|
| Training + export time | **88.01 seconds** |
| Model size | 1.60 MiB |
| Mean inference latency | **0.2039 ms** |
| Median inference latency | 0.1788 ms |
| P95 latency | 0.2099 ms |
| P99 latency | 0.3089 ms |
| Throughput | 4,887.87 requests/sec |

Training time includes loading data, building the interaction matrix, training BM25, generating recommendations, and exporting the model.

Inference was measured using Flask's in-process test client with 100 warm-up requests and 10,000 measured requests.

Model loading and network latency were excluded.

On the same VM, Model B required 8.65 seconds for training and export and had a mean inference latency of 0.2099 ms.

Model B trains significantly faster, while both models have similar inference latency.

## 7. Implementation

| File | Purpose |
|---|---|
| `scripts/model_a/train.py` | Train Model A and export recommendations |
| `scripts/model_a/evaluate.py` | Evaluate Recall@20 |
| `scripts/model_a/experiment.py` | Compare fixed and adaptive hybrid weights |
| `scripts/model_a/experiment_reranking.py` | Evaluate BM25 reranking |
| `scripts/model_a/create_validation_split.py` | Create validation data |
| `scripts/model_a/benchmark.py` | Measure inference latency |
| `models/model_a/model_a_20261024.json.gz` | Saved October 24 model |
| `results/model_a/metrics_20261024.json` | Evaluation and performance results |

The saved model uses the recommendation format supported by the team's Flask service.

### Training

Run from the project root:

```bash
python3 -m scripts.model_a.train \
  --train data/movielog4_data_20261024/split/train_watches.csv.gz \
  --output models/model_a/model_a_20261024.json.gz
```

### Evaluation

```bash
python3 -m scripts.model_a.evaluate \
  --train data/movielog4_data_20261024/split/train_watches.csv.gz \
  --test data/movielog4_data_20261024/split/test_watches.csv.gz \
  --model models/model_a/model_a_20261024.json.gz
```

### Inference Benchmark

```bash
python3 -m scripts.model_a.benchmark \
  --model models/model_a/model_a_20261024.json.gz
```

For a fair comparison with Model B, the performance measurements reported above were collected on the Team 4 VM.

## 8. Limitations and Future Improvements

The dataset is sparse, with many users having only a few watched movies.

BM25 Item-KNN performed poorly as a standalone recommender, and adding BM25 did not meaningfully improve accuracy over popularity.

The model also uses precomputed recommendations, so new user activity is not reflected until retraining.

Possible improvements include:
- Collecting longer user watch histories
- Using watch completion information
- Incorporating ratings into personalized models
- Exploring alternative similarity methods
- Improving personalization for users with longer histories
- Automating retraining as new data becomes available

Overall, Model A provides a working hybrid recommender with reproducible evaluation and low inference latency. Our experiments also show that global popularity remains a strong baseline for this dataset.

## 9. Previous Results

Earlier trained models and evaluation results are preserved for reproducibility.

| Snapshot | Macro Recall@20 | Results |
|---|---:|---|
| October 21 | 0.069330 | `results/model_a/metrics.json` |
| October 23 | 0.069340 | `results/model_a/metrics_20261023.json` |
| October 24 | 0.070129 | `results/model_a/metrics_20261024.json` |

The snapshots contain different test sets, so changes in recall should not be interpreted as improvements caused only by the model.