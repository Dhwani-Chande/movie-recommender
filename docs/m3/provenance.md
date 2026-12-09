# Recommendation provenance

Build a production candidate from a committed training revision and a dated split. Retain the original split through the team's release process.

```bash
./retrain.sh "$split/train_watches.csv.gz" "$split/test_watches.csv.gz" "$candidate" \
  --snapshot-id "$snapshot_id" --require-committed
```

The candidate manifest records SHA-256 checksums for the splits and model, the latest first-watch times, and the snapshot ID. It also records the training source file checksums and their combined fingerprint. A committed training tree records its full Git commit. A local run with uncommitted source records the fingerprints with a null commit.

Set `M3_PROVENANCE_KEY` privately to a shared random value of at least 32 bytes across serving slots. Persist service logs privately. At startup, the service reads the manifest from the resolved model's directory and checks its model hash. Each successful recommendation returns `X-Recommendation-ID` and logs the ID, UTC time, keyed user token, digest of the response, ranking path, model hash and manifest hash.

```bash
python -m scripts.m3.provenance "$audit_log" "$recommendation_id" "$release/manifest.json"
```

Use the ID from the service response as the exact join key. Kafka feedback omits custom response headers. A join based on the user token, digest and timestamp can produce multiple matches. Save a redacted trace from a real production probe, with its HTTP status and timestamp, after cutover.
