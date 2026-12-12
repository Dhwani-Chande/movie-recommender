# Monitoring

The dashboard reads simulator requests and watch/rating events from `movielog4`. It also accepts the private token ledger from cohort preparation. The SQLite state stays private under `data/`. The HTTP endpoint serves only aggregates.

```bash
mkdir -p data/m3
# In a durable session with the approved Kafka tunnel already open:
set -o pipefail
kcat -b 127.0.0.1:9092 -J -q -u \
  -X auto.offset.reset=earliest -G team04-m3-monitor movielog4 |
  python -m scripts.m3.monitor --database data/m3/monitor.db ingest
```

Use the team’s durable collector for the complete raw capture used in training and the final report. The monitor keeps a separate consumer group, and persists partition offsets with its aggregates so replayed Kafka envelopes do not double count. Start from retained data and check collector lag before using the dashboard. Keep the original monitored event coverage alongside the final availability export.

```bash
# Set the private M3_ALERT_WEBHOOK before starting the service.
python -m scripts.m3.monitor --database data/m3/monitor.db serve \
  --port 18090 --token-log data/m3/llm-usage.jsonl
```

Before reading the hit rate, load the known watch history. About a third of watch starts are rewatches, and the Milestone 2 metric counts only a user's first watch of a movie. Without this step the rate is far too high.

```bash
python -m scripts.m3.monitor --database data/m3/monitor.db seed "$snapshot/watches.csv.gz"
```

The dashboard updates every 30 seconds. It shows timely valid replies over five minutes, the M2 hit definition over the latest hour with 24 hours of follow-up, serving dollars per 1,000 requests and actual metered LLM tokens priced at the declared rates. The hit calculation uses the first recorded watch per user and title within the capture and withholds the metric when follow-up has a request telemetry gap. Update the configured prices if the VM allocation or provider changes. Drift shows noise-adjusted PSI on request status, ratings and event mix over six completed UTC hours against the versioned M2 reference. The replay panel can show request status without raw event mix or the complete ratings event stream.

The monitor alerts when the last five minutes of observed traffic fall below 95% timely replies or the collector or simulator request telemetry falls five minutes behind. An optional standby health probe supports the incident drill. A configured webhook receives firing and recovery messages. Use the team’s authorized recipient and confirm receipt and acknowledgement. Local logs record delivery status. Keep webhook credentials private.

Use the team’s approved access route for the TA to view the dashboard. The default is loopback. Capture the live screenshot with its UTC timestamp and retain the corresponding `/metrics.json`. A [historical screenshot](../../results/m3/monitor_replay_20261123.png) shows the layout and data from the November release.
