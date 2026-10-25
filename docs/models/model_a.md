# Model A: Popularity + BM25 Hybrid Recommender

## 1. Overview

Model A is a hybrid movie recommendation model that combines global movie popularity with item-based collaborative filtering using BM25.

The goal is to recommend up to 20 movies for each user based on their previous watch history.

The final model combines:

- 75% global popularity score
- 25% personalized BM25 score

This configuration was selected through offline validation experiments. Although the hybrid achieved slightly higher Recall@20 than popularity alone, the improvement was very small.

## 2. Dataset

We used the team's October 21 MovieLog4 dataset.

Training data:

- 201,651 users
- 26,714 movies
- 825,283 unique user–movie watch interactions

The main features used for training are:

- `user_id`
- `movie_id`

Watch interactions are treated as implicit positive feedback.

We also experimented with movie ratings. However, ratings-weighted popularity did not improve validation Recall@20, so the final hybrid model uses watch interactions only.

## 3. Data Preparation

We used the team's existing chronological train/test split.

For model development, we created an additional chronological validation split from the original training dataset.

| Dataset | Watch interactions |
|---|---:|
| Validation-training | 607,160 |
| Validation | 218,123 |
| Original full training | 825,283 |

For users with at least two training watches, the most recent 20% were assigned to validation. Users with only one watch remained in training.

This allowed us to evaluate recommendations against later interactions without using those validation interactions during training.

After selecting the hybrid configuration, the final model was retrained using all 825,283 original training interactions.

## 4. Model Architecture

Model A combines two recommendation signals: global popularity and BM25 Item-KNN.

### 4.1 Popularity

We count how many training users watched each movie.

Popularity scores are log-transformed and normalized:

\[
P(m)=\frac{\log(1+\operatorname{count}(m))}{\max_j\log(1+\operatorname{count}(j))}
\]

This reduces the effect of large differences in movie popularity.

### 4.2 BM25 Item-KNN

We construct a sparse user–movie interaction matrix, where each observed watch is represented as a positive interaction.

BM25 Item-KNN learns similarities between movies based on their shared user watch histories.

We used the Python `implicit` library with the following parameters:

| Parameter | Value |
|---|---:|
| Number of neighbors (K) | 100 |
| K1 | 1.2 |
| B | 0.75 |
| Training threads | 4 |

For each user, we obtain up to 100 personalized BM25 candidates.

Positive BM25 scores are normalized by the highest positive candidate score for that user.

### 4.3 Hybrid Ranking

The final recommendation score is:

\[
S(u,m)=0.75P(m)+0.25B(u,m)
\]

where:

- \(P(m)\) is the normalized popularity score.
- \(B(u,m)\) is the normalized BM25 score for user \(u\) and movie \(m\).

Candidate movies are collected from:

- The top 200 globally popular movies
- Up to 100 personalized BM25 recommendations

The candidates are ranked according to their combined hybrid scores.

Movies already watched by the user are excluded.

If fewer than 20 recommendations are available, the remaining positions are filled using popular unseen movies.

The final output contains up to 20 unique movie IDs.

## 5. Validation Experiments

We compared several recommendation approaches on the same chronological validation split.

| Model | Macro Recall@20 |
|---|---:|
| BM25 Item-KNN | 0.000559 |
| Standard popularity | 0.068015 |
| Ratings-weighted popularity | 0.067880 |
| Hybrid (75% popularity, 25% BM25) | **0.068028** |

The hybrid achieved the highest validation Recall@20.

However, it produced only three additional correct recommendations compared with standard popularity.

Therefore, the improvement is too small to establish that the hybrid meaningfully outperforms popularity.

These experiments also showed that standalone item-based collaborative filtering struggled with the sparse watch histories.

## 6. Offline Evaluation

We evaluated the final trained hybrid model using the team's held-out test watches.

For each user:

1. Collect the unique movies watched in the test set.
2. Exclude movies already watched during training.
3. Retrieve the model's top 20 recommendations.
4. Count how many eligible test movies appear in the recommendations.
5. Calculate Recall@20 for that user.

Per-user Recall@20 is defined as:

