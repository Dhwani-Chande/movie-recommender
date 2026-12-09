# Fairness audit

We reviewed where the ranking can create unequal outcomes. Sparse histories and simulator activity shape the training data, and the popularity prior reflects whose watches were collected. The course metadata API provides age, gender and occupation. The audit uses age and gender for coarse, aggregate checks. Occupation can be sparse and can proxy for socioeconomic status. Read these groups as recorded metadata, with unknown and small groups reported separately. Improving aggregate recall can leave a small group behind, while serving always-popular lists can improve equal timeliness at the cost of individual relevance.

| Proposed requirement | Measure | Response to a gap |
| --- | --- | --- |
| Age-band 24-hour hit rates within five percentage points | Per-user hit after the first timely answer, across groups with at least 50 scored users | Check history depth and activity mix, then test fallback or relevance improvements with the affected group in view |
| Recorded gender-group timeliness within two percentage points | Fraction of users whose first observed request returned a valid list under 800 ms | Inspect cold-start paths and keep background work off the request path, with the same fast popularity fallback |

## Available telemetry

A deterministic 2% sample of November 19–22 requests contained 9,606 users. With 24 hours of follow-up, users with zero or one earlier recorded watch pair had a 76.87% hit rate among 2,006 users with a timely answer. The rate was 49.35% among 7,504 users with two or more earlier pairs. Their first-attempt timely rates were 96.82% and 97.02%. The 27.52-point hit-rate gap shows why history depth matters to the audit. This sample uses observed watch history and all serving paths. The protected-attribute results require the course profiles. [Aggregate rehearsal](../../results/m3/fairness_history_20261123.json)

An authorized teammate can run the attribute audit through the course metadata tunnel. A 0.2% initial sample in this window limits external requests. Increase it if group counts are too small. Publish aggregate counts, exclusions, intervals and gaps. Keep the profile CSV private.

```bash
snapshot=data/snapshots/data-20261123
python -m scripts.m3.fairness \
  --requests "$snapshot/requests.csv.gz" --watches "$snapshot/watches.csv.gz" \
  --start 2026-11-19T00:00:00Z --end 2026-11-22T00:00:00Z --sample-percent 0.2 \
  --fetch-metadata-to data/m3/fairness-profiles.csv > results/m3/fairness_demographic.json
```

For a rerun with the same sample, replace `--fetch-metadata-to` with `--metadata data/m3/fairness-profiles.csv`. Compare group rates with their intervals and inspect the fraction of missing profiles. Treat the gap thresholds as proposed service goals.
