# Feedback-loop analysis

## Risk review

We traced the pipeline from watch starts through each retraining run and back to the ranked lists. Model A counts each observed user–movie pair once and weights popularity at 75%. Its item-similarity component also learns from these watch pairs. Future watches can therefore reflect both viewer preferences and what the service previously showed. The review identified two risks.

| Risk | Mechanism | Mitigation |
| --- | --- | --- |
| Popularity reinforcement | More slots for popular movies can lead to more starts for those movies. The next training snapshot then gives them more weight, reducing visibility for the rest of the catalog. | Reserve one slot for an eligible, unseen film outside the most popular set for returning users. Compare head-title exposure and watch outcomes with a fixed catalog reference. |
| Genre narrowing | Showing a narrow set of genres can reduce the opportunity to discover other genres. Their absence in later watch pairs can make the next model infer even narrower tastes. | Add genre coverage to reranking when metadata is available. Audit the number of genres shown and watched per user, including missing genre data. |

## Telemetry check

We defined the **popularity head** as the 20 movies with the most distinct user–movie watch pairs first observed from November 16 through November 18 UTC, breaking ties by movie ID. In the following three days, we took the first valid successful recommendation per user and measured the share of returned slots allocated to that fixed set. We compared it with the share of each viewer’s first recorded subsequent starts in the same set, using a 24-hour follow-up. The check uses archived simulator responses and watch records from the November 23 release. The requested period is inside the release’s uninterrupted November coverage.

The 477,356 first responses put **99.15% of recommendation slots** into the popularity head (9,466,300 of 9,547,120), with 62 unique films across all slots. Among viewers with a subsequent start, **53.07% of first starts** fell in the same set (211,541 of 398,585). The 46.08 percentage-point gap shows that the served lists concentrated exposure more heavily than observed starts. First-response 24-hour hit rate was 53.89%, and simulator p95 latency on those responses was 70 ms. These historical values establish the concentration risk.

Request coverage was checked across each UTC hour of the evaluation and follow-up. The release keeps a single first watch per user and title, so it cannot recover rewatches. We pooled serving paths because the archived responses lack per-request policy tags. Viewers may also choose popular films independently of the recommendations, and the analysis records returned slots without knowing which positions they saw. [Recorded baseline](../../results/m3/feedback_baseline.json) · [Data release](https://github.com/uic-cs544-f2026/project-team04/releases/tag/data-20261123)

## Reproduce and measure the production change

```bash
snapshot=data/snapshots/data-20261123
python3 -m scripts.m3.feedback \
  --requests "$snapshot/requests.csv.gz" --watches "$snapshot/watches.csv.gz" \
  --reference-start 2026-11-16T00:00:00Z --reference-end 2026-11-19T00:00:00Z \
  --start 2026-11-19T00:00:00Z --end 2026-11-22T00:00:00Z \
  --output data/feedback_baseline.json
```

Build the discovery candidate from the exact baseline model and watch splits.

```bash
python -m scripts.m3.discovery "$baseline" "$split/train_watches.csv.gz" \
  "$split/test_watches.csv.gz" results/m3/feedback_baseline.json "$discovery_candidate"
```

For the production comparison, select equal UTC windows immediately before and after activation, hold the base model fixed, and preserve complete 24-hour watch follow-up for both windows. Run the command below once for the baseline and once for the discovery release, changing the hash, window and output. Use the same fixed head in both windows. The audit join checks each matched response came from the expected model on the warm path. It excludes ambiguous and unmatched replies and reports their count.

```bash
python -m scripts.m3.feedback \
  --requests "$evaluation_snapshot/requests.csv.gz" --watches "$evaluation_snapshot/watches.csv.gz" \
  --start "$window_start" --end "$window_end" \
  --head-from results/m3/feedback_baseline.json \
  --audit-log data/m3/audit.log --model-sha256 "$release_hash" --output "$results"
```

Report differences in head slot share, 24-hour hit rate and p95 latency, with request and user counts. The recorded hit rate and p95 use each user’s first selected response. Check cohort and traffic differences across the two windows before interpreting the estimates.