\[
Recall@20(u)=\frac{\text{Eligible test movies recommended}}{\text{Total eligible test movies}}
\]

Macro Recall@20 is calculated by averaging Recall@20 across all evaluated users.

Micro Recall@20 is calculated by dividing the total number of correct recommendations by the total number of eligible user–movie pairs.

### 6.1 Final Test Results

| Metric | Result |
|---|---:|
| Users evaluated | 171,973 |
| Relevant user–movie pairs | 228,987 |
| Correct recommendations | 15,774 |
| Macro Recall@20 | **0.069330** |
| Micro Recall@20 | **0.068886** |

We repeated the evaluation on both the MacBook Pro and the UIC VM using the same saved model and dataset.

Both environments produced identical evaluation results.

## 7. Model Performance

We measured Model A's training cost, inference latency, and storage size on a MacBook Pro and the UIC team VM.

### 7.1 Training Cost

Training includes:

- Loading the dataset
- Constructing the sparse interaction matrix
- Training BM25 Item-KNN
- Generating recommendations for training users
- Exporting the compressed model artifact

| Environment | Training + Export Time |
|---|---:|
| MacBook Pro | 32.62 seconds |
| UIC VM | 69.67 seconds |

The UIC VM has 4 virtual CPU cores and 16 GB RAM.

### 7.2 Inference Performance

We measured inference latency using Flask's in-process test client.

The model was loaded before timing. We performed 100 warm-up requests followed by 10,000 measured recommendation requests.

| Metric | MacBook Pro | UIC VM |
|---|---:|---:|
| Mean latency | 0.1071 ms | 0.1987 ms |
| Median latency | 0.0863 ms | 0.1763 ms |
| P95 latency | 0.1113 ms | 0.2062 ms |
| P99 latency | 0.3263 ms | 0.2934 ms |
| Throughput | 9,303.86 req/s | 5,014.67 req/s |

The saved model contains precomputed recommendations. During inference, the Flask service retrieves the user's recommendation list without running BM25 again.

This makes inference relatively inexpensive.

These measurements represent in-process application request handling and exclude network latency and production-server overhead.

### 7.3 Model Storage Size

The compressed model artifact occupies:

| Measurement | Result |
|---|---:|
| File size | 1,548,859 bytes |
| File size | Approximately 1.48 MiB |
| Format | Compressed JSON (`.json.gz`) |

Artifact location:

`models/model_a/model_a.json.gz`

### 7.4 Performance Summary

The four main model-quality measurements are:

| Quality Attribute | Metric | Model A Result |
|---|---|---:|
| Prediction accuracy | Macro Recall@20 | 0.069330 |
| Training cost | Training + export time on VM | 69.67 sec |
| Inference cost | Mean latency on VM | 0.1987 ms |
| Model size | Compressed artifact size | 1.48 MiB |

The latency measurement uses Flask's in-process test client on the VM.

## 8. Personalization Check

We tested recommendations for 1,000 user IDs using Flask's test client.

Results:

- 1,000 users tested
- 128 distinct recommendation lists
- 701 users received the most common recommendation list
- 299 users received a different recommendation list
- 29.90% received a list different from the most common one

This shows that the model generates different recommendation lists for some users.

However, this is a preliminary offline diversity check and does not directly establish compliance with the project's production personalization requirement.

## 9. Implementation

The Model A implementation is organized under `scripts/model_a/`.

| File | Purpose |
|---|---|
| `scripts/model_a/train.py` | Train the hybrid model and export recommendations |
| `scripts/model_a/experiment.py` | Compare hybrid weights and validation Recall@20 |
| `scripts/model_a/create_validation_split.py` | Create the chronological validation split |
| `scripts/model_a/evaluate.py` | Evaluate the final model using Recall@20 |
| `scripts/model_a/benchmark.py` | Measure Flask inference latency |
| `scripts/model_a/__init__.py` | Python package initialization |

Additional files:

| File | Purpose |
|---|---|
| `models/model_a/model_a.json.gz` | Saved model for serving |
| `results/model_a/metrics.json` | Evaluation and performance results |
| `service.py` | Shared Flask recommendation service |

