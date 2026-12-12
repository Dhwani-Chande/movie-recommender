# Availability from grader telemetry

Use the Kafka request export from a snapshot or a frozen raw capture of `movielog4`. Supply the actual submission timestamp with its UTC offset. This example uses an 8 PM Chicago submission.

```bash
python -m scripts.m3.availability /path/to/requests.csv.gz \
  --submission 2026-12-11T20:00:00-06:00 > availability_final.json
```

Use `--format raw` for a Kafka capture with the course message format. Supply one capture with overlapping collector records already removed, or use the deduplicated snapshot export. Preserve the input's SHA-256, capture cutoff, and exact command with the evidence. The capture must cover the whole 72-hour interval. If retrieval lags, wait for the archive to catch up before generating the report.

The report uses the half-open interval from 72 hours before submission to submission, aligned to the exact submission time. A timely request has status 200, a valid nonempty recommendation list and latency under 800 ms. Non-200 responses, late or invalid responses and identifiable malformed request rows count against the per-request fraction. The report counts rows without usable timestamps separately because they cannot be assigned to the window. For time coverage, it reports minutes with a timely success, minutes with attempts but no timely success, and minutes with no observed attempts. Missing minutes receive zero credit in the reported minute fraction. This is Kafka-observed availability at minute granularity. A minute can count as available even when some requests failed. Report the request fraction alongside it.

## Historical rehearsal

The window ending November 23, 19:36:58 UTC covered all 4,320 minutes. It contained 1,451,728 grader requests, of which 1,399,696 were valid and within the deadline (96.42%). A timely success was observed in 4,307 minutes (99.70%). Thirteen observed minutes had no timely success. This rehearsed the method on a previously published release. The graded window must use December traffic from the actual 72 hours before submission. [Historical aggregate](../../results/m3/availability_20261123.json) · [Release](https://github.com/uic-cs544-f2026/project-team04/releases/tag/data-20261123)
