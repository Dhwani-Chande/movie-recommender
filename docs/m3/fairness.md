# Fairness audit

We reviewed where the ranking can create unequal outcomes. Sparse histories and simulator activity shape the training data, and the popularity prior reflects whose watches were collected. The course metadata API provides age, gender and occupation. The audit uses age and gender for coarse, aggregate checks. Occupation can be sparse and can proxy for socioeconomic status. Read these groups as recorded metadata, with unknown and small groups reported separately. Improving aggregate recall can leave a small group behind, while serving always-popular lists can improve equal timeliness at the cost of individual relevance.

| Requirement | Measure | Response to a gap |
| --- | --- | --- |
| 24-hour hit rates within five percentage points between groups, by past activity and by age band | Per-user hit after the first timely answer, across groups with at least 50 scored users | Retrain more often so active users get their own lists, and test ranking changes on the affected group before release |
| Timeliness within two percentage points between groups, by past activity and by recorded gender | Fraction of users whose first observed request returned a valid list under 800 ms | Inspect cold-start paths and keep background work off the request path, with the same fast popularity fallback |

## Who is in the data

The 33 [data quality profiles](../../results/data_quality/history) each looked up 100 users seen in the stream from November 15 to 23. Of those 3,300 lookups (a user can appear more than once), 83.4% were men, 83.2% were aged 25-34, 7.9% were 18-24 and 3.7% were 50 or older.

## Available telemetry

[`history_equity.py`](../../scripts/m3/history_equity.py) breaks down the past-activity gap for all 477,352 users with a timely answer from November 19 to 21. Users with 0-1 earlier watch pairs hit 75.5% of the time and users with 2 or more 48.4%. Among users who started any movie the rates were 77.4% and 60.5%. One list went to 86.5% of users, including 62.5% of those with 10 or more earlier pairs. For that last group, users given the common list and users given another list hit equally often (37.56% and 37.59%). The archive records only first watches, so a rewatch never counts as a hit. [Results](../../results/m3/fairness_history_depth_20261123.json)

```bash
snapshot=data/snapshots/data-20261123
python -m scripts.m3.history_equity --requests "$snapshot/requests.csv.gz" --watches "$snapshot/watches.csv.gz" \
  --start 2026-11-19T00:00:00Z --end 2026-11-22T00:00:00Z > results/m3/fairness_history_depth_20261123.json
```


A deterministic 2% sample of November 19–22 requests contained 9,606 users. With 24 hours of follow-up, users with zero or one earlier recorded watch pair had a 76.87% hit rate among 2,006 users with a timely answer. The rate was 49.35% among 7,504 users with two or more earlier pairs. Their first-attempt timely rates were 96.82% and 97.02%. The 27.52-point hit-rate gap shows why history depth matters to the audit. This sample uses observed watch history and all serving paths. The protected-attribute results require the course profiles. [Aggregate rehearsal](../../results/m3/fairness_history_20261123.json)

An authorized teammate can run the attribute audit through the course metadata tunnel. Use a 2% sample (9,606 users): under 5% of users are 45 or older, so at 0.2% those groups would fall below the 50-user minimum and be left out. Publish aggregate counts, exclusions, intervals and gaps. Keep the profile CSV private.

```bash
snapshot=data/snapshots/data-20261123
python -m scripts.m3.fairness \
  --requests "$snapshot/requests.csv.gz" --watches "$snapshot/watches.csv.gz" \
  --start 2026-11-19T00:00:00Z --end 2026-11-22T00:00:00Z --sample-percent 2 \
  --fetch-metadata-to data/m3/fairness-profiles.csv > results/m3/fairness_demographic.json
```

For a rerun with the same sample, replace `--fetch-metadata-to` with `--metadata data/m3/fairness-profiles.csv`. Compare group rates with their intervals and inspect the fraction of missing profiles. Treat the gap thresholds as proposed service goals.