The model artifact uses the recommendation format expected by the team's Flask service.

We verified that the service successfully loaded the saved artifact and returned HTTP 200 responses containing 20 movie recommendations.

### Reproduction Commands

Train Model A:

```bash
python3 -m scripts.model_a.train
```

Evaluate the saved model:

```bash
python3 -m scripts.model_a.evaluate \
  --train data/movielog4_data_20261021/split/train_watches.csv.gz \
  --test data/movielog4_data_20261021/split/test_watches.csv.gz \
  --model models/model_a/model_a.json.gz
```

Benchmark inference:

```bash
python3 -m scripts.model_a.benchmark
```

The commands should be executed from the project root after installing the required Python dependencies.

## 10. Limitations and Future Improvements

The dataset is sparse, with relatively few watched movies per user.

BM25 Item-KNN performed poorly as a standalone recommendation model, while global popularity provided a much stronger baseline.

The hybrid achieved only a very small validation improvement over popularity.

The recommendation model also relies on precomputed recommendations, meaning new user behavior is not reflected until the model is retrained and exported.

Possible future improvements include:

- Collecting longer user watch histories
- Exploring different similarity weighting methods
- Using watch completion information
- Incorporating ratings into personalized models
- Comparing with Implicit ALS and other ranking models
- Experimenting with stronger personalization techniques
- Automating retraining as new interaction data becomes available

Future experiments should use a separate validation set to reduce the risk of overfitting model choices to the final test data.

Overall, Model A provides a working hybrid recommendation system with reproducible offline evaluation, low inference latency, and a relatively small serving artifact. The experiments also demonstrate the challenges of personalization when user interaction histories are sparse.

## October 23 Dataset Update

Model A was retrained using the October 23 MovieLog4 snapshot containing
1,116,128 training watch interactions from 227,198 users and 26,779 movies.

Additional validation experiments compared fixed popularity/BM25 weights,
adaptive hybrid weighting based on user history, and BM25 reranking.
Popularity-only achieved the highest validation Macro Recall@20 (0.067838).
The fixed 75/25 hybrid achieved 0.067775, while the adaptive hybrid
matched popularity-only. BM25 reranking did not improve validation recall.

The final 75% popularity + 25% BM25 hybrid was evaluated on the October 23
held-out test set.

| Metric | Result |
|---|---:|
| Evaluated users | 198,405 |
| Correct recommendations | 20,764 |
| Macro Recall@20 | 0.069340 |
| Micro Recall@20 | 0.068953 |
| Training + export time (Mac) | 37.10 seconds |
| Model size | 1.53 MiB |
| Mean inference latency (Mac) | 0.1011 ms |
| P95 inference latency (Mac) | 0.0933 ms |

Inference measurements use Flask's in-process test client and exclude
network latency.

The October 23 model is saved at
`models/model_a/model_a_20261023.json.gz`.

Detailed metrics are available in
`results/model_a/metrics_20261023.json`.

## October 24 Dataset Update

Model A was retrained on the October 24 MovieLog4 snapshot using
1,291,260 training watch interactions from 242,053 users and 26,797 movies.

Validation compared popularity-only, fixed popularity/BM25 mixtures,
and adaptive hybrid weighting. The 99% popularity + 1% BM25 configuration
achieved the highest validation Macro Recall@20 (0.068261), just one
additional hit over popularity-only.

The exported Model A remains the fixed 75% popularity + 25% BM25 hybrid
for consistency with earlier versions.

| Metric | October 24 Result |
|---|---:|
| Evaluated users | 213,292 |
| Correct recommendations | 23,956 |
| Macro Recall@20 | 0.070129 |
| Micro Recall@20 | 0.069387 |
| Training + export time (Mac) | 39.31 seconds |
| Model size | 1.60 MiB |
| Mean inference latency (Mac) | 0.1032 ms |
| P95 inference latency (Mac) | 0.0961 ms |

Inference measurements use Flask's in-process test client and exclude
network latency.

Model artifact: `models/model_a/model_a_20261024.json.gz`

Detailed results: `results/model_a/metrics_20261024.json`