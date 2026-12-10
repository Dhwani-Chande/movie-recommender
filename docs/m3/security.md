# Security and training integrity

We followed observations from intake through to model weights and traced the cold-start hook to its external API.

```mermaid
flowchart LR
  A[Course Kafka] --> B[Collector and schema checks]
  B --> C[Watch snapshot]
  C --> D[Model A training]
  D --> E[Hash-checked release]
  E --> F[Recommendation API]
  G[Course metadata API] --> H[Genre catalog]
  H --> F
  I[Authorized description source] --> J[Background genre mapper]
  J --> K[External LLM]
  K --> J
  J --> F
  F --> A
```

Model A learns from deduplicated user–title watch pairs. Schema checks validate event fields. The operator controls snapshots and releases, and the proxy serves the verified artifact. The description hook is internal. The optional mapper sends description text to the LLM.

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Coordinated watch inflation | Unusual activity can move a title up the popularity ranking and influence learned similarities. | Review title/hour concentrations against a fixed reference. Investigate competing explanations before quarantine, then compare candidate rankings with and without any confirmed bad interval. |
| Open `/recommend` endpoint | Anyone can request any user's list. Model A omits watched movies, so a missing popular title hints that the user has seen it. Flooding could push real requests past 800 ms. | Accept only the course simulator's address and rate-limit in Nginx. |
| Unapproved descriptions and excess LLM calls | An untrusted intake could submit unwanted content or incur token costs. | Authenticate any future intake, cap calls per user, keep text size and genre allowlists, and track tokens and failures. |

## Passive telemetry check

From the November 23 snapshot, we compared each title's share of deduplicated watch starts per UTC hour with its pooled share at the same hour of day in a reference period. A cell qualified at 100 or more starts, 1% or more of hourly starts, and at least three times the reference share, using a 0.1% floor. The windows were November 16–19 UTC and November 19–22 UTC, with exclusive end dates. The 927,880 watch pairs produced 312,639 nonempty title/hour cells and zero flags. The largest absolute share was 10.57%. Gradual shifts and changes already present in the reference can escape this screen.

[Analysis code](https://github.com/uic-cs544-f2026/project-team04/blob/main/scripts/m3/watch_integrity.py) · [Aggregate evidence](https://github.com/uic-cs544-f2026/project-team04/blob/main/results/m3/watch_integrity_20261123.json)
