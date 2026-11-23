# Milestone 2 — Team 4 movie recommendations

Working draft. The pipeline results below come from local testing. Production and CI evidence is pending from the section owners.

## Containerization and deployment

**Kaushik, with Dhwani.** Add the Dockerfile and service links, the cold-start behavior observed inside the container, the deployment time on port 8082, and evidence of a request routed through the VM to the separate machine.

## Automated model updates

[retrain.sh](retrain.sh) accepts the training and test watch files from one snapshot and a new output directory. We ran it locally on the November 23 release using the published per-user temporal split.

```bash
split=data/snapshots/data-20261123/split
./retrain.sh "$split/train_watches.csv.gz" "$split/test_watches.csv.gz" data/candidates/data-20261123
```

The [candidate builder](scripts/model_a/retrain.py) trains Model A, reloads the compressed artifact using the service’s loader, and evaluates its saved recommendations. It makes the candidate directory available only after these steps succeed. The directory contains `model_a.json.gz`, `metrics.json`, and `manifest.json`. The manifest records SHA256 checksums for both splits and the model. For timestamped watch files, it also records the latest first-watch time in each split.

We verified the release checksum and trained on 4,376,943 watch pairs. Collection ended November 23 at 19:36 UTC, with a gap November 1–14. [Snapshot and split details](https://github.com/uic-cs544-f2026/project-team04/releases/tag/data-20261123)

The candidate recovered 508,141 of 1,141,109 held-out watch pairs across 555,599 users. Macro Recall@20 was 48.99% and Micro Recall@20 was 44.53%. Local requests for a known user and an unknown user each returned 20 distinct movies and the candidate’s SHA-256. [Evaluation and artifact checksum](results/model_a/metrics_20261123.json)

**Kaushik.** Add the deployment command, the live model hashes before and after the update, and a timestamped successful request from the updated service.

## Online evaluation

**Dhwani.** Add the accuracy and cost metrics, telemetry interval, sample counts, computation, results, and comparison with M1. Include serving cost at the stated infrastructure rate and measured LLM token cost at the applicable provider rates.

## Data quality

**Sravya.** Add the implemented schema and drift checks for Kafka, user metadata, movie metadata, and recommendation requests. Link the code, test cases, and measured results.

## Pipeline implementation and testing

Model A takes prepared user/movie watch pairs. Its [reader](scripts/model_a/data.py) builds a set of watched movies per user, so repeated pairs contribute one interaction. The [trainer](scripts/model_a/train.py) fits BM25, combines similarity with popularity using the M1 weights of 25% and 75%, and produces each user’s ranking. The [writer](scripts/model_a/save.py) streams those rankings into a compressed JSON artifact. The [evaluator](scripts/model_a/evaluate.py) compares the saved top 20 with held-out movies unseen during training. It reports mean per-user recall and the fraction of all eligible pairs recovered.

The [pipeline tests](tests/test_model_a_pipeline.py) exercise the full shell command on a small watch split, including known-user and fallback requests through Flask. Hand-calculated examples check ranking order, exclusion of seen movies and the cutoff at rank 20. Failure cases cover invalid input, an interrupted export, and evaluation with no eligible targets. These checks protect the interface used by deployment and verify that a failed run cannot publish an incomplete candidate.

The [local regression check](results/model_a/m2_pipeline_check.json) uses the October 24 M1 split to test whether the refactor changes existing predictions. The rebuilt model matched all 242,053 saved user lists and the global fallback. It recovered 23,956 held-out user/movie pairs and reproduced M1’s Macro Recall@20 of 7.0129%. The local suite passed all 50 tests. The 6 pipeline tests covered 202 of 255 statements across the five Model A pipeline modules (79.2%).

**Team integration.** Add Sravya’s collection and feature-preparation tests, Dhwani’s cold-start and telemetry tests, and Kaushik’s service tests and full CI coverage link.

## Continuous integration

**Kaushik.** Add the every-push workflow, a successful run accessible to the mentor, and the test and coverage reports it generated.

## Pull requests

**Team.** If claiming the review bonus, describe the actual review process and link three reviewed pull requests.

## Team contract update

**Team decision pending.** Record the agreed change and reason, or “no update to team contract” once confirmed.

## Use of AI tools

Used AI to debugg the code and to design the repo structure. The AI tool was used to generate the initial boiler plate codes and templates for the project framework.