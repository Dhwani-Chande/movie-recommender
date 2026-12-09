# Team 4 Milestone 3

Working draft with evidence collected through December 9. The rehearsal records below come from the local Docker stack and the published November snapshot. The final grading window, production results and TA dashboard access are tracked in the [team handoff](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/handoff.md).

## Model updates and availability

[Retraining](https://github.com/uic-cs544-f2026/project-team04/blob/main/retrain.sh) publishes a model and a verified manifest. [Nginx and two Gunicorn origins](https://github.com/uic-cs544-f2026/project-team04/blob/main/compose.m3.yaml) keep the active slot serving while the next release warms. Our local [switch and rollback rehearsal](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/switch_rehearsal_20261209.json) returned 587 valid responses under 800 ms across 587 probes. The [December 9 VM probe](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/live_probe_20261209.json) returned the M2 hash at one instant. The team will add production records for three retrains and [Kafka availability for the actual final 72 hours](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/availability.md), including two updates inside that window.

## Monitoring

The [monitor](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/monitor.py) consumes Kafka offsets into SQLite, deduplicates repeated envelopes, and exports aggregates every 30 seconds. It displays valid responses under 800 ms in a five-minute window, the M2 24-hour hit metric over a mature exposure hour, serving and token costs, and adjusted PSI for ratings, status and event mix. The live alert warns on a timely-valid rate under 95%, stale collection or simulator telemetry, or a failing standby probe when enabled. The 95% threshold gives the team room to intervene ahead of the 70% assignment floor. The [dashboard screenshot](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/monitor_replay_20261123.png) shows the November replay at 19:36:58 UTC. It recorded 2,272 timely successes across 2,313 attempts in the last five minutes and a 46.92% hit rate for the selected November 22 exposure hour. Provide the live screenshot, TA access route and team alert receipt with the final report. [Setup](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/monitoring.md)

## Experiment

The [cold-start protocol](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/experiment.md) freezes the cohort and base model before enrolling users. A stable keyed hash assigns eligible new users to popularity or description-derived genres. Treatment falls back to popularity when mapping produces no usable genres. The analysis uses each user’s first audited response, joins it to a unique simulator echo, and checks for a watch start within 24 hours. It reports arm counts, an absolute hit-rate difference with a 95% interval, and Fisher’s exact test for the two independent user cohorts. Local fixtures verified both ranking paths and ambiguous-echo exclusion. The production comparison is pending a confirmed description feed and a completed observation window. [Analysis code](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/experiment.py) · [Routing tests](https://github.com/uic-cs544-f2026/project-team04/blob/main/tests/test_m3_experiment.py)

## Provenance

The service records a recommendation ID, UTC time, keyed user token, response digest, ranking policy, model digest and manifest digest. The manifest records the training revision and source checksums, snapshot ID and SHA-256 of both watch splits. In the [local replay trace](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/provenance_rehearsal_20261209.json), response `898961ecbbbe4f1987cadeba06686387` joined to model `87e14529…`, manifest `f800cb73…` and snapshot `data-20261123`. That replay ran from local training edits and records their fingerprint `d2ef226a…`. For production the operator will require a committed training tree and record a redacted trace from the active proxy. [Implementation and trace command](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/provenance.md)

## Incident response

The [response plan](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/incident_response.md) assigns primary and backup responders, requires UTC communication, and covers rollback and confirmation. During our [isolated standby drill](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/incident_rehearsal_20261209.json), the HTTP test receiver accepted the standby-down alert at 07:14:18 UTC and recovery at 07:14:41 UTC on December 9. The proxy answered from blue during the failure and green returned its expected hash after restart. Repeat delivery with the actual team recipient and include the acknowledgement.

## Fairness

We reviewed how the popularity prior and sparse watch history affect who gets relevant movies and how often groups receive timely replies. The [audit](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/fairness.md) proposes a maximum five-point gap in age-group 24-hour hit rate and a two-point gap in gender-group timely service. For the first, compare per-user hits after the first timely recommendation, inspect history depth, and test fallback improvements in groups with lower measured relevance. For the second, compare valid first replies under 800 ms and keep costly work in the background with the same fast fallback. Cohort counts, Wilson intervals and missing metadata are needed to interpret each rate.

In the [November telemetry rehearsal](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/fairness_history_20261123.json), the two history-depth groups differed by 27.52 points in hit rate (76.87% vs 49.35%). Their first-request timely rates were 96.82% and 97.02%. History depth describes the observed viewing record. The age and gender comparisons require the approved course-profile sample.

## Feedback loops

We traced the path from watched movies to Model A popularity and similarity, then from returned lists to future training events. Showing head titles repeatedly can reinforce their exposure rank. Repeated genre choices can also narrow future training signals. Interventions are one eligible discovery slot for returning users and a genre-coverage constraint when catalog metadata supports it.

In the [November telemetry analysis](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/feedback_baseline.json), a fixed set of 20 popular titles occupied 99.15% of slots across 477,356 first valid replies. These titles made up 53.07% of subsequent first observed starts among 398,585 viewers with a recorded start in 24 hours. This measures concentration in served lists and viewed titles. The archive contains first watches and gives no randomized exposure assignment. [Methods and reproduction](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/feedback.md)

## Security

The [threat model](https://github.com/uic-cs544-f2026/project-team04/blob/main/docs/m3/security.md) follows Kafka intake through training, artifact validation and serving, and follows the internal description hook to the external mapper. Coordinated watch inflation could bias Model A’s popularity and similarity. Screen for anomalous volume shares and review them before deciding whether to quarantine data. Unapproved description submission could consume token budget or provide untrusted content. Keep intake authorized, cap calls, and accept only listed genres.

The [passive watch screen](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/watch_integrity_20261123.json) compared each title’s hourly share with its pooled share at the same hour of day in a fixed reference. None of 312,639 nonempty title-hour cells met all three thresholds. The data and thresholds cover pronounced bursts. Gradual changes and shifts present in the reference are limitations.

## Mitigation

We [implemented a discovery slot](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/discovery.py) for warm users. It replaces the last position only when that title is in the fixed popularity head and an eligible unseen title outside the head is available. On the same November holdout, 134,859 lists changed. Popularity-head share in saved warm lists fell from 79.36% to 78.25%. Macro Recall@20 moved from 48.99% to 48.93%, with 673 fewer held-out hits. The [local rollout](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/discovery_rehearsal_20261209.json) confirmed the discovery artifact’s hash at the proxy. The team will compare head share, mature hit rate and p95 latency across matched production windows using the same base model. [Recorded comparison](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/mitigation_replay_20261123.json)

## AI use

Krishna used Codex to help implement, test and document the local tooling and verify the November analyses. Logs and measurements in this draft identify their environment and data window.
