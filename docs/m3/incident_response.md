# Incident response

## Respond to an alert

1. **Detect.** Page the primary and backup when fewer than 95% of observed simulator requests are timely and valid for five minutes with traffic, or the Kafka collector has stopped advancing for five minutes. Watch each model slot’s readiness separately during a rollout. Compare the Kafka window and collector lag with a timed `/recommend` probe. A healthy probe during a stream gap leaves production availability unknown for that interval.
2. **Acknowledge.** Kaushik or the available VM operator leads service recovery. Sravya checks the collector and dashboard. Dhwani or another available teammate acts as backup. The primary acknowledges in the team channel and gives the UTC start time, impact, current slot and model hash. The backup takes over after five minutes without an acknowledgement. Confirm the contact point and current backup before starting the drill.
3. **Triage.** Pause further model switches. Check the proxy and both slot probes, then compare the returned hash with the previous deployment record. See whether failures, invalid lists or requests past the 800 ms deadline appeared with a switch. If Kafka and direct probes disagree, check offsets and the collection gap before assigning the incident to the recommender.
4. **Recover.** Keep the serving slot in place when only the standby is unhealthy. Restart the standby and verify its expected model hash. If the active release is unhealthy, use the rollback command in [the rollout guide](rollout.md) after verifying the prior slot. If no slot can be verified, escalate to the VM owner and follow the last known-good service recovery procedure. Escalate a shared course-infrastructure failure to the TA.
5. **Confirm and close.** Verify the slot, model hash and valid recommendations on the proxy, then check a fresh Kafka window for restored timely success and collection progress. In the team channel record the UTC recovery time, impact, action taken and evidence links. Redact raw user IDs and recommendation lists from evidence shared in the report.

## Standby failure drill

Use a separate local Compose project and state directory, with the proxy bound to loopback on a free port above 1024. Start two verified releases according to [the rollout guide](rollout.md). Route to blue and leave green healthy but idle. Configure the drill dashboard to watch the green readiness probe and send its alert to a team member. Verify probe health and the correct route before injecting the failure.

Run this in the same shell used for the isolated rollout. Set `M3_ROOT` to that project's state directory and use `team04-m3-drill` as its project name. This example assumes local proxy and green ports 18082 and 18084.

```bash
: "${M3_ROOT:?Set this to the isolated drill state directory}"
proxy="http://127.0.0.1:${M3_PROXY_PORT:-18082}"
green="http://127.0.0.1:${M3_GREEN_PORT:-18084}"
drill=(docker compose -p team04-m3-drill -f compose.m3.yaml)
probe_proxy() {
  curl --fail --silent --show-error --max-time 0.8 -D - -o /dev/null \
    "$proxy/recommend/1"
}
probe_proxy | grep -qi '^X-M3-Slot: blue' || exit 1
curl --fail --silent --show-error --max-time 0.8 -o /dev/null "$green/health" || exit 1
date -u +%FT%TZ
M3_ROOT="$M3_ROOT" "${drill[@]}" stop green
probe_proxy
```

Check that active traffic still receives valid blue responses and that the dashboard reports green as down. Save the alert receipt and acknowledgement with UTC times. Restart green and wait until its probe returns the expected model hash again.

```bash
M3_ROOT="$M3_ROOT" "${drill[@]}" up -d --no-deps green
probe_proxy
curl --fail --silent --show-error --max-time 0.8 -D - -o /dev/null "$green/recommend/1"
date -u +%FT%TZ
```

Record four events: standby stopped, alert delivered, teammate acknowledged, standby recovered. Attach a dashboard screenshot, a redacted alert receipt, and evidence that the proxy kept serving the expected blue model. Use the drill logs to describe what was exercised. Production alert delivery and Kafka availability need their own measured evidence.

The [December 9 local rehearsal](../../results/m3/incident_rehearsal_20261209.json) exercised the monitor using `serve --standby-probe http://127.0.0.1:18084/health` and a loopback webhook receiver. It recorded firing and recovery receipts and a timely blue response during the standby outage.
