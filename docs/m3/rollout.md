# Model rollout and rollback

## Train and verify a candidate

Run this from the reviewed project checkout on the team VM. Use a different, genuinely newer watch cutoff for each retrain. Record the snapshot name and UTC cutoff, and preserve the inputs and checksums.

```bash
snapshot_id=data-YYYYMMDD-HHMMZ
split="data/snapshots/$snapshot_id/split"
candidate="data/candidates/$snapshot_id"
./retrain.sh "$split/train_watches.csv.gz" "$split/test_watches.csv.gz" "$candidate" \
  --snapshot-id "$snapshot_id" --require-committed
```

Use the existing [snapshot builder](../data/data_quality.md) and a frozen movielog4 capture. The model, metrics and manifest appear together. Compare the new split hashes and latest first-watch times with the prior release. Recompressing or redeploying an existing model is separate from retraining on newer observations.

## Warm the standby and switch

Each Gunicorn master preloads an immutable release for its workers. The standby starts on a loopback probe port while Nginx continues routing to the active slot. The switch requires five successful recommendations from the standby with the expected model hash, then five from the proxy with the new hash and slot. Each probe must return a valid list in under 800 ms. A failed public verification restores the previous route and checks the previous slot. A filesystem lock prevents overlapping switch commands.

Before the first migration from M2, record the current response hash and keep the M2 Compose service recoverable. Verify the new proxy on loopback using the exact currently served M2 artifact and its manifest, or a reviewed candidate. A proxy cannot bind port 8082 while the old container owns it. Coordinate the initial port handoff on the VM, time the transition, retain a rollback command for M2, and confirm the hash and valid response externally. Subsequent updates use the warmed standby behind the fixed proxy.

```bash
export M3_ROOT="$PWD/deploy/m3"
export M3_PROJECT=team04-m3
export M3_BIND_HOST=0.0.0.0 M3_PROXY_PORT=8082
# Load the same private M3_PROVENANCE_KEY into the environment for both slots.
python -m scripts.serving.m3_switch deploy "$candidate"
python -m scripts.serving.m3_switch rollback
```

Run `rollback` only when recovery is needed. M3 keeps the previous container and release after a successful switch. A regular deployment stages the next release in that standby slot. Record the UTC switch interval and compare simulator request outcomes and latency around it. Keep the evidence files under `$M3_ROOT/records/`. Copy only redacted records to `results/m3/`.

For an isolated rehearsal, use a separate project and root, `M3_BIND_HOST=127.0.0.1` and `M3_PROXY_PORT=18082` with free probe ports. The two containers need enough memory to load separate artifacts. Check load times and deadlines during one rehearsal before an actual VM switch.

Check the team's existing rollout records against the actual Canvas submission time. The requirement is three updates during M3, including two in the final 72 hours. The [availability procedure](availability.md) measures the same window from Kafka.
