# Production-Scale Movie Recommendation System

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white) ![Kafka](https://img.shields.io/badge/Apache_Kafka-231F20?logo=apachekafka) ![Flask](https://img.shields.io/badge/Flask-000000?logo=flask) ![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white) ![Nginx](https://img.shields.io/badge/Nginx-009639?logo=nginx&logoColor=white) ![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-2088FF?logo=githubactions&logoColor=white)

An end-to-end machine learning system that delivers personalized movie recommendations from streaming user interactions. The project covers model development, data validation, low-latency inference, automated retraining, blue-green deployment, online evaluation, monitoring, and responsible ML.

Developed as a four-member team project for **CS 544: Machine Learning in Production**, University of Illinois Chicago, Fall 2026. Production measurements were collected from a course-provided simulator and deployed recommendation service.

## Performance Highlights

| Metric | Result |
|---|---:|
| Production availability (valid responses within 800 ms) | **99.94%** |
| Requests during the 72-hour availability window | **1,982,318** |
| Production P95 response latency | **102 ms** |
| Online 24-hour hit rate | **54.7%** |
| Eligible requests in online evaluation | **4,251,755** |
| Macro Recall@20, November 23 model | **48.99%** |
| Estimated infrastructure cost per 1,000 requests | **$0.0126** |

Availability and latency refer to the 72-hour window ending December 11, 2026 (Chicago time). Online hit rate refers to October 25–November 23. Offline recall uses the November 23 snapshot (4,376,943 training watch pairs and 555,599 test users). Cost is an estimate based on a comparable cloud VM rate, not an actual cloud bill. See the [Milestone 2 report](m2_report.md) and [Milestone 3 report](m3_report.md) for methodology and evidence.

## System Architecture

```mermaid
flowchart TD
    A[Course simulator] -->|Watch, rating and request events| B[Apache Kafka]
    B --> C[Data ingestion and validation]
    C --> D[Chronological train/test splits]
    D --> E[Model training and evaluation]
    E --> F[Versioned model artifact and manifest]
    F --> G[Blue-green deployment]
    A -->|Recommendation request| H[Nginx proxy]
    G --> I[Blue Flask / Gunicorn service]
    G --> J[Green Flask / Gunicorn service]
    H -->|Active slot| I
    H -->|Active slot| J
    I --> K[Top-20 movie ranking]
    J --> K
    K --> A
    B --> L[Online evaluation and monitoring]
    L --> M[Accuracy, availability, drift and cost alerts]
    N[User description when available] --> O[Background LLM genre extraction]
    O --> P[Cached cold-start ranking]
    P -.-> I
    P -.-> J
```

The inference service uses precomputed rankings and in-memory lookups instead of running model training or making external API calls for each recommendation request.

## Recommendation Models

| Model | Approach | Role |
|---|---|---|
| **Model A** | Hybrid popularity and BM25 item similarity | Selected production model |
| **Model B** | Popularity ranking with previously watched movies filtered out | Baseline |
| **Model C** | Confidence-weighted implicit alternating least squares (ALS) | Collaborative filtering candidate |

Model A combines normalized log-popularity (75%) and BM25 item-similarity scores (25%), excludes previously watched movies, and precomputes up to 20 recommendations per known user. Model C incorporates watch behavior, ratings, recency and engagement to learn latent user and item representations. Model A was chosen after comparing all three on accuracy, training cost, inference cost and model size. All three models are documented with their evaluation approaches and trade-offs.

- [Model A documentation](docs/models/model_a.md)
- [Model B documentation](docs/models/model_b.md)
- [Model C documentation](docs/models/model_c.md)

### LLM-Based Cold Start

New users without watch history can receive genre-based recommendations when a self-description is available. A background worker uses LiteLLM and Groq's `gpt-oss-20b` to extract up to three valid genres, caches them, and ranks movies by genre matches and popularity. Missing descriptions, unusable responses, or LLM failures fall back to global popularity.

The LLM is kept outside the synchronous inference path. The course environment did not provide user self-descriptions, so the feature was implemented and tested but regular live requests used the fallback. A separate cold-start experiment used profile-derived descriptions.

[Cold-start implementation and documentation](docs/cold_start.md)

## Production Engineering and MLOps

- **Streaming data:** Kafka event ingestion, typed parsing, schema validation, API retries, caching, and drift detection using Population Stability Index (PSI).
- **Automated model updates:** Retraining, evaluation, artifact validation, SHA-256 checksums, and reproducible model manifests.
- **Blue-green deployment:** Docker containers behind Nginx, health checks before traffic switches, and rollback to the previous model on failed verification.
- **Continuous integration:** GitHub Actions runs automated tests, generates line and branch coverage reports, builds the Docker image, and smoke-tests the API.
- **Monitoring:** Kafka-based dashboard for availability, online accuracy, infrastructure and LLM costs, data drift, and webhook alerts.
- **Responsible ML:** Fairness analysis across user groups, feedback-loop analysis, security testing, incident response, and privacy-conscious prediction provenance.

## Monitoring Dashboard

![Production monitoring dashboard](results/m3/monitor_live_20261212.png)

The dashboard tracks production behavior using simulator telemetry, including failures that may not reach the recommendation service itself.

[Monitoring documentation](docs/m3/monitoring.md) · [Availability results](results/m3/availability_20261212.json)

## Evaluation and Experimentation

Offline evaluation uses held-out watch history, including Macro Recall@20. Online evaluation measures whether a user starts watching one of the recommended movies within 24 hours, excluding incomplete observation windows. The online metric measures association rather than causal impact.

A controlled cold-start A/B experiment used deterministic user-level cohort assignment and Fisher's exact test. The treatment achieved an 81.8% hit rate compared with 66.7% for control, but only 17 users were exposed and scored (p = 0.58). The result was inconclusive and does not establish that the LLM treatment is better.

![Cold-start experiment results](results/m3/experiment_result_20261211.png)

[Online evaluation results](results/online_eval/online_20261123.json) · [Experiment methodology](m3_report.md#experiment)

## Technology Stack

| Component | Technologies |
|---|---|
| Language | Python |
| Machine learning | NumPy, SciPy, implicit ALS, BM25 |
| Streaming | Apache Kafka |
| Inference | Flask, Gunicorn |
| LLM integration | LiteLLM, Groq |
| Deployment | Docker, Docker Compose, Nginx, Linux |
| Testing and CI | pytest, pytest-cov, GitHub Actions |
| Observability | Kafka telemetry, custom monitoring dashboard, webhook alerts |

## Getting Started

### Run the inference service with Docker

From the repository root (Docker must be installed):

```bash
docker build -t movie-recommender .
docker run --rm -p 127.0.0.1:8082:8082 movie-recommender
```

This uses the bundled October 24 Model A artifact and does not require live Kafka access or an LLM API key for ordinary recommendations.

In a separate terminal:

```bash
curl http://localhost:8082/health
curl http://localhost:8082/recommend/1
```

### Run locally with Python

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-serve.txt
gunicorn --config gunicorn.conf.py wsgi:app
```

### Run tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest --cov=scripts --cov=service --cov-branch
```

Full retraining, live telemetry, and production rollout require the corresponding data snapshots, Kafka access, and deployment configuration. See [deployment documentation](docs/serving/docker.md) and [model documentation](docs/README.md). API credentials should be supplied via environment variables, never committed to Git.

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Service health check |
| GET | `/recommend/<userid>` | Returns up to 20 ranked, comma-separated movie IDs |

The recommendation endpoint accepts numeric user IDs and returns HTTP 400 for invalid IDs. The `X-Model-SHA256` response header identifies the serving artifact. When provenance is enabled, `X-Recommendation-ID` enables tracing a prediction back to its model and training manifest.

## Repository Structure

```text
.
├── .github/workflows/       # CI pipeline
├── docs/                    # Model and system documentation
├── models/                  # Trained artifacts and genre catalog
├── results/                 # Evaluation and deployment evidence
├── scripts/
│   ├── model_a/             # Hybrid BM25 recommender
│   ├── model_b/             # Popularity baseline
│   ├── model_c/             # ALS collaborative filtering
│   ├── cold_start/          # LLM-based genre recommendations
│   ├── data/                # Data ingestion and validation
│   ├── online_eval/         # Online accuracy and cost analysis
│   ├── serving/             # Deployment and verification
│   └── m3/                  # Monitoring, experiments and provenance
├── tests/                   # Automated tests
├── service.py               # Recommendation API
├── Dockerfile               # Inference container
├── compose.yaml             # Container deployment
├── compose.m3.yaml          # Blue-green deployment
├── retrain.sh               # Model retraining
├── update_model.sh          # Model update pipeline
├── m2_report.md             # Deployment and evaluation report
└── m3_report.md             # Production operations report
```

## My Contributions — Dhwani Chande

- Developed Model A, combining popularity-based ranking with BM25 item similarity for personalized movie recommendations.
- Implemented the LLM-assisted cold-start approach, including genre extraction, background processing, and popularity fallback.
- Developed online evaluation using recommendation and watch telemetry to calculate the 24-hour hit rate.
- Analyzed infrastructure and LLM inference costs to assess operational efficiency.
- Ran the cold-start A/B experiment end to end: built the cohort tools from Kafka traffic, generated genres for 547 users with Groq under free-tier rate limits, deployed the cohort to the live service, and analyzed results with Fisher's exact test.

Other system components and production results represent the collaborative work of the team.

## Team

- [Dhwani Auvnish Chande](https://github.com/Dhwani-Chande)
- [Kaushik Sanjay Prabhakar](https://github.com/kaushik-3009)
- [Lakshmi Sravya Rachakonda](https://github.com/Sravya1802)
- [Krishna Riteshkumar Patel](https://github.com/krishna-2009)

University of Illinois Chicago — CS 544: Machine Learning in Production, Fall 2026.
